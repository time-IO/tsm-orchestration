<template>
  <q-input
    v-model="model"
    :label="label"
    :class="!Dark.isActive && 'bg-white'"
    mask="####-##-## ##:##:##"
    placeholder="YYYY-MM-DD HH:mm:ss"
    dense
    outlined
    hide-bottom-space
  >
    <template #append>
      <q-icon name="edit_calendar" class="cursor-pointer q-ml-xs text-primary">
        <q-popup-proxy
          v-model="popup"
          cover
          transition-show="scale"
          transition-hide="scale"
          @before-show="initPicker"
        >
          <div class="q-pa-sm datetime-picker">
            <q-tabs
              v-model="activeTab"
              active-color="primary"
              indicator-color="primary"
              align="justify"
              dense
              narrow-indicator
              no-caps
            >
              <q-tab name="date" icon="event" label="Date" />
              <q-tab name="time" icon="access_time" label="Time" />
            </q-tabs>

            <q-separator />

            <q-tab-panels v-model="activeTab" animated>
              <q-tab-panel name="date" class="q-pa-none">
                <q-date
                  v-model="draft"
                  :mask="dateTimeMask"
                  class="full-width"
                  flat
                  square
                  today-btn
                />
              </q-tab-panel>

              <q-tab-panel name="time" class="q-pa-none">
                <q-time
                  v-model="draft"
                  :mask="dateTimeMask"
                  class="full-width"
                  format24h
                  with-seconds
                  flat
                  square
                  now-btn
                />
              </q-tab-panel>
            </q-tab-panels>

            <q-separator />

            <div class="text-center text-caption q-py-sm">
              {{ draft }}
            </div>

            <div class="row items-center justify-end q-gutter-sm">
              <q-btn
                v-close-popup
                label="Cancel"
                color="primary"
                flat
                dense
              />

              <q-btn
                label="OK"
                color="primary"
                flat
                dense
                :disable="!draft"
                @click="confirm"
              />
            </div>
          </div>
        </q-popup-proxy>
      </q-icon>
    </template>
  </q-input>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { Dark, date } from 'quasar';

const { label = 'Select begin date' } = defineProps<{
  label?: string;
}>();

const model = defineModel<string | undefined>();

const dateTimeMask = 'YYYY-MM-DD HH:mm:ss';

const popup = ref(false);
const draft = ref<string | null>(null);
const activeTab = ref<'date' | 'time'>('date');

function initPicker() {
  activeTab.value = 'date';
  draft.value = model.value ||
    date.formatDate(new Date(), dateTimeMask);
}

function confirm() {
  model.value = draft.value ?? undefined;
  popup.value = false;
}
</script>

<style scoped>
.datetime-picker {
  width: 320px;
  max-width: 100%;
}
</style>
