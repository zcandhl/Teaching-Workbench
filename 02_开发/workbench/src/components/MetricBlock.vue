<script setup lang="ts">
defineProps<{ label: string; value: string; unit?: string }>()
</script>

<template>
  <div class="metric">
    <span>{{ label }}</span>
    <b>{{ value }}<small v-if="unit">{{ unit }}</small></b>
  </div>
</template>

<style scoped>
.metric {
  padding: 0 16px;
  border-left: 1px solid rgba(255, 255, 255, 0.1);
  min-width: 96px;
}
.metric:first-child {
  border-left: none;
  padding-left: 0;
}
.metric span {
  display: block;
  font-size: 10.5px;
  color: #8fb3dc;
  letter-spacing: 0.6px;
  white-space: nowrap;
}
.metric b {
  display: block;
  font-size: 26px;
  font-weight: 700;
  line-height: 1.25;
  margin-top: 3px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.metric b small {
  font-size: 11px;
  font-weight: 400;
  color: #a8c4e0;
  margin-left: 3px;
}
</style>
