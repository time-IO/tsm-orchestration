<template>
  <q-card flat bordered>
    <q-card-section class="row items-center no-wrap">
      <div class="col text-subtitle1 text-weight-medium">Scheduled syncs</div>
      <q-badge
        :color="syncEnabled ? 'positive' : 'grey-6'"
        :label="syncEnabled ? 'Enabled' : 'Disabled'"
      />
    </q-card-section>

    <q-separator />

    <q-card-section>
      <div v-if="isLoading && !info" class="row justify-center q-pa-lg">
        <q-spinner color="primary" size="2em" />
      </div>

      <div v-else-if="hasError && !info" class="text-negative">Could not load the schedule.</div>

      <div v-else class="row q-col-gutter-lg">
        <div
          v-for="timeline in timelines"
          :key="timeline.kind"
          :class="[compact ? 'col-12' : 'col-6', { 'sync-timeline--disabled': timeline.disabled }]"
        >
          <div v-if="!compact || showCron(timeline.crons)" class="q-mb-md">
            <div
              v-if="!compact"
              class="text-caption text-weight-medium text-uppercase"
              :class="`text-${KIND_COLORS[timeline.kind]}`"
            >
              {{ KIND_LABELS[timeline.kind] }}
            </div>
            <template v-if="showCron(timeline.crons)">
              <div
                v-for="cron in timeline.crons"
                :key="cron"
                class="sync-timeline__cron text-caption text-grey-6 ellipsis"
              >
                {{ cron }}
              </div>
            </template>
          </div>

          <div v-if="!timeline.entries.length" class="text-grey-7">
            {{ timeline.emptyText }}
          </div>

          <transition-group v-else name="sync-timeline-entry" tag="div" class="sync-timeline">
            <div
              v-for="entry in timeline.entries"
              :key="entry.key"
              class="sync-timeline__entry row no-wrap items-start"
            >
              <div class="sync-timeline__dot" :class="`bg-${KIND_COLORS[timeline.kind]}`" />
              <div class="q-ml-md col ellipsis">
                <div class="row items-baseline no-wrap">
                  <span class="text-body2 text-weight-medium">{{ entry.relative }}</span>
                  <span class="text-caption text-grey-6 q-ml-sm ellipsis">
                    {{ entry.timestamp }}
                  </span>
                </div>
                <div v-if="entry.caption" class="text-caption text-grey-7 ellipsis q-mt-xs">
                  {{ entry.caption }}
                </div>
              </div>
              <q-tooltip>{{ formatDate(new Date(entry.time)) }}</q-tooltip>
            </div>
          </transition-group>
        </div>
      </div>
    </q-card-section>
  </q-card>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import { API } from '@/services';
import { useAuthStore } from '@/stores/authStore';
import type { IngestScheduleInfo, ScheduledJob } from '@/services/ingest_schedule/types';
import { formatApprox, formatDate, formatExact } from '@/utils/time_utils';

type Kind = 'scheduled' | 'additional';

interface TimelineEntry {
  key: string;
  time: number;
  caption: string;
}

const { ingestId, syncEnabled } = defineProps<{
  ingestId: number;
  syncEnabled: boolean;
}>();

const emit = defineEmits<{ compact: [value: boolean] }>();

const { t } = useI18n();
const authStore = useAuthStore();

const KIND_COLORS: Record<Kind, string> = { scheduled: 'primary', additional: 'deep-orange' };
const KIND_LABELS: Record<Kind, string> = { scheduled: 'Scheduled', additional: 'Additional' };

const MS_PER_MINUTE = 60 * 1000;
const MAX_ENTRIES = 3;
const TICK_MS = 5000;
const MIN_RELOAD_GAP_MS = 30 * 1000;

const info = ref<IngestScheduleInfo | null>(null);
const isLoading = ref(false);
const hasError = ref(false);
const now = ref(Date.now());
let lastLoad = 0;
let timer: ReturnType<typeof setInterval> | undefined;

const scheduledEntries = computed<TimelineEntry[]>(() =>
  (info.value?.schedule?.next_runs ?? []).map((run) => ({
    key: `scheduled:${run}`,
    time: Date.parse(run),
    caption: 'Regular sync by sync interval',
  })),
);

const additionalEntries = computed<TimelineEntry[]>(() =>
  (info.value?.jobs ?? [])
    .flatMap((job) =>
      job.next_runs.map((run) => ({
        key: `job:${job.id}:${run}`,
        time: Date.parse(run),
        caption: job.note ? `${jobLabel(job)} – ${job.note}` : jobLabel(job),
      })),
    )
    .sort((a, b) => a.time - b.time),
);

const compact = computed(() => !syncEnabled || !additionalEntries.value.length);

watch(compact, (value) => emit('compact', value), { immediate: true });

const timelines = computed(() => {
  const result = [
    {
      kind: 'scheduled' as Kind,
      entries: upcoming(scheduledEntries.value),
      crons: distinct([info.value?.schedule?.cron_expression]),
      disabled: !syncEnabled,
      emptyText: syncEnabled ? 'No upcoming runs.' : 'Automatic sync is disabled.',
    },
  ];
  if (!compact.value) {
    result.push({
      kind: 'additional',
      entries: upcoming(additionalEntries.value),
      crons: distinct(
        (info.value?.jobs ?? [])
          .filter((job) => job.next_runs.length)
          .map((job) => job.cron_expression),
      ),
      disabled: false,
      emptyText: 'No upcoming runs.',
    });
  }
  return result;
});

function distinct(crons: (string | null | undefined)[]): string[] {
  return [...new Set(crons.filter((cron): cron is string => !!cron))];
}

function showCron(crons: string[]): boolean {
  return authStore.isSuperuser && crons.length > 0;
}

function upcoming(entries: TimelineEntry[]) {
  return entries
    .filter((entry) => entry.time > now.value)
    .slice(0, MAX_ENTRIES)
    .map((entry) => ({
      ...entry,
      relative: formatRelative(entry.time - now.value),
      timestamp: formatDate(new Date(entry.time)).slice(0, 16),
    }));
}

function jobLabel(job: ScheduledJob): string {
  if (job.job_type === 'resync_thing') return `Resync of the last ${job.params.days} days`;
  return job.job_type;
}

function formatRelative(ms: number): string {
  if (ms < MS_PER_MINUTE) return t('time.context.timeInLessThanMinute');
  const time = ms < 60 * MS_PER_MINUTE ? formatExact(ms + MS_PER_MINUTE - 1) : formatApprox(ms);
  return t('time.context.timeIn', { time });
}

async function load() {
  lastLoad = Date.now();
  isLoading.value = true;
  try {
    info.value = await API.ingestSchedule.getSchedule(ingestId);
    hasError.value = false;
    now.value = Date.now();
  } catch {
    hasError.value = true;
  } finally {
    isLoading.value = false;
  }
}

function tick() {
  now.value = Date.now();
  const passed = [...scheduledEntries.value, ...additionalEntries.value].some(
    (entry) => entry.time <= now.value,
  );
  if (passed && !isLoading.value && now.value - lastLoad >= MIN_RELOAD_GAP_MS) {
    void load();
  }
}

onMounted(() => {
  void load();
  timer = setInterval(tick, TICK_MS);
});

onBeforeUnmount(() => clearInterval(timer));
</script>

<style scoped>
.sync-timeline {
  position: relative;
  padding-bottom: 24px;
}

.sync-timeline::before {
  content: '';
  position: absolute;
  top: 6px;
  bottom: 0;
  left: 5px;
  width: 2px;
  background: linear-gradient(to bottom, #9e9e9e calc(100% - 56px), rgba(158, 158, 158, 0));
}

.sync-timeline__entry {
  position: relative;
  width: 100%;
  padding-bottom: 24px;
}

.sync-timeline__dot {
  flex: none;
  width: 12px;
  height: 12px;
  margin-top: 4px;
  border-radius: 50%;
  box-shadow: 0 0 0 3px white;
}

.sync-timeline-entry-move,
.sync-timeline-entry-enter-active,
.sync-timeline-entry-leave-active {
  transition:
    transform 0.6s ease,
    opacity 0.6s ease;
}

.sync-timeline-entry-enter-from,
.sync-timeline-entry-leave-to {
  opacity: 0;
}

.sync-timeline-entry-leave-active {
  position: absolute;
}

.sync-timeline__cron {
  font-family: monospace;
}

.sync-timeline--disabled {
  filter: grayscale(1);
  opacity: 0.55;
}
</style>
