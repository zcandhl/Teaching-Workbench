<script setup lang="ts">
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkbench } from '@/stores/workbench'

const store = useWorkbench()
const { quality } = storeToRefs(store)

const stateLabel = { done: '已完成', doing: '进行中', todo: '未开始' } as const
const stateTone = { done: 'b-ok', doing: 'b-warn', todo: 'b-idle' } as const

const done = computed(() => quality.value.filter(q => q.state === 'done').length)
const total = computed(() => quality.value.length)
const pct = computed(() => Math.round((done.value / total.value) * 100))
const segments = computed(() => quality.value.map(q => q.state))

const adjust = [
  { level: 'm', text: '对接区域 ICT 岗位需求调研', note: '已完成企业走访 6 家，待成稿', state: '进行中' },
  { level: 'l', text: '课程结构对照《计算机网络技术专业标准》', note: '建议增开 AIDC 运维方向选修', state: '待办' },
  { level: 'l', text: '招生计划与报到率复盘', note: '近三年数据已归档', state: '完成' }
] as const

const recruit = [
  { level: 'h', text: '专业介绍页（含实训室实景）', note: '12-15 前交宣传科', state: '待制作' },
  { level: 'm', text: '短视频脚本 · 学生作品展示', note: '可复用 eNSP 项目素材', state: '待启动' },
  { level: 'l', text: '中职对口校宣讲 PPT', note: '去年版本可用，需更新数据', state: '可复用' }
] as const
</script>

<template>
  <div class="phead">
    <h1>专业建设</h1>
    <p>计算机网络技术专业 · 质量监测 / 动态调整 / 招生宣传 · 演示数据（待接真实台账）</p>
  </div>

  <div class="layout">
    <div class="card">
      <div class="card-h">
        <span class="t">专业质量监测</span><span class="h-sub">11-30 截止</span>
        <div class="rt"><span class="badge b-warn">自查 {{ pct }}%</span></div>
      </div>
      <div class="card-b">
        <div class="progressline">
          <span>已完成 {{ done }} / {{ total }} 项</span><span>距截止 3 天</span>
        </div>
        <div class="seg">
          <i v-for="(s, i) in segments" :key="i" :class="s === 'done' ? 'f' : s === 'doing' ? 'p' : ''"></i>
        </div>
        <table class="tb" style="margin-top: 12px">
          <thead>
            <tr><th style="width: 50%">指标项</th><th style="width: 64px">分值</th><th style="width: 92px">状态</th><th>缺项</th></tr>
          </thead>
          <tbody>
            <tr v-for="q in quality" :key="q.item">
              <td style="color: var(--ink)">{{ q.item }}</td>
              <td class="num">{{ q.value }}</td>
              <td><span class="badge" :class="stateTone[q.state]">{{ stateLabel[q.state] }}</span></td>
              <td :style="{ color: q.gap === '—' ? 'var(--ink3)' : 'var(--bad)' }">{{ q.gap }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="side">
      <div class="card" style="margin-bottom: 14px">
        <div class="card-h"><span class="t">专业动态调整</span><span class="h-sub">2026 秋</span></div>
        <div class="card-b" style="padding-top: 6px">
          <div v-for="a in adjust" :key="a.text" class="todo">
            <span class="pri" :class="a.level"></span>
            <div class="txt">{{ a.text }}<em>{{ a.note }}</em></div>
            <span class="badge" :class="a.state === '完成' ? 'b-ok' : a.state === '进行中' ? 'b-warn' : 'b-idle'">{{ a.state }}</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-h"><span class="t">招生宣传</span><span class="h-sub">物料与节点</span></div>
        <div class="card-b" style="padding-top: 6px">
          <div v-for="r in recruit" :key="r.text" class="todo">
            <span class="pri" :class="r.level"></span>
            <div class="txt">{{ r.text }}<em>{{ r.note }}</em></div>
            <span class="badge" :class="r.state === '可复用' ? 'b-ok' : r.state === '待制作' ? 'b-warn' : 'b-idle'">{{ r.state }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.phead { margin-bottom: 18px; }
.phead h1 { margin: 0; font-size: 22px; letter-spacing: 0.3px; }
.phead p { margin: 4px 0 0; font-size: 12px; color: var(--ink3); }

.layout { display: grid; grid-template-columns: 1.5fr 1fr; gap: 14px; align-items: start; }
.side { min-width: 0; }

.progressline { display: flex; justify-content: space-between; font-size: 11.5px; color: var(--ink3); }
.seg { display: flex; gap: 3px; height: 6px; margin-top: 10px; }
.seg i { flex: 1; border-radius: 3px; background: #e9eef4; }
.seg i.f { background: linear-gradient(90deg, #3fa76f, #1e9e6a); }
.seg i.p { background: #f2c879; }

@media (max-width: 1000px) {
  .layout { grid-template-columns: 1fr; }
}
</style>

