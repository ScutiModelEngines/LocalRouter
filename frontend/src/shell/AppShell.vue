<script setup lang="ts">
import {computed, ref, watch} from "vue"
import {useRoute} from "vue-router"
import {APP, HOME, NAV} from "../app.config"
import Icon from "../ui/Icon.vue"
import {dark, swapTheme, themeLabel} from "../ui/theme"
import ThemeButton from "../ui/ThemeButton.vue"
import {useNavOrder} from "./useNavOrder"

defineProps<{leaving?: boolean}>()
const emit = defineEmits<{signOut: []}>()

const route = useRoute()
const {items, drag, place, shift, down, track, up, cancel, click, key} = useNavOrder(NAV)
const collapsed = ref(localStorage.getItem(`${APP.key}.sidebar`) === "collapsed")
const tip = ref<{text: string; top: number} | null>(null)

function isActive(to: string) {
  return route.path === to || route.path.startsWith(to + "/")
}

const activeIndex = computed(() => items.value.findIndex((entry) => isActive(entry.to)))

const crumbs = computed(() => {
  const view = String(route.params.view ?? "")
  return [items.value[activeIndex.value]?.label ?? route.meta.title ?? "", view && view[0].toUpperCase() + view.slice(1)].filter(Boolean)
})

function toggle() {
  collapsed.value = !collapsed.value
  localStorage.setItem(`${APP.key}.sidebar`, collapsed.value ? "collapsed" : "expanded")
  tip.value = null
}

function showTip(target: EventTarget | null, text: string) {
  const host = (target as HTMLElement | null)?.closest<HTMLElement>(".shell-nav")
  if (!collapsed.value || !host || drag.value) return
  const box = host.getBoundingClientRect()
  tip.value = {text, top: box.top + box.height / 2}
}
function hideTip() { tip.value = null }

function swap() {
  swapTheme()
  if (tip.value) tip.value.text = themeLabel.value
}

watch([() => route.path, () => !drag.value], hideTip)
</script>

<template>
  <div class="shell" :class="{collapsed}">
    <header class="shell-head">
      <button class="shell-toggle" type="button" :aria-label="collapsed ? 'Expand sidebar' : 'Collapse sidebar'" :aria-expanded="!collapsed" @click="toggle">
        <Icon name="sidebar" />
      </button>
      <RouterLink :to="HOME" class="shell-title">{{ APP.name }}</RouterLink>
      <ol class="crumbs shell-crumbs" aria-label="Breadcrumb">
        <li v-for="crumb in crumbs" :key="crumb">{{ crumb }}</li>
      </ol>
    </header>

    <div class="shell-body">
      <nav class="shell-rail" :class="{selected: activeIndex >= 0, dragging: drag, 'dragging-page': drag?.from === activeIndex}"
        :style="{'--at': place(Math.max(activeIndex, 0))}" aria-label="Main">
        <RouterLink v-for="(item, index) in items" :key="item.to" :to="item.to" class="shell-nav" :class="{held: drag?.from === index}" :style="shift(index)"
          draggable="false" aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
          @pointerdown="down($event, index)" @pointermove="track" @pointerup="up" @pointercancel="cancel" @click.capture="click" @keydown="key($event, index)"
          :aria-current="isActive(item.to) ? 'page' : undefined"
          @mouseenter="showTip($event.currentTarget, item.label)" @mouseleave="hideTip" @focus="showTip($event.currentTarget, item.label)" @blur="hideTip">
          <Icon :name="item.icon" />
          <span>{{ item.label }}</span>
        </RouterLink>
        <div class="grow" />
        <button class="shell-nav" type="button" @click="swap"
          @mouseenter="showTip($event.currentTarget, themeLabel)" @mouseleave="hideTip" @focus="showTip($event.currentTarget, themeLabel)" @blur="hideTip">
          <Icon :name="dark ? 'sun' : 'moon'" />
          <span>{{ themeLabel }}</span>
        </button>
        <button class="shell-nav" type="button"
          @mouseenter="showTip($event.currentTarget, 'Sign out')" @mouseleave="hideTip" @focus="showTip($event.currentTarget, 'Sign out')" @blur="hideTip"
          :aria-disabled="leaving || undefined" @click="emit('signOut')">
          <span v-if="leaving" class="spinner" /><Icon v-else name="logout" />
          <span>Sign out</span>
        </button>
      </nav>

      <main class="shell-main">
        <header class="shell-mhead">
          <RouterLink :to="HOME" class="shell-title">{{ APP.name }}</RouterLink>
          <ThemeButton />
          <button class="icon-button" type="button" aria-label="Sign out" title="Sign out" :aria-disabled="leaving || undefined" @click="emit('signOut')">
            <span v-if="leaving" class="spinner" /><Icon v-else name="logout" />
          </button>
        </header>
        <div class="shell-view">
          <slot />
        </div>
      </main>
    </div>

    <nav class="shell-tabs" aria-label="Main">
      <RouterLink v-for="item in items" :key="item.to" :to="item.to" class="shell-tab"
        :aria-current="isActive(item.to) ? 'page' : undefined">
        <Icon :name="item.icon" />
        <span>{{ item.label }}</span>
      </RouterLink>
    </nav>

    <div v-if="tip" class="shell-tip" role="tooltip" :style="{top: tip.top + 'px', left: collapsed ? '64px' : undefined}">{{ tip.text }}</div>
  </div>
</template>
