<script setup lang="ts">
import {ref, computed, useId} from "vue"
import Icon from "./Icon.vue"
import MenuPopover from "./MenuPopover.vue"

interface Option {
  label: string
  value: string
  disabled?: boolean
  group?: string | number
}

const props = defineProps<{
  options: Option[]
  value: string
  label?: string
  disabled?: boolean
}>()
const emit = defineEmits<{"update:value": [value: string]}>()
const trigger = ref<HTMLButtonElement>()
const menu = ref<InstanceType<typeof MenuPopover>>()
const expanded = ref(false)
const menuId = useId()
const chosen = computed(() => props.options.find((o) => o.value === props.value))

function onTriggerKey(event: KeyboardEvent) {
  if (event.key !== "ArrowDown") return
  event.preventDefault()
  menu.value?.open(trigger.value)
  menu.value?.focusFirst()
}

function select(value: string) {
  menu.value?.close()
  trigger.value?.focus()
  if (value !== props.value) emit("update:value", value)
}
</script>

<template>
  <div class="select-menu">
    <button ref="trigger" class="dropdown-button" type="button" :disabled="disabled"
      :aria-label="label ? `${label}: ${chosen?.label ?? ''}` : undefined" :aria-expanded="expanded"
      :popovertarget="menuId" @keydown="onTriggerKey">
      <span>{{ chosen?.label || label }}</span> <Icon name="down" />
    </button>
    <MenuPopover :id="menuId" ref="menu" :anchor="trigger" fit :aria-label="label && `${label} options`" @toggle="expanded = $event">
      <template v-for="(o, index) in options" :key="o.value">
        <hr v-if="index > 0 && o.group !== options[index - 1].group" />
        <button type="button" :disabled="o.disabled" :aria-pressed="o.value === value" @click="select(o.value)">
          {{ o.label }}
        </button>
      </template>
    </MenuPopover>
  </div>
</template>
