<template>
  <q-select
    filled
    v-model="model"
    v-bind="$attrs"
    :options="fetchedOptions"
    @filter="filterOptions"
    :label="label ? label : 'Permission Group *'"
    @virtual-scroll="onVirtualScroll"
    option-value="id"
    :option-label="(opt) => opt?.name?.replace(/^[^:]*:\s*/, '') ?? opt?.name"
    emit-value
    map-options
    clearable
    use-input
    :disable="disable"
    :hint="disable ? undefined : 'Permission Group cannot be changed after creation'"
    :rules="rules"
  />
</template>

<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue';
import { usePermissionGroupStore } from '@/stores/permissionGroupStore';
import { QSelect, useQuasar } from 'quasar';
import type { PermissionGroup } from '@/services/permission_group/types';

const permissionGroupStore = usePermissionGroupStore();
const $q = useQuasar();

const model = defineModel();

const { preselectedItem, disable = false } = defineProps<{
  rules?: Array<(val: unknown) => string | boolean>;
  preselectedItem?: PermissionGroup | null | undefined;
  label?: string;
  disable?: boolean;
}>();

// Pagination state
const currentPage = ref(1);
const pageSize = ref(50); // or your desired page size
const paginationTotal = ref(0);
const paginationLoading = ref(false);
const allPagesFetched = ref(false);
const searchTerm = ref('');

const fetchedOptions = ref<PermissionGroup[]>([]);

onMounted(async () => {
  await fetchOptions();
});

watch(
  () => preselectedItem,
  (newValue) => {
    if (newValue != null) {
      includeItemIfMissing();
    }
  },
);

function includeItemIfMissing() {
  if (preselectedItem) {
    const isItemMissing = !fetchedOptions.value.some((option) => option.id === preselectedItem.id);
    if (isItemMissing) {
      fetchedOptions.value = [...fetchedOptions.value, preselectedItem];
    }
  }
}

async function fetchOptions(page = 1) {
  if (page > 1 && (paginationLoading.value || allPagesFetched.value)) return;

  paginationLoading.value = true;
  try {
    const response = await permissionGroupStore.dispatchGetList(
      page,
      pageSize.value,
      searchTerm.value || undefined,
    );
    paginationTotal.value = response.total;
    const newItems = response.items;

    // Only add new items if not already included (avoid duplicates)
    const currentIds = new Set(page === 1 ? [] : fetchedOptions.value.map((i) => i.id));
    const uniqueNewItems = newItems.filter((item) => !currentIds.has(item.id));

    if (page === 1) {
      fetchedOptions.value = uniqueNewItems;
    } else {
      fetchedOptions.value = [...fetchedOptions.value, ...uniqueNewItems];
    }

    // If loaded items < page size, we've reached the end
    allPagesFetched.value = newItems.length < pageSize.value;
    currentPage.value = page + 1;
  } catch {
    $q.notify({
      position: 'top',
      type: 'negative',
      message: 'Failed to fetch permission groups',
    });
  } finally {
    paginationLoading.value = false;
  }
}

// Initial load (page 1)
async function filterOptions(val: string, update: (cb: () => void) => void) {
  if (val !== searchTerm.value) {
    searchTerm.value = val;
    await fetchOptions(1);
  }
  // end field's loading state
  update(() => {});
}

async function onVirtualScroll({ to, ref }: { to: number; ref?: { refresh: () => void } }) {
  const lastIndex = fetchedOptions.value.length - 1;

  if (
    !paginationLoading.value &&
    !allPagesFetched.value &&
    to >= lastIndex - 2 // trigger slightly before end for smoother UX
  ) {
    await nextTick(async () => {
      await fetchOptions(currentPage.value);
      await nextTick(() => {
        ref?.refresh(); // Important: refresh virtual list after data update
      });
    });
  }
}
</script>

<style scoped></style>
