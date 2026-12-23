<script setup lang="ts">
import { HOME } from '../app.config'
</script>

<template>
  <div class="page">
    <h2>Page not found</h2>
    <p>Nothing is at this address.</p>
    <p><RouterLink :to="HOME">Go to the first page</RouterLink></p>
  </div>
</template>
