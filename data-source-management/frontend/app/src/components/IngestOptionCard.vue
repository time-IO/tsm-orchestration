<template>
  <q-card flat bordered class="ingest-option-card full-height column no-wrap">
    <q-item style="min-height: 72px; align-items: center">
      <q-item-section>
        <q-item-label>{{ option.label }}</q-item-label>
        <q-item-label caption>{{ option.description }}</q-item-label>
      </q-item-section>
      <q-item-section side>
        <q-btn
          round
          flat
          icon="help_outline"
          class="text-grey"
          :aria-label="`Help for ${option.label} ingest`"
          @click="emit('help', option)"
        >
          <q-tooltip>How this ingest works</q-tooltip>
        </q-btn>
      </q-item-section>
    </q-item>

    <q-space />
    <q-card-actions>
      <q-btn-dropdown
        v-if="option.variantSelect"
        class="full-width"
        color="green"
        icon="add"
        :label="`Create ${option.label} ingest`"
        no-caps
      >
        <q-list>
          <q-item
            v-for="variant in variants"
            :key="variant.name"
            v-close-popup
            clickable
            @click="emit('create', option, variant)"
          >
            <q-item-section>{{ variant.label }}</q-item-section>
            <q-item-section v-if="variant.docsUrl" side>
              <q-btn
                round
                flat
                dense
                size="sm"
                icon="help_outline"
                class="text-grey"
                :aria-label="`${variant.label} API documentation`"
                @click.stop="emit('docs', variant)"
              >
                <q-tooltip>View API documentation</q-tooltip>
              </q-btn>
            </q-item-section>
          </q-item>
        </q-list>
      </q-btn-dropdown>
      <q-btn
        v-else
        class="full-width"
        color="green"
        icon="add"
        :label="`Create ${option.label} ingest`"
        no-caps
        @click="emit('create', option, null)"
      />
    </q-card-actions>
  </q-card>
</template>

<script setup lang="ts">
import type { IngestVariant, IngestOption } from '@/components/ingestOptions';

withDefaults(
  defineProps<{
    option: IngestOption;
    variants?: IngestVariant[];
  }>(),
  { variants: () => [] },
);

const emit = defineEmits<{
  /** The help button was clicked. */
  help: [option: IngestOption];
  /** The create button was clicked; `variant` is the chosen variant for ingests with a variant select. */
  create: [option: IngestOption, variant: IngestVariant | null];
  /** The documentation button of a variant in the dropdown was clicked. */
  docs: [variant: IngestVariant];
}>();
</script>

<style scoped lang="scss">
.ingest-option-card > * {
  flex-shrink: 0;
}

.ingest-option-card > .q-space {
  flex-shrink: 1;
}
</style>
