<script setup lang="ts">
import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkbench } from '@/stores/workbench'

const store = useWorkbench()
const { reportPhrase, summary } = storeToRefs(store)
const copied = ref(false)

async function copy() {
  try {
    await navigator.clipboard.writeText(reportPhrase.value)
  } catch {
    /* 剪贴板不可用时忽略，浏览器会给出降级提示 */
  }
  copied.value = true
  setTimeout(() => (copied.value = false), 1800)
}
</script>

<template>
  <div class="talk">{{ reportPhrase }}</div>
  <div class="keys">
    <span class="chip">全勤时：无缺席</span>
    <span class="chip">多类请假：按类型分列</span>
    <span class="chip">旷课追加：旷课X人（姓名）</span>
    <span class="chip" :class="{ on: copied }" @click="copy">{{ copied ? '已复制' : '复制' }}</span>
  </div>
  <div class="foot">
    模板结构：班级，节次，《课程》，应到N人，实到M人，[请假类型K人（姓名）]。
    <span class="right">
      <button class="btn sm primary" @click="copy">复制文本</button>
    </span>
  </div>
  <p class="hint">出勤率 {{ summary.rate }}% · 应到 {{ summary.expected }} · 实到 {{ summary.present }}</p>
</template>

<style scoped>
.talk {
  background: linear-gradient(180deg, #fbfcfe, #f7f9fb);
  border: 1px dashed #cfdbe8;
  border-radius: 12px;
  padding: 14px 16px;
  font-size: 13px;
  line-height: 1.9;
  color: var(--ink);
  letter-spacing: 0.2px;
}
.keys { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }
.foot {
  display: flex;
  align-items: center;
  margin-top: 12px;
  font-size: 10.5px;
  color: var(--ink3);
  gap: 10px;
}
.foot .right { margin-left: auto; }
.hint { margin: 8px 0 0; font-size: 10.5px; color: var(--ink3); }
</style>

