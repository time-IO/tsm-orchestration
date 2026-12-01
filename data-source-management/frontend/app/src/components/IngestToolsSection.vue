<template>
  <q-card flat bordered class="q-mt-md">
    <q-card-section class="text-subtitle1 text-weight-medium">Ingest Tools</q-card-section>

    <q-separator />

    <q-card-section class="row q-col-gutter-md items-stretch">
      <div v-if="visualizationUrl" :class="toolClass('grafana')">
        <q-card flat bordered class="full-height cursor-pointer column" @click="openGrafana">
          <q-card-section class="col row items-center no-wrap q-pa-md">
            <q-avatar rounded size="2.5rem" color="grey-9">
              <img :src="grafanaLogo" alt="Grafana" />
            </q-avatar>
            <div class="q-ml-md">
              <div class="text-subtitle2 text-weight-medium row items-center no-wrap">
                Grafana Dashboard
                <q-icon name="open_in_new" size="1em" class="q-ml-xs text-grey-6" />
              </div>
              <div class="text-caption text-grey-7">
                Open this ingest's Grafana dashboard to view its incoming data and Journal
                (user-facing logs).
              </div>
            </div>
          </q-card-section>
        </q-card>
      </div>

      <div v-if="service" :class="toolClass('explorer')">
        <q-card
          flat
          bordered
          class="full-height cursor-pointer column"
          @click="explorerOpen = true"
        >
          <q-card-section class="col row items-center no-wrap q-pa-md">
            <q-avatar rounded size="2.5rem" color="primary" text-color="white" icon="folder_open" />
            <div class="q-ml-md">
              <div class="text-subtitle2 text-weight-medium">File Explorer</div>
              <div class="text-caption text-grey-7">
                Browse this ingest's storage bucket: list, upload, and download files, and create
                folders. Changes are written straight to the bucket the ingest delivers into.
              </div>
            </div>
          </q-card-section>
        </q-card>

        <s3-explorer-dialog
          v-model="explorerOpen"
          :ingest-id="ingestId"
          :service="service"
          :bucket-name="bucketName"
        />
      </div>

      <div v-if="mqttTopic" :class="toolClass('mqtt')">
        <q-card flat bordered class="full-height cursor-pointer column" @click="mqttOpen = true">
          <q-card-section class="col row items-center no-wrap q-pa-md">
            <q-avatar rounded size="2.5rem" color="teal" text-color="white" icon="sensors" />
            <div class="q-ml-md">
              <div class="text-subtitle2 text-weight-medium">MQTT Client</div>
              <div class="text-caption text-grey-7">
                Connect to the broker and watch messages arriving on this ingest's topic, or publish
                a test message.
              </div>
            </div>
          </q-card-section>
        </q-card>

        <mqtt-client-dialog v-model="mqttOpen" :ingest-id="ingestId" :topic="mqttTopic" />
      </div>

      <div :class="toolClass('journal')">
        <q-card flat bordered class="full-height cursor-pointer column" @click="journalOpen = true">
          <q-card-section class="col row items-center no-wrap q-pa-md">
            <q-avatar
              rounded
              size="2.5rem"
              color="deep-purple"
              text-color="white"
              icon="receipt_long"
            />
            <div class="q-ml-md">
              <div class="text-subtitle2 text-weight-medium">Journal</div>
              <div class="text-caption text-grey-7">
                View this ingest's user-facing journal (logs, warnings and errors recorded while
                processing its data).
              </div>
            </div>
          </q-card-section>
        </q-card>

        <journal-dialog v-model="journalOpen" :ingest-id="ingestId" />
      </div>

      <div v-if="triggerType" :class="toolClass('trigger')">
        <q-card flat bordered class="full-height cursor-pointer column" @click="triggerOpen = true">
          <q-card-section class="col row items-center no-wrap q-pa-md">
            <q-avatar rounded size="2.5rem" color="primary" text-color="white" icon="sync" />
            <div class="q-ml-md">
              <div class="text-subtitle2 text-weight-medium">Trigger Sync</div>
              <div class="text-caption text-grey-7">{{ triggerDescription }}</div>
            </div>
          </q-card-section>
        </q-card>

        <trigger-external-api-dialog
          v-if="triggerType === 'external-api'"
          v-model="triggerOpen"
          :ids_to_trigger="[ingestId]"
        />
        <trigger-external-sftp-dialog
          v-else-if="triggerType === 'external-sftp'"
          v-model="triggerOpen"
          :ingest_id="ingestId"
        />
      </div>

      <div v-if="triggerType" :class="toolClass('schedule')">
        <q-card
          flat
          bordered
          class="full-height cursor-pointer column"
          @click="scheduleOpen = true"
        >
          <q-card-section class="col row items-center no-wrap q-pa-md">
            <q-avatar rounded size="2.5rem" color="teal" text-color="white" icon="schedule" />
            <div class="q-ml-md">
              <div class="text-subtitle2 text-weight-medium">Scheduled Runs</div>
              <div class="text-caption text-grey-7">
                See when this ingest syncs automatically and when its next runs start, including any
                additional scheduled resyncs.
              </div>
            </div>
          </q-card-section>
        </q-card>

        <ingest-schedule-dialog v-model="scheduleOpen" :ingest-id="ingestId" />
      </div>

      <div v-if="showReparse" :class="toolClass('reparse')">
        <q-card flat bordered class="full-height cursor-pointer column" @click="reparseOpen = true">
          <q-card-section class="col row items-center no-wrap q-pa-md">
            <q-avatar rounded size="2.5rem" color="orange" text-color="white" icon="replay" />
            <div class="q-ml-md">
              <div class="text-subtitle2 text-weight-medium">Reparse Files</div>
              <div class="text-caption text-grey-7">
                Parse files of this ingest's storage bucket again for a chosen time range,
                optionally with a different parser.
              </div>
            </div>
          </q-card-section>
        </q-card>

        <trigger-reparse-dialog
          v-model="reparseOpen"
          :ingest_id="ingestId"
          :permission-group-id="permissionGroupId"
        />
      </div>
    </q-card-section>
  </q-card>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import type { IngestStorageService } from '@/services/factoryIngestStorageService';
import { publicAsset } from '@/utils/public_asset';
import S3ExplorerDialog from '@/components/S3ExplorerDialog.vue';
import MqttClientDialog from '@/components/MqttClientDialog.vue';
import JournalDialog from '@/components/JournalDialog.vue';
import TriggerExternalApiDialog from '@/components/TriggerExternalApiDialog.vue';
import TriggerExternalSftpDialog from '@/components/TriggerExternalSftpDialog.vue';
import TriggerReparseDialog from '@/components/TriggerReparseDialog.vue';
import IngestScheduleDialog from '@/components/IngestScheduleDialog.vue';
import { useAuthStore } from '@/stores/authStore';

type TriggerType = 'external-api' | 'external-sftp';

const { uuid, service, mqttTopic, triggerType, reparseable, permissionGroupId } = defineProps<{
  uuid?: string | null;
  ingestId: number;
  service?: IngestStorageService | undefined;
  bucketName?: string | undefined;
  mqttTopic?: string | undefined;
  triggerType?: TriggerType;
  reparseable?: boolean;
  permissionGroupId?: number | null;
}>();

const explorerOpen = ref(false);
const mqttOpen = ref(false);
const journalOpen = ref(false);
const triggerOpen = ref(false);
const scheduleOpen = ref(false);
const grafanaLogo = publicAsset('icons/grafana_icon.png');
const authStore = useAuthStore();
const reparseOpen = ref(false);
const showReparse = computed(() => !!reparseable && authStore.canReparse);

const visualizationUrl = computed(() =>
  uuid ? `${window.location.origin}/visualization/d/${encodeURIComponent(uuid)}?orgId=1` : '',
);

const TRIGGER_DESCRIPTIONS: Record<TriggerType, string> = {
  'external-api': "Manually (re)synchronise this ingest's historic data for a chosen time range.",
  'external-sftp':
    "Manually (re)synchronise files from the external FTP/SFTP storage into this ingest's internal S3 bucket for a chosen time range.",
};

const triggerDescription = computed(() => (triggerType ? TRIGGER_DESCRIPTIONS[triggerType] : ''));

// Visible tools, in render order. Drives the grid: tools pair up two-per-row,
// but a tool left alone on its row (a single tool, or the trailing one of an
// odd count) spans the full width instead of leaving a gap.
const visibleTools = computed(() => {
  const tools: string[] = [];
  if (visualizationUrl.value) tools.push('grafana');
  if (service) tools.push('explorer');
  if (mqttTopic) tools.push('mqtt');
  tools.push('journal');
  if (triggerType) tools.push('trigger', 'schedule');
  if (showReparse.value) tools.push('reparse');
  return tools;
});

function toolClass(key: string): string {
  const tools = visibleTools.value;
  const isLast = tools.indexOf(key) === tools.length - 1;
  const isAloneOnRow = isLast && tools.length % 2 === 1;
  return isAloneOnRow ? 'col-12' : 'col-12 col-md-6';
}

function openGrafana() {
  if (visualizationUrl.value) {
    window.open(visualizationUrl.value, '_blank', 'noopener,noreferrer');
  }
}
</script>
