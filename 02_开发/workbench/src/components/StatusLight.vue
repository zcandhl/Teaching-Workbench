<script setup lang="ts">
defineProps<{
  name: string
  tone: 'ok' | 'warn' | 'bad'
  text: string
}>()
</script>

<template>
  <span class="lt" :class="tone">
    <i></i>{{ name }} · {{ text }}
  </span>
</template>

<style scoped>
.lt {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: #b9cfe5;
}
.lt i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #647b93;
  box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.06);
}
.lt.ok i { background: #39d08c; }
.lt.warn i { background: #f0b84a; }
.lt.bad i { background: #f07461; }
</style>
