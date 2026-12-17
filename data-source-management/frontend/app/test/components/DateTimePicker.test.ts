import { installQuasarPlugin } from '@quasar/quasar-app-extension-testing-unit-vitest';
import { mount } from '@vue/test-utils';
import { QBtn, QDate, QPopupProxy, QTabs, QTime } from 'quasar';
import { describe, expect, it } from 'vitest';
import type { Component } from 'vue';

import DateTimePicker from '@/components/DateTimePicker.vue';

installQuasarPlugin();

const DATE = '2024-01-02 03:04:05';

const mountPicker = (props: { modelValue?: string } = {}, attrs: Record<string, unknown> = {}) =>
  mount(DateTimePicker, {
    props,
    attrs,
    global: {
      stubs: { QPopupProxy: { template: '<div class="popup"><slot /></div>' } },
    },
  });

describe('DateTimePicker', () => {
  it('shows the modelValue in the input', () => {
    const wrapper = mountPicker({ modelValue: DATE });

    expect(wrapper.find('input').element.value).toBe(DATE);
  });

  it('updates the input when the modelValue prop changes', async () => {
    const wrapper = mountPicker({ modelValue: DATE });

    await wrapper.setProps({ modelValue: '2025-12-31 23:59:59' });

    expect(wrapper.find('input').element.value).toBe('2025-12-31 23:59:59');
  });

  it('emits update:modelValue when the user types a value', async () => {
    const wrapper = mountPicker();

    await wrapper.find('input').setValue(DATE);

    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([DATE]);
  });

  it('initializes the date and time pickers when the popup opens', async () => {
    const wrapper = mountPicker({ modelValue: DATE });

    wrapper.findComponent(QPopupProxy).vm.$emit('before-show');
    await wrapper.vm.$nextTick();

    expect(wrapper.findComponent(QDate).props('modelValue')).toBe(DATE);

    wrapper.findComponent(QTabs).vm.$emit('update:modelValue', 'time');
    await wrapper.vm.$nextTick();

    expect(wrapper.findComponent(QTime).props('modelValue')).toBe(DATE);
  });

  it.for<{ name: string; component: Component }>([
    { name: 'QDate', component: QDate },
    { name: 'QTime', component: QTime },
  ])('commits a value selected with $name only after clicking OK', async ({ component }) => {
    const wrapper = mountPicker({ modelValue: DATE });
    const updatedDate = '2025-12-31 23:59:59';

    wrapper.findComponent(QPopupProxy).vm.$emit('before-show');
    await wrapper.vm.$nextTick();

    if (component === QTime) {
      wrapper.findComponent(QTabs).vm.$emit('update:modelValue', 'time');
      await wrapper.vm.$nextTick();
    }

    wrapper.findComponent(component).vm.$emit('update:modelValue', updatedDate);
    await wrapper.vm.$nextTick();

    expect(wrapper.emitted('update:modelValue')).toBeUndefined();

    const okButton = wrapper
      .findAllComponents(QBtn)
      .find((button) => button.props('label') === 'OK');

    expect(okButton).toBeDefined();
    await okButton!.trigger('click');

    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([updatedDate]);
  });
});
