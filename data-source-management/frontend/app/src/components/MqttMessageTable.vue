<template>
  <overview-table
    v-model:pagination="pagination"
    :rows="rows"
    :loading="loading"
    :columns="columns"
    storage-key="mqtt-messages"
    :column-widths="columnWidths"
    :column-toggle="false"
    :show-tooltips="false"
    binary-state-sort
    dense
    virtual-scroll
    no-data-label="No messages"
    @request="onRequest"
    @cell-click="onCellClick"
  >
    <template #toolbar>
      <div class="col row items-center mqtt-toolbar">
        <date-time-picker
          v-model="dateFrom"
          clearable
          dense
          hide-bottom-space
          label="Received after"
          class="mqtt-filter"
        />
        <date-time-picker
          v-model="dateTo"
          clearable
          dense
          hide-bottom-space
          label="Received before"
          class="mqtt-filter"
        />
      </div>
    </template>

    <template #value-append="{ col, row }">
      <copy-button v-if="col.name === 'message'" :text="row.message" size="xs" text-color="grey" />
    </template>
  </overview-table>

  <json-content-dialog
    v-model="payloadDialogOpen"
    title="Payload"
    :subtitle="selectedMessage ? formatTimestamp(selectedMessage.timestamp) : undefined"
    :content="selectedMessage?.message ?? null"
  />
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import type { QTableColumn } from 'quasar';
import { useQuasar } from 'quasar';
import CopyButton from '@/components/common/CopyButton.vue';
import JsonContentDialog from '@/components/common/JsonContentDialog.vue';
import OverviewTable from '@/components/common/OverviewTable.vue';
import DateTimePicker from '@/components/DateTimePicker.vue';
import { API } from '@/services';
import type { MqttMessage } from '@/services/ingest_mqtt_messages/types';
import type { QTableRequestProp, QTableRequestPropPagination } from '@/services/types';
import type { ColumnWidths } from '@/utils/overview_table_utils';
import { parseDateTimePickerValue } from '@/utils/time_utils';

const { ingestId } = defineProps<{
  ingestId: number;
}>();

const $q = useQuasar();

const LIVE_REFRESH_DELAY_MS = 1500;
const FILTER_DEBOUNCE_MS = 300;

const rows = ref<MqttMessage[]>([]);
const loading = ref(false);
const pagination = ref<QTableRequestPropPagination>({
  sortBy: 'timestamp',
  descending: true,
  page: 1,
  rowsPerPage: 25,
  rowsNumber: 0,
});
const dateFrom = ref<string | undefined>(undefined);
const dateTo = ref<string | undefined>(undefined);
const selectedMessage = ref<MqttMessage | null>(null);
const payloadDialogOpen = ref(false);

let requestSeq = 0;
let filterTimer: ReturnType<typeof setTimeout> | undefined;
let liveRefreshTimer: ReturnType<typeof setTimeout> | undefined;

const columnWidths: ColumnWidths = {
  timestamp: { min: 10, default: 12, max: 20 },
  message: { min: 20, default: 48 },
};

const formatTimestamp = (value: string) =>
  new Date(value).toLocaleString(undefined, { hourCycle: 'h23' });

const columns: QTableColumn<MqttMessage>[] = [
  {
    name: 'timestamp',
    label: 'Received',
    field: 'timestamp',
    align: 'left',
    sortable: true,
    format: formatTimestamp,
  },
  {
    name: 'message',
    label: 'Payload',
    field: 'message',
    align: 'left',
    classes: 'cursor-pointer',
    style: 'font-family: monospace',
  },
];

const showsNewest = computed(() => {
  const { page, descending } = pagination.value;
  return page === 1 && descending && !dateTo.value;
});

const isUsableFilter = (value: string | undefined | null) =>
  !value || parseDateTimePickerValue(value) !== null;

async function loadMessages(requested: QTableRequestPropPagination) {
  const seq = ++requestSeq;
  loading.value = true;
  try {
    const { data } = await API.ingestMqttMessages.fetchMqttMessages(ingestId, {
      datetime_from: parseDateTimePickerValue(dateFrom.value)?.toISOString(),
      datetime_to: parseDateTimePickerValue(dateTo.value)?.toISOString(),
      page_number: requested.page,
      page_size: requested.rowsPerPage,
      order: requested.descending ? 'desc' : 'asc',
    });
    // drop request if a more recent one exists
    if (seq !== requestSeq) return;
    rows.value = data.mqtt_messages;
    pagination.value = { ...requested, rowsNumber: data.total };
  } catch {
    if (seq === requestSeq) {
      $q.notify({ type: 'negative', message: 'Failed to load MQTT messages' });
    }
  } finally {
    if (seq === requestSeq) loading.value = false;
  }
}

function onRequest({ pagination: requested }: QTableRequestProp) {
  void loadMessages(requested);
}

watch([dateFrom, dateTo], () => {
  if (!isUsableFilter(dateFrom.value) || !isUsableFilter(dateTo.value)) return;
  clearTimeout(filterTimer);
  filterTimer = setTimeout(
    () => void loadMessages({ ...pagination.value, page: 1 }),
    FILTER_DEBOUNCE_MS,
  );
});

function onCellClick(colName: string, row: MqttMessage) {
  if (colName !== 'message') return;
  selectedMessage.value = row;
  payloadDialogOpen.value = true;
}

function showNewest() {
  pagination.value = { ...pagination.value, page: 1, sortBy: 'timestamp', descending: true };
  if (dateTo.value) {
    dateTo.value = undefined;
  } else {
    void loadMessages(pagination.value);
  }
}

function refreshIfShowingNewest() {
  if (!showsNewest.value) return;
  clearTimeout(liveRefreshTimer);
  liveRefreshTimer = setTimeout(() => void loadMessages(pagination.value), LIVE_REFRESH_DELAY_MS);
}

onUnmounted(() => {
  clearTimeout(filterTimer);
  clearTimeout(liveRefreshTimer);
  requestSeq++;
});

defineExpose({ showsNewest, showNewest, refreshIfShowingNewest });
</script>

<style scoped>
.mqtt-toolbar {
  gap: 8px;
}

.mqtt-filter {
  flex: 1 1 260px;
  max-width: 340px;
}
</style>
