<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '@/adapters/api'
import { useWorkbench } from '@/stores/workbench'
const store = useWorkbench()

interface HourRow {
  className: string
  course: string
  students: number
  band: { label: string; coef: number }
  weeklyBig: number
  weeklyHours: number
  termSessions: number
  termHours: number
  theoryHours: number
  months: Record<string, { sessions: number; hours: number }>
  firstDate: string
  lastDate: string
}
interface MonthTotal { k: string; label: string; sessions: number; hours: number }
interface HoursPayload {
  ok: boolean
  source: string
  updatedAt: string
  termStart: string
  months: MonthTotal[]
  rows: HourRow[]
  totals: { classes: number; sessions: number; hours: number; theory: number; students: number }
}

const data = ref<HoursPayload | null>(null)
const err = ref('')
const busy = ref(false)
/** 'term' 或 'YYYY-MM' */
const range = ref('term')

async function load() {
  busy.value = true
  err.value = ''
  try {
    const r = await api.hours()
    if (!r.ok) err.value = '课时数据读取失败'
    else data.value = r
  } catch (e) {
    err.value = `接口不可用：${(e as Error).message}`
  } finally {
    busy.value = false
  }
}
onMounted(load)
watch(() => store.courseVersion, () => void load())

const monthList = computed(() => (data.value?.months ?? []).slice().reverse())
const monthKey = computed(() => (range.value === 'term' ? '' : range.value))
/** 自定义年月（原生 month 选择器，跨年也能选） */
const pickMonth = ref(`${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, '0')}`)
function usePick() {
  if (pickMonth.value) range.value = pickMonth.value
}
function useMonth(k: string) {
  range.value = k
  pickMonth.value = k
}
const monthLabel = computed(() => {
  if (monthKey.value) {
    const m = monthList.value.find(x => x.k === monthKey.value)
    if (m) return m.label
    const y = monthKey.value.slice(0, 4)
    const mm = Number(monthKey.value.slice(5))
    return `${y} 年 ${mm} 月`
  }
  return '本学期'
})
/** 选了一个还没有采集记录的月份 */
const noData = computed(() => !!monthKey.value && !monthList.value.some(x => x.k === monthKey.value))
const rangeHours = computed(() => {
  if (range.value === 'term') return data.value?.totals.hours ?? 0
  const m = monthList.value.find(x => x.k === monthKey.value)
  return m ? m.hours : 0
})
const rangeSessions = computed(() => {
  if (range.value === 'term') return data.value?.totals.sessions ?? 0
  const m = monthList.value.find(x => x.k === monthKey.value)
  return m ? m.sessions : 0
})
const maxHours = computed(() => Math.max(1, ...(data.value?.rows ?? []).map(r => r.termHours)))

function cellHours(h: HourRow) {
  return range.value === 'term' ? h.termHours : (h.months[monthKey.value]?.hours ?? 0)
}
function cellSessions(h: HourRow) {
  return range.value === 'term' ? h.termSessions : (h.months[monthKey.value]?.sessions ?? 0)
}
function pct(h: HourRow) {
  return data.value?.totals.hours ? Math.round(cellHours(h) / data.value.totals.hours * 1000) / 10 : 0
}
const fmt = (v: number) => v.toFixed(1)
const monthShort = (k: string) => {
  const m = Number(k.slice(5))
  const y = k.slice(0, 4)
  return y === String(new Date().getFullYear()) ? `${m} 月` : `${y.slice(2)}年${m}月`
}
</script>

<template>
  <div class="phead">
    <h1>课时核算</h1>
    <p>按班级人数分档折算 · 1 个签到大节 = 2 课时 · 数据取本地库全量场次（已去重）</p>
  </div>

  <div class="filters">
    <span class="chip" :class="{ on: range === 'term' }" @click="range = 'term'">本学期</span>
    <span v-for="m in monthList" :key="m.k" class="chip" :class="{ on: range === m.k }"
          :title="`${m.sessions} 个大节 · ${m.hours} 课时`" @click="useMonth(m.k)">
      {{ monthShort(m.k) }}
    </span>
    <span class="pick">
      <input type="month" v-model="pickMonth" @change="usePick" aria-label="选择年月" />
      <em>任选年月</em>
    </span>
    <span class="rt">
      <span v-if="data" class="src">更新 {{ data.updatedAt }} · 学期起点 {{ data.termStart }}</span>
      <button class="btn sm" :disabled="busy" @click="load">{{ busy ? '读取中…' : '刷新' }}</button>
    </span>
  </div>

  <div class="kstrip">
    <div class="kc"><b>{{ data?.totals.classes ?? '—' }}</b><span>授课班级</span></div>
    <div class="kc"><b>{{ fmt(rangeHours) }}</b><span>{{ monthLabel }}折算课时</span></div>
    <div class="kc"><b>{{ rangeSessions }}</b><span>{{ monthLabel }}已采大节</span></div>
    <div class="kc"><b>{{ fmt(data?.totals.theory ?? 0) }}</b><span>学期理论课时（周课时 × 13 周）</span></div>
  </div>

  <p v-if="noData" class="hint">「{{ monthLabel }}」本地库里还没有签到场次，下表按 0 显示；可切回有数据的月份，或先去考勤页补采集。</p>

  <div class="card">
    <div class="card-h">
      <span class="t">折算明细</span>
      <span class="h-sub">{{ monthLabel }} · {{ data?.rows.length ?? 0 }} 个班级 · 1 大节 = 2 课时</span>
    </div>
    <p v-if="err" class="empty">{{ err }}</p>
    <div v-else class="tscroll">
      <table class="tb">
        <thead>
          <tr>
            <th>班级</th>
            <th>课程</th>
            <th class="num">人数</th>
            <th>人数档位</th>
            <th class="num">系数</th>
            <th class="num">周课时</th>
            <th class="num">{{ monthLabel }}大节</th>
            <th class="num">{{ monthLabel }}折算</th>
            <th class="num">学期大节</th>
            <th class="num">学期折算</th>
            <th>占比</th>
            <th class="num">学期理论</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="h in data?.rows ?? []" :key="h.className">
            <td>{{ h.className }}</td>
            <td>{{ h.course }}</td>
            <td class="num">{{ h.students }}</td>
            <td>{{ h.band.label }}</td>
            <td class="num">{{ h.band.coef.toFixed(2) }}</td>
            <td class="num">{{ h.weeklyHours }}</td>
            <td class="num">{{ cellSessions(h) }}</td>
            <td class="num strong">{{ fmt(cellHours(h)) }}</td>
            <td class="num">{{ h.termSessions }}</td>
            <td class="num strong">{{ fmt(h.termHours) }}</td>
            <td>
              <div class="hcell">
                <div class="hbar"><i :style="{ width: Math.max(2, cellHours(h) / maxHours * 100) + '%' }"></i></div>
                <span class="hpct num">{{ pct(h) }}%</span>
              </div>
            </td>
            <td class="num">{{ fmt(h.theoryHours) }}</td>
          </tr>
          <tr v-if="!(data?.rows ?? []).length">
            <td colspan="12" class="empty-cell">还没有场次数据，先跑一次考勤采集或点「刷新」。</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="footnote">
      口径：折算课时 = 大节数 × 2 × 系数；系数按学生表在册人数分档（30–39 人 0.90 ｜ 40–49 人 0.95 ｜ 50–59 人 1.00，其余兜底 0.90 / 1.00）。
      周课时 = 本学期单周最多大节数 × 2；学期理论 = 周课时 × 13 周 × 系数。
      「已采大节」是本地库里按「班级 × 日期 × 节次」去重后的真实签到场次，重复采集不会重复计数。
    </p>
  </div>
</template>

<style scoped>
.phead { margin-bottom: 18px; }
.phead h1 { margin: 0; font-size: 22px; letter-spacing: 0.3px; }
.phead p { margin: 4px 0 0; font-size: 12px; color: var(--ink3); }
.filters { display: flex; align-items: center; gap: 8px; padding: 2px 0 14px; flex-wrap: wrap; }
.filters .rt { margin-left: auto; display: flex; align-items: center; gap: 10px; }
.src { font-size: 11px; color: var(--ink3); }
.pick { display: inline-flex; align-items: center; gap: 6px; margin-left: 4px; }
.pick input[type='month'] {
  height: 28px; padding: 0 8px; border-radius: 7px; border: 1px solid var(--line);
  background: #fff; color: var(--ink); font: inherit; font-size: 11px; cursor: pointer;
}
.pick input[type='month']:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px rgba(31, 111, 235, 0.1); }
.pick em { font-style: normal; font-size: 10.5px; color: var(--ink3); }
.hint { margin: -4px 0 12px; padding: 8px 12px; border-radius: 8px; background: #fff7e8; border: 1px solid #f3e0bd; font-size: 11.5px; color: #8a5a00; }
.kstrip { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }
.kc { background: #fff; border: 1px solid var(--line2); border-radius: 10px; padding: 10px 14px; }
.kc b { display: block; font-size: 20px; font-variant-numeric: tabular-nums; }
.kc span { font-size: 10.5px; color: var(--ink3); }
.hcell { display: grid; grid-template-columns: 1fr 44px; gap: 10px; align-items: center; }
.hpct { font-size: 11px; color: var(--ink2); text-align: right; white-space: nowrap; }
.hbar { height: 7px; background: #eef1f5; border-radius: 4px; overflow: hidden; }
.hbar i { display: block; height: 100%; background: #2f855a; border-radius: 4px; }
.tscroll { padding: 2px 6px 6px; overflow-x: auto; }
.tb { min-width: 1080px; }
.tb .strong { font-weight: 700; color: #16202c; }
.empty-cell { text-align: center; color: var(--ink3); padding: 24px; }
.empty { font-size: 12px; color: #b42318; padding: 10px 4px; }

@media (max-width: 760px) {
  .phead { margin-bottom: 12px; }
  .phead h1 { font-size: 20px; }
  .phead p { font-size: 11.5px; }
  .filters { gap: 6px; padding-bottom: 10px; }
  .filters .rt { margin-left: 0; width: 100%; }
  .kstrip { grid-template-columns: repeat(2, 1fr); gap: 8px; margin-bottom: 12px; }
  .kc { padding: 9px 11px; }
  .kc b { font-size: 17px; }
  .tscroll { padding: 2px 4px 6px; }
}
</style>
