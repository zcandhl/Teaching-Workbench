<script setup lang="ts">
defineProps<{ name: string }>()
const paths: Record<string, string> = {
  calendar: 'M3 4h18v17a1 1 0 001 1h16a1 1 0 001-1V4M8 2v4M16 2v4M3 10h18',
  check: 'M9 11l3 3 8-8M20 12v6a2 2 0 01-2 2H6a2 2 0 01-2-2V6',
  chart: 'M4 20V10M10 20V4M16 20v-7M22 20H2',
  doc: 'M6 3h9l5 5v13a2 2 0 01-2 2H6a2 2 0 01-2-2V5a2 2 0 012-2zM14 3v6h6',
  build: 'M3 21V8l9-5 9 5v13M9 21v-7h6v7',
  list: 'M4 6h16M4 12h16M4 18h10',
  user: 'M12 12a4 4 0 100-8 4 4 0 000 8zM4 21c0-4 4-6 8-6s8 2 8 6'
}
</script>

<template>
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
    <path :d="paths[name] ?? paths.list" />
  </svg>
</template>

<style scoped>
svg { width: 15px; height: 15px; display: block; }
</style>
