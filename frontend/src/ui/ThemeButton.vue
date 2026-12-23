<script setup lang="ts">
import Icon from './Icon.vue'
import { dark, swapTheme, themeLabel } from './theme'

/** Swaps light and dark for the whole app. The Settings page can also follow the system. */
</script>

<template>
  <button class="icon-button" type="button" :aria-label="themeLabel" :title="themeLabel" @click="swapTheme"><Icon :name="dark ? 'sun' : 'moon'" /></button>
</template>
