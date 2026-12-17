<template>
  <q-input
    v-model="model"
    :label="label"
    :class="!Dark.isActive && 'bg-white'"
    :mask="dateTimePickerInputMask"
    :placeholder="dateTimePickerFormat"
    dense
    outlined
    hide-bottom-space
    v-bind="$attrs"
  >
    <template #append>
      <q-icon name="edit_calendar" class="cursor-pointer q-ml-xs text-primary text-grey-8">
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

            <q-tab-panels v-model="activeTab" class="picker-panels" animated>
              <q-tab-panel name="date" class="q-pa-none column no-wrap">
                <q-date
                  v-model="draft"
                  :mask="dateTimePickerInputMask"
                  class="full-width col"
                  flat
                  square
                  today-btn
                />
              </q-tab-panel>

              <q-tab-panel name="time" class="q-pa-none column no-wrap">
                <q-time
                  v-model="draft"
                  :mask="dateTimePickerInputMask"
                  class="full-width col"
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
              <q-btn v-close-popup label="Cancel" color="primary" flat dense />

              <q-btn label="OK" color="primary" flat dense :disable="!draft" @click="confirm" />
            </div>
          </div>
        </q-popup-proxy>
      </q-icon>
    </template>
  </q-input>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { dateTimePickerFormat, dateTimePickerInputMask } from '@/utils/time_utils';
import { Dark, date } from 'quasar';

const { label = 'Select begin date' } = defineProps<{
  label?: string;
}>();

const model = defineModel<string | undefined | null>();

const popup = ref(false);
const draft = ref<string | null>(null);
const activeTab = ref<'date' | 'time'>('date');

function initPicker() {
  activeTab.value = 'date';
  draft.value = model.value || date.formatDate(new Date(), dateTimePickerInputMask);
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

.picker-panels {
  height: 390px;
}
</style>
