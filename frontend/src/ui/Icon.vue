<script setup lang="ts">
defineProps<{
  name: string
  extra?: string
}>()
</script>

<template>
  <svg class="icon" :class="extra" aria-hidden="true"><use :href="`#i-${name}`" /></svg>
</template>
