<script setup lang="ts">
defineProps<{ title: string; sub?: string }>()
</script>

<template>
  <div class="sect-h">
    <h2>{{ title }}</h2>
    <span v-if="sub" class="sub">{{ sub }}</span>
    <div class="rt"><slot /></div>
  </div>
</template>
