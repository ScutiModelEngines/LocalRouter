<script setup lang="ts">
import {onBeforeUnmount, ref} from "vue"
import {positionMenu} from "./useMenuPosition"

const props = defineProps<{
  anchor?: string | HTMLElement
  point?: {x: number; y: number}
  fit?: boolean
  managedKeyboard?: boolean
}>()
const emit = defineEmits<{toggle: [open: boolean]}>()
const menu = ref<HTMLElement>()
const body = ref<HTMLElement>()
const indicator = ref<HTMLElement>()
let source: HTMLElement | undefined
let frame = 0
let resize: ResizeObserver | undefined
let mutations: MutationObserver | undefined

function anchor() {
  return (typeof props.anchor === "string" ? document.getElementById(props.anchor) : props.anchor) ?? source
}

function place() {
  if (menu.value?.matches(":popover-open")) positionMenu(menu.value, {anchor: anchor(), fit: props.fit, point: props.point})
}

function updateFade() {
  const node = body.value
  if (!node) return
  node.toggleAttribute("data-fade-top", node.scrollTop > 1)
  node.toggleAttribute("data-fade-bottom", node.scrollTop + node.clientHeight < node.scrollHeight - 1)
}

function follow() {
  let last = ""
  const step = () => {
    if (!isOpen()) return
    const rect = anchor()?.getBoundingClientRect()
    const size = [rect?.x, rect?.y, rect?.width, rect?.height, innerWidth, visualViewport?.height ?? innerHeight].join()
    if (size !== last) {
      last = size
      place()
    }
    frame = requestAnimationFrame(step)
  }
  frame = requestAnimationFrame(step)
}

function stopWatching() {
  cancelAnimationFrame(frame)
  resize?.disconnect()
  mutations?.disconnect()
}

function onToggle(event: ToggleEvent) {
  const open = event.newState === "open"
  stopWatching()
  if (open) {
    if ("source" in event && event.source instanceof HTMLElement) source = event.source
    place()
    if (props.fit) follow()
    const node = body.value
    if (node) {
      const refresh = () => { place(); updateFade() }
      resize = new ResizeObserver(refresh)
      resize.observe(node)
      mutations = new MutationObserver(refresh)
      mutations.observe(node, {childList: true, subtree: true, characterData: true})
      updateFade()
    }
  } else {
    indicator.value?.classList.remove("visible")
    source = undefined
  }
  emit("toggle", open)
}

function clearPlacement() {
  if (menu.value) delete menu.value.dataset.placed
}

function hover(event: PointerEvent) {
  const bar = indicator.value
  const node = body.value
  if (!bar || !node || props.managedKeyboard) return
  if (event.type === "pointerout") {
    if (!(event.relatedTarget instanceof Node) || !menu.value?.contains(event.relatedTarget)) bar.classList.remove("visible")
    return
  }
  if (event.pointerType === "touch" || !(event.target instanceof Element)) return
  const button = event.target.closest<HTMLButtonElement>("button")
  if (!button || !node.contains(button)) return
  if (button.disabled) {
    bar.classList.remove("visible")
    return
  }
  const bounds = button.getBoundingClientRect()
  bar.style.transform = `translateY(${bounds.top - node.getBoundingClientRect().top + node.scrollTop}px)`
  bar.style.height = `${bounds.height}px`
  bar.classList.add("visible")
}

function buttons() {
  return [...(menu.value?.querySelectorAll<HTMLButtonElement>("button:not([hidden]):not(:disabled)") ?? [])]
}

function onKeydown(event: KeyboardEvent) {
  if (event.defaultPrevented || props.managedKeyboard) return
  if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return
  const items = buttons()
  if (!items.length) return
  event.preventDefault()
  const index = items.findIndex((item) => item === document.activeElement)
  const last = items.length - 1
  const next = event.key === "Home" ? 0 : event.key === "End" ? last
    : event.key === "ArrowDown" ? (index + 1) % items.length : index <= 0 ? last : index - 1
  items[next].focus()
}

function isOpen() { return menu.value?.matches(":popover-open") === true }
function open(trigger?: HTMLElement) {
  source = trigger ?? source
  if (!isOpen() && menu.value) {
    const node = menu.value as HTMLElement & {showPopover(options: {source?: HTMLElement}): void}
    node.showPopover({source: source ?? anchor()})
  }
  place()
}
function close() { if (isOpen()) menu.value?.hidePopover() }
function focusFirst() { buttons()[0]?.focus() }

defineExpose({open, close, isOpen, focusFirst})
onBeforeUnmount(stopWatching)
</script>

<template>
  <div ref="menu" class="menu" popover @beforetoggle="clearPlacement" @toggle="onToggle"
    @keydown="onKeydown" @pointerover="hover" @pointerout="hover">
    <div ref="body" class="menu-body" @scroll.passive="updateFade">
      <span ref="indicator" class="menu-indicator" aria-hidden="true" />
      <slot />
    </div>
  </div>
</template>
