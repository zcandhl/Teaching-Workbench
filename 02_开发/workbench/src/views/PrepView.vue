<script setup lang="ts">
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkbench } from '@/stores/workbench'

const store = useWorkbench()
const { prep } = storeToRefs(store)

const labels = { have: '已有', doing: '生成中', miss: '缺' } as const
const toneOf = (s: 'have' | 'doing' | 'miss') =>
  s === 'have' ? 'b-ok' : s === 'doing' ? 'b-idle' : 'b-bad'

const coverage = computed(() => {
  const total = prep.value.length * 4
  const done = prep.value.reduce(
    (acc, r) => acc + [r.slides, r.script, r.topology, r.exercises].filter(s => s === 'have').length,
    0
  )
  return Math.round((done / total) * 100)
})
</script>

<template>
  <div class="phead">
    <h1>备课资源</h1>
    <p>按周次排，缺哪一项一眼可见 · 演示数据（待接本校教学进度）</p>
  </div>

  <div class="card">
    <div class="card-h">
      <span class="t">资源清单</span>
      <span class="h-sub">课 / 讲稿 / 拓扑 / 习题 四件套</span>
      <div class="rt">
        <span class="badge b-idle">生成能力未接入</span>
        <button class="btn sm" disabled title="AI 生成接口未接入，暂不可用">生成课件</button>
        <button class="btn sm" disabled title="AI 生成接口未接入，暂不可用">生成讲稿</button>
        <button class="btn sm" disabled title="AI 生成接口未接入，暂不可用">出实验拓扑</button>
      </div>
    </div>
    <div style="padding: 2px 6px 6px; overflow: auto">
      <table class="tb">
        <thead>
          <tr>
            <th style="width: 92px">周次</th><th style="width: 34%">课题</th>
            <th>课件</th><th>讲稿</th><th>实验拓扑</th><th>课堂习题</th><th style="width: 100px">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in prep" :key="r.week">
            <td style="white-space: nowrap">{{ r.week }}</td>
            <td style="color: var(--ink); font-weight: 500">{{ r.topic }}</td>
            <td><span class="badge" :class="toneOf(r.slides)">{{ labels[r.slides] }}</span></td>
            <td><span class="badge" :class="toneOf(r.script)">{{ labels[r.script] }}</span></td>
            <td><span class="badge" :class="toneOf(r.topology)">{{ labels[r.topology] }}</span></td>
            <td><span class="badge" :class="toneOf(r.exercises)">{{ labels[r.exercises] }}</span></td>
            <td><button class="btn sm" disabled title="AI 生成接口未接入，暂不可用">{{ r.topology === 'miss' ? '一键生成' : '补拓扑' }}</button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="footnote" style="padding: 0 16px 14px; margin: 0">
      生成物直接落到对应课程目录，保留你的二次修改；材料库只登记路径，不复制副本。
    </p>
  </div>
</template>

<style scoped>
.phead { margin-bottom: 18px; }
.phead h1 { margin: 0; font-size: 22px; letter-spacing: 0.3px; }
.phead p { margin: 4px 0 0; font-size: 12px; color: var(--ink3); }
</style>

