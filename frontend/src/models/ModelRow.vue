<script setup lang="ts">
import { computed } from 'vue'
import type { Build, Model } from '../api/api'
import { megabytes } from '../lib/size'
import { kindOf, slotTitle } from '../slots/kinds'
import Icon from '../ui/Icon.vue'
import { buildState } from './build-state'

/** One model of the catalog; its builds show when it is open. */
const props = defineProps<{ model: Model; busy: boolean; loading?: Build }>()
const emit = defineEmits<{ download: [build: Build]; remove: [build: Build]; speed: [build: Build] }>()

const downloaded = computed(() => props.model.builds.filter((build) => build.downloaded).length)
const builds = computed(() => props.model.builds.map((build) => ({ build, name: `${build.quant} / ${build.engine}`, ...buildState(build) })))
</script>

<template>
  <details>
    <summary>
      <Icon :name="kindOf(model.slot).icon" />
      <span class="title">{{ model.title }}</span>
      <span class="small muted kind">{{ slotTitle(model.slot) }}</span>
      <span class="badge" :class="{ positive: downloaded }">{{ downloaded }} of {{ model.builds.length }} downloaded</span>
    </summary>
    <ul class="builds">
      <li v-for="{ build, name, blocked, label, tone, details } in builds" :key="name">
        <div class="what">
          <p class="row wrap"><strong class="mono">{{ name }}</strong><span class="badge" :class="tone">{{ label }}</span><span v-if="build.file_mb" class="small muted number">{{ megabytes(build.file_mb) }}</span></p>
          <p v-if="details" class="small muted">{{ details }}</p>
        </div>
        <button v-if="build.has_options" class="icon-button" type="button" aria-haspopup="dialog" :aria-label="`Speed settings of ${model.title} ${name}`" title="Speed settings" @click="emit('speed', build)"><Icon name="sliders" /></button>
        <button v-if="build.downloaded" class="icon-button error" type="button" aria-haspopup="dialog" :disabled="busy" :aria-label="`Delete ${model.title} ${name}`" title="Delete files" @click="emit('remove', build)"><Icon name="trash" /></button>
        <button v-else class="icon-button" type="button" :disabled="busy || blocked" :aria-label="`Download ${model.title} ${name}`" title="Download" @click="emit('download', build)"><span v-if="loading?.quant === build.quant && loading.engine === build.engine" class="spinner" /><Icon v-else name="download" /></button>
      </li>
      <li v-if="!builds.length" class="muted">No builds in the catalog.</li>
    </ul>
  </details>
</template>

<style scoped>
summary { padding-block: 8px; }
summary .icon { color: var(--muted); }
.title { min-width: 0; overflow-wrap: anywhere; }
.kind { flex: 1; font-weight: 400; }
summary .badge { font-weight: 400; }
details > .builds { margin: 0; padding: 0; border-top: 1px solid var(--line); background: var(--panel); list-style: none; }
.builds li { display: flex; align-items: center; gap: 4px; min-height: 52px; padding: 8px 12px 8px 14px; }
.builds li + li { border-top: 1px solid var(--line); }
.what { flex: 1; display: grid; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
@media (max-width: 767px) {
  .title { flex: 1; }
  .kind { display: none; }
}
</style>
