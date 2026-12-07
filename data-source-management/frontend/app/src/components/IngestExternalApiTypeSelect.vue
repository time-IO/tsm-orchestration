<template>
  <q-select
    filled
    v-model="model"
    v-bind="$attrs"
    option-value="id"
    option-label="name"
    :options="options"
    clearable
    emit-value
    label="API type"
    hint="Select the API type"
  />
</template>

<script setup lang="ts">
import { QSelect } from 'quasar';
import { EXTERNAL_APIS } from '@/utils/external_api_utils';

const model = defineModel();

const options = EXTERNAL_APIS.map((api) => ({ id: api.name, name: api.label }));
</script>

<style scoped></style>
