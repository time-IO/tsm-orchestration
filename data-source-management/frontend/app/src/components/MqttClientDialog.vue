<template>
  <q-dialog
    v-model="showDialog"
    :maximized="$q.screen.lt.md"
    backdrop-filter="blur(4px) saturate(150%)"
    @keydown.esc="showDialog = false"
    @show="openConnection"
    @hide="connectionStore.close"
  >
    <q-card
      class="q-pa-sm column no-wrap"
      :style="$q.screen.lt.md ? undefined : 'width: 60vw; max-width: 80vw; height: 80vh'"
    >
      <q-card-section class="row no-wrap items-center q-pb-none">
        <div class="text-h6 ellipsis" style="min-width: 0">Message History</div>
        <q-btn
          class="q-ml-md no-wrap"
          style="flex-shrink: 0"
          :outline="!isLive"
          :unelevated="isLive"
          :color="isLive ? 'negative' : 'grey-7'"
          icon="fiber_manual_record"
          label="Live"
          size="sm"
          dense
          padding="2px 8px"
          @click="enableLive"
        >
          <q-tooltip>
            {{
              isLive
                ? 'New messages appear automatically'
                : 'Click to show the newest messages automatically'
            }}
          </q-tooltip>
        </q-btn>
        <q-space />
        <q-btn
          class="q-ml-sm q-mr-sm no-pointer-events"
          style="flex-shrink: 0"
          unelevated
          :color="statusDisplay.color"
          :label="statusDisplay.label"
          size="sm"
          dense
          padding="2px 8px"
          :ripple="false"
          tabindex="-1"
        />
        <q-btn v-close-popup dense flat round icon="close" />
      </q-card-section>

      <q-card-section class="q-pt-sm col column no-wrap" style="min-height: 0">
        <mqtt-message-table ref="messageTable" :ingest-id="ingestId" />
      </q-card-section>

      <q-card-section class="q-pt-none">
        <div class="text-h6 q-mb-sm">Publish a test message</div>
        <mqtt-publish-form
          v-model:payload="publishPayload"
          :topic="topic"
          :connected="isConnected"
          @publish="connectionStore.publish"
        />
      </q-card-section>
    </q-card>
  </q-dialog>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, useTemplateRef } from 'vue';
import { storeToRefs } from 'pinia';
import { useQuasar } from 'quasar';
import MqttMessageTable from '@/components/MqttMessageTable.vue';
import MqttPublishForm from '@/components/MqttPublishForm.vue';
import { useMqttLiveConnectionStore } from '@/stores/mqttLiveConnectionStore';

const showDialog = defineModel<boolean>({ default: false });
const { ingestId, topic } = defineProps<{
  ingestId: number;
  topic: string;
}>();

const $q = useQuasar();
const messageTable = useTemplateRef('messageTable');
const publishPayload = ref('');

const connectionStore = useMqttLiveConnectionStore();
const { status, isConnected, statusDisplay } = storeToRefs(connectionStore);

function openConnection() {
  connectionStore.open(ingestId, {
    onMessage: () => messageTable.value?.refreshIfShowingNewest(),
    onPublished: () => {
      publishPayload.value = '';
      $q.notify({ type: 'positive', message: 'Message published', timeout: 800 });
    },
  });
}

onUnmounted(() => connectionStore.close());

const isLive = computed(() => isConnected.value && (messageTable.value?.showsNewest ?? false));

function enableLive() {
  if (isLive.value) return;
  if (status.value === 'closed' || status.value === 'error') {
    openConnection();
  }
  messageTable.value?.showNewest();
}
</script>
