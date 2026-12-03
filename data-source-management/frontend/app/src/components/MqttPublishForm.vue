<template>
  <q-input
    v-model="payload"
    class="mqtt-payload-input"
    outlined
    type="textarea"
    rows="4"
    label="Payload"
  />
  <div class="row q-col-gutter-x-md q-col-gutter-y-sm items-start q-pt-md">
    <div class="col-12 col-md row no-wrap items-start">
      <div class="mqtt-topic-prefix" :title="`${topic}/`">{{ topic }}/</div>
      <q-input
        v-model="topicSuffix"
        class="col mqtt-topic-suffix"
        dense
        outlined
        placeholder="Sub-topic"
        hint="Leave empty to publish to the base topic"
      />
    </div>
    <div class="col-12 col-md-auto row justify-end">
      <q-btn
        color="primary"
        icon="publish"
        label="Publish"
        style="height: 40px"
        :disable="!canPublish"
        @click="emit('publish', topicSuffix, payload)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';

const payload = defineModel<string>('payload', { required: true });
const { topic, connected } = defineProps<{
  topic: string;
  connected: boolean;
}>();

const emit = defineEmits<{
  publish: [topicSuffix: string, payload: string];
}>();

const topicSuffix = ref('');

const canPublish = computed(() => connected && payload.value.trim() !== '');
</script>

<style scoped>
.mqtt-payload-input :deep(textarea) {
  font-family: monospace;
}

.mqtt-topic-prefix {
  min-width: 0;
  height: 40px;
  line-height: 38px;
  padding: 0 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  border: 1px solid rgba(0, 0, 0, 0.24);
  border-right: none;
  border-radius: 4px 0 0 4px;
  background-color: #f5f5f5;
  color: rgba(0, 0, 0, 0.6);
  white-space: nowrap;
}

.mqtt-topic-suffix {
  min-width: 140px;
}

.mqtt-topic-suffix :deep(.q-field__control),
.mqtt-topic-suffix :deep(.q-field__control::before),
.mqtt-topic-suffix :deep(.q-field__control::after) {
  border-top-left-radius: 0;
  border-bottom-left-radius: 0;
}
</style>
