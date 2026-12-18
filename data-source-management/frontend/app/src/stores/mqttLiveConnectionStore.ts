import { markRaw } from 'vue';
import { defineStore, acceptHMRUpdate } from 'pinia';
import { Notify } from 'quasar';
import { useAuthStore } from '@/stores/authStore';
import { MqttLiveConnection } from '@/services/ingest_mqtt_client';
import type { MqttLiveHandlers } from '@/services/ingest_mqtt_client/types';

export type MqttConnectionStatus = 'connecting' | 'connected' | 'closed' | 'error';

const STATUS_DISPLAY: Record<MqttConnectionStatus, { label: string; color: string }> = {
  connecting: { label: 'Connecting…', color: 'orange' },
  connected: { label: 'Connected', color: 'positive' },
  closed: { label: 'Disconnected', color: 'grey' },
  error: { label: 'Error', color: 'negative' },
};

export const useMqttLiveConnectionStore = defineStore('mqttLiveConnection', {
  state: (): { status: MqttConnectionStatus; connection: MqttLiveConnection | null } => ({
    status: 'closed',
    connection: null,
  }),

  getters: {
    isConnected: (state) => state.status === 'connected',
    statusDisplay: (state) => STATUS_DISPLAY[state.status],
  },

  actions: {
    open(ingestId: number, handlers: Pick<MqttLiveHandlers, 'onMessage' | 'onPublished'>) {
      this.close();
      this.status = 'connecting';
      const token = useAuthStore().accessToken;
      if (!token) {
        this.status = 'error';
        Notify.create({ type: 'negative', message: 'Not authenticated' });
        return;
      }
      const connection = new MqttLiveConnection(ingestId, token, {
        ...handlers,
        onConnected: () => {
          this.status = 'connected';
        },
        onError: (detail) => {
          this.status = 'error';
          Notify.create({ type: 'negative', message: detail });
        },
        onClose: () => {
          if (this.status !== 'error') {
            this.status = 'closed';
          }
        },
      });
      connection.connect();
      this.connection = markRaw(connection);
    },

    close() {
      this.connection?.close();
      this.connection = null;
      this.status = 'closed';
    },

    publish(topicSuffix: string, payload: string) {
      if (!this.isConnected || !this.connection) return;
      this.connection.publish(topicSuffix, payload);
    },
  },
});

if (import.meta.hot) {
  import.meta.hot.accept(acceptHMRUpdate(useMqttLiveConnectionStore, import.meta.hot));
}
