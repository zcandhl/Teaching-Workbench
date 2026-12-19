<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { api, type AttendAnalysis } from '@/adapters/api'
import { useWorkbench } from '@/stores/workbench'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import { LEAVE_LABEL, STATUS_LABEL, type AttendStatus } from '@/domain/attendance'
import { downloadCsv, stamp } from '@/utils/download'

const store = useWorkbench()
const { sessions, currentSessionId, currentSession, currentDetail, summary, reportCounts, reportPhrase, detailError, detailBusy, refreshing, detailAt } = storeToRefs(store)
// storeToRefs 只收 ref/computed，方法要直接从 store 拿，否则按钮点了会 undefined
const { refreshSessions, refreshDetail } = store

/** 班级从真实场次里取；只有后端没数据时才用占位名 */
const classes = computed(() => {
  const set = new Set(sessions.value.map(s => s.className).filter(Boolean) as string[])
  return [...set]
})
const activeClass = ref('')
watch(classes, list => {
  if (!list.includes(activeClass.value)) activeClass.value = list[0] ?? ''
}, { immediate: true })

/** 名单是否已到手：用来区分「还没读完」和「真的 0 人」，避免把空态当数据显示 */
const hasDetail = computed(() => currentDetail.value.length > 0)

const RANGE_FILTERS = [
  { k: 'recent' as const, label: '近 10 天' },
  { k: 'month' as const, label: '本月' },
  { k: 'all' as const, label: '全部' }
]
const STATE_FILTERS = [
  { k: 'all' as const, label: '全部状态' },
  { k: 'done' as const, label: '已完成' },
  { k: 'running' as const, label: '进行中' },
  { k: 'failed' as const, label: '异常' }
]

function openSession(id: string) {
  void store.selectSession(id)
}

/** 进页面/换班后若还没选场次，自动落到本班最近一场，避免明细空着 */
watch([sessions, activeClass], () => {
  if (!activeClass.value) return
  // 只有「已选中且已带明细」才跳过；选中了但明细没加载的要补拉
  if (sessions.value.some(s => s.id === currentSessionId.value && s.detail)) return
  const pick = sessions.value.find(s => s.id === currentSessionId.value)
    ?? sessions.value.find(s => s.className === activeClass.value)
  if (pick) void store.selectSession(pick.id)
}, { immediate: true })

/** 切班级时自动跳到该班最近一场，避免"标题是 A 班、明细是 B 班" */
function pickClass(name: string) {
  activeClass.value = name
  const first = sessions.value.find(s => s.className === name)
  if (first) openSession(first.id)
}
/** 当前场次变化时把班级跟着对齐（首屏 store 默认场次是最近一场） */
watch(currentSession, s => {
  if (s?.className && s.className !== activeClass.value) activeClass.value = s.className
})

/** 场次过滤：时间范围 + 状态 */
const rangeFilter = ref<'recent' | 'month' | 'all'>('all')
const stateFilter = ref<'all' | 'done' | 'running' | 'failed'>('all')

function monthOf(dateFull?: string) {
  return (dateFull ?? '').slice(0, 7)
}

/** 场次日期补全年份：优先 dateFull，其次用 MM-DD 按学期推年份（9-12 月属当年，1 月属次年） */
function fullOf(s: { dateFull?: string; date?: string }) {
  if (s.dateFull) return s.dateFull
  if (!s.date) return ''
  const now = new Date()
  const m = Number(s.date.slice(0, 2))
  const cur = now.getMonth() + 1
  const y = m >= 8
    ? (cur >= 8 ? now.getFullYear() : now.getFullYear() - 1)
    : (cur >= 8 ? now.getFullYear() + 1 : now.getFullYear())
  return `${y}-${s.date}`
}

const filteredSessions = computed(() => {
  const now = new Date()
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
  const cutoff = new Date(now.getTime() - 10 * 86400000)
  return sessions.value.filter(s => {
    if (activeClass.value && s.className !== activeClass.value) return false
    if (stateFilter.value !== 'all' && s.state !== stateFilter.value) return false
    if (rangeFilter.value === 'month') return monthOf(fullOf(s)) === thisMonth
    if (rangeFilter.value === 'recent') {
      const d = new Date((fullOf(s) || '1970-01-01') + 'T00:00:00')
      return d >= cutoff
    }
    return true
  })
})

/** 导出当前班明细名单（前端本地生成 CSV，不写任何平台） */
function exportRoster() {
  if (!currentDetail.value.length) return
  downloadCsv(
    `考勤名单_${currentSession.value?.className ?? activeClass.value}_${stamp()}.csv`,
    ['学号', '姓名', '状态', '来源', '签到时间', '备注'],
    currentDetail.value.map(r => [
      r.id,
      r.name,
      STATUS_LABEL[r.status],
      r.source === 'chaoxing' ? '学习通' : r.source === 'lark' ? '飞书' : r.source === 'manual' ? '手工录入' : '—',
      r.signedAt ?? '',
      r.status === 'leave' ? leaveText(r.leaveCode) : (r.note ?? '')
    ])
  )
}

/** 模板设置：只读展示口径，避免点了没反应 */
const tplOpen = ref(false)
const tplRows = computed(() => [
  { k: '模板', v: '{班级}，{节次}，《{课程}》，应到{N}人，实到{M}人，{请假类型}{K}人（{姓名}）。' },
  { k: '示例', v: reportPhrase.value || '计网25级60班，3-4节，《路由交换技术》，应到38人，实到37人，事假1人（韩军）。' },
  { k: '节次口径', v: '每个大节只在第 1 小节建 1 次签到，下课时统计' },
  { k: '异常口径', v: '未签到 / 缺勤 / 病假 / 事假 计入异常，代签与公签视为到课' }
])


/** 复制当堂汇报文本 */
const copied = ref(false)
async function copyPhrase() {
  const text = reportPhrase.value
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    /* 剪贴板不可用时忽略，浏览器会给出降级提示 */
  }
  copied.value = true
  setTimeout(() => (copied.value = false), 1600)
}

function tone(status: AttendStatus) {
  if (status === 'signed') return 'var(--ok)'
  if (status === 'late' || status === 'leave') return 'var(--warn)'
  if (status === 'absent') return 'var(--bad)'
  return 'var(--ink3)'
}

function leaveText(code?: 7 | 8 | 12) {
  return code ? `${LEAVE_LABEL[code]} · 状态码 ${code}` : ''
}

/* ---------------- 手工改判（备份手段，写回飞书异常表） ---------------- */
const STATUS_CHOICES = ['已到课', '缺勤', '病假', '事假', '公假', '迟到', '早退'] as const
const pending = ref<{ id: string; name: string } | null>(null)
const pendingStatus = ref<string>('缺勤')
const markBusy = ref(false)
const markErr = ref('')
const markMsg = ref('')

function askMark(row: { id: string; name: string; status?: string }) {
  markErr.value = ''
  markMsg.value = ''
  pending.value = { id: row.id, name: row.name }
  pendingStatus.value = row.status === 'leave' ? '已到课' : '缺勤'
}

async function doMark() {
  if (!pending.value || !currentSessionId.value) return
  markBusy.value = true
  markErr.value = ''
  try {
    const r = await api.attendanceMark(currentSessionId.value, {
      id: pending.value.id, name: pending.value.name, status: pendingStatus.value
    })
    if (!r.ok) { markErr.value = r.error || '写入失败'; return }
    markMsg.value = `${pending.value.name} → ${pendingStatus.value}：${r.markNote || '已写入'}`
    pending.value = null
    await store.refreshDetail()
    void loadAnalysis()
  } catch (e) {
    markErr.value = `接口不可用：${(e as Error).message}`
  } finally {
    markBusy.value = false
  }
}
const ANA_RANGES = [14, 30, 60]
const anaDays = ref(30)
const ana = ref<AttendAnalysis | null>(null)
const anaBusy = ref(false)
const anaErr = ref('')
const anaMsg = ref('')

async function loadAnalysis(retried = false) {
  anaBusy.value = true
  anaErr.value = ''
  try {
    const r = await api.attendanceAnalysis(activeClass.value, anaDays.value)
    if (!r.ok) {
      anaErr.value = r.error || '分析失败'
      ana.value = null
    } else {
      ana.value = r
      // 飞书异常表偶发瞬时读取失败：场次有异常但明细全 0，隔 1.2s 重读一次
      const allZero = (r.types ?? []).every(t => !t.v)
      if (!retried && r.kpi.abnormal > 0 && allZero) {
        setTimeout(() => { void loadAnalysis(true) }, 1200)
      }
    }
  } catch (e) {
    anaErr.value = `接口不可用：${(e as Error).message}`
  } finally {
    if (!retried) anaBusy.value = false
  }
}
watch([activeClass, anaDays], () => { if (activeClass.value) void loadAnalysis() }, { immediate: true })

const trendRows = computed(() => (ana.value?.trend ?? []).slice(-14))
const trendMax = computed(() => Math.max(100, ...trendRows.value.map(t => t.rate)))
const typeMax = computed(() => Math.max(1, ...(ana.value?.types ?? []).map(t => t.v)))

function typeTone(k: string) {
  return k === 'absent' ? '#c0392b' : k === 'leave' ? '#d68910' : '#7f8c8d'
}

/** 右侧简析：近 8 场趋势（横向条，标签只留月-日 + 节次） */
const sideTrend = computed(() =>
  trendRows.value.slice(-8).map(t => ({
    key: t.label + t.date,
    date: (t.date || '').slice(5),
    session: t.session || '',
    rate: t.rate,
    expected: t.expected,
    present: t.present,
    width: Math.max(2, Math.min(100, t.rate))
  }))
)

const sideTypes = computed(() => {
  const list = (ana.value?.types ?? []).filter(t => t.v > 0)
  const max = Math.max(1, ...list.map(t => t.v))
  return list.map(t => ({ ...t, width: Math.max(3, t.v / max * 100) }))
})

const sideWatch = computed(() => (ana.value?.students ?? []).slice(0, 5))

/** 生成可复制的文字摘要：班级、区间、场次、出勤率、异常构成、重点学生 */
function anaText() {
  const a = ana.value
  if (!a) return ''
  const top = (a.students ?? []).slice(0, 5)
    .map(s => `${s.name}(${s.className} ${s.count}次)`)
    .join('、')
  return [
    `考勤分析 · ${a.range?.cls ?? ''} · ${a.range?.from} 至 ${a.range?.to}`,
    `场次 ${a.kpi.sessions}，应到 ${a.kpi.expected} 人次，实到 ${a.kpi.present} 人次，出勤率 ${a.kpi.rate}%`,
    `异常 ${a.kpi.abnormal} 人次：旷课/未签到 ${a.kpi.absent}，请假 ${a.kpi.leave}，迟到/早退 ${a.kpi.late}`,
    top ? `需关注：${top}` : '需关注：无'
  ].join('\n')
}

async function copyAna() {
  anaMsg.value = ''
  try {
    await navigator.clipboard.writeText(anaText())
    anaMsg.value = '已复制分析摘要'
  } catch {
    anaMsg.value = '浏览器未授权剪贴板，可手动框选复制'
  }
}

/** 导出需关注学生清单（本地 CSV） */
function exportAna() {
  const rows = ana.value?.students ?? []
  if (!rows.length) return
  downloadCsv(
    `考勤重点学生_${activeClass.value || '全部'}_${stamp()}.csv`,
    ['班级', '学号', '姓名', '异常次数', '构成', '最近一次'],
    rows.map(s => [s.className, s.id, s.name, s.count,
      Object.entries(s.types).map(([k, v]) => `${k}×${v}`).join(' / '), s.last])
  )
}
</script>

<template>
  <div class="phead">
    <h1>课堂考勤</h1>
    <p>签到任务 · 点名明细 · 出勤汇报 · 课时核算</p>
  </div>

  <div class="filters">
    <span
      v-for="c in classes"
      :key="c"
      class="chip"
      :class="{ on: activeClass === c }"
      @click="pickClass(c)"
    >{{ c }}</span>
    <span
      v-for="f in RANGE_FILTERS" :key="f.k"
      class="chip" :class="{ on: rangeFilter === f.k }" @click="rangeFilter = f.k"
    >{{ f.label }}</span>
    <span
      v-for="f in STATE_FILTERS" :key="f.k"
      class="chip" :class="{ on: stateFilter === f.k }" @click="stateFilter = f.k"
    >{{ f.label }}</span>
    <span class="rt">
      <button class="btn sm" :disabled="refreshing === 'sessions'" @click="store.refreshSessions">
        {{ refreshing === 'sessions' ? '同步中…' : '同步飞书' }}
      </button>
      <button class="btn sm" :disabled="!currentDetail.length" @click="exportRoster">导出名单</button>
    </span>
  </div>

  <div class="layout">
    <div class="card">
      <div class="card-h">
        <span class="t">签到任务</span>
        <span class="h-sub">镜像飞书考勤表 · {{ rangeFilter === 'all' ? '全学期' : rangeFilter === 'month' ? '本月' : '近 10 天' }} {{ filteredSessions.length }} 场</span>
      </div>
      <div class="card-b" style="padding: 8px 6px 10px">
        <div
          v-for="s in filteredSessions"
          :key="s.id"
          class="item"
          :class="{ on: currentSessionId === s.id }"
          @click="openSession(s.id)"
        >
          <span class="badge" :class="s.state === 'running' ? 'b-warn' : s.state === 'done' ? 'b-ok' : s.state === 'pending' ? 'b-info' : 'b-bad'">
            {{ s.state === 'running' ? '进行' : s.state === 'done' ? '完成' : s.state === 'pending' ? '待开始' : '失败' }}
          </span>
          <div class="grow">
            <div class="nm">{{ s.label }}</div>
            <div class="sm">{{ s.sub }}</div>
          </div>
          <span v-if="s.session" class="badge b-info">{{ s.session }}</span>
          <button
            v-if="s.state === 'failed'" class="btn sm" title="需回学习通重拉签到，工作台暂不代建"
            @click.stop="store.refreshDetail"
          >重读明细</button>
        </div>
        <div v-if="!filteredSessions.length" class="empty">当前筛选下没有场次，换个班级或放宽时间范围。</div>
      </div>
      <p class="footnote" style="padding: 0 14px 12px; margin: 0">
        列表读本地库的全学期场次（与飞书考勤场次表同步，重复采集已去重）；明细优先走本地库与 5 分钟缓存，点「回源飞书」才实时拼三表。
      </p>
    </div>

    <div class="card detailcard">
        <div class="card-h">
          <span class="t">点名明细</span>
          <span class="h-sub">{{ currentSession.className ?? activeClass }} · {{ currentSession.session || '本节课' }}</span>
          <div class="rt">
            <span v-if="detailError" class="badge b-bad">{{ detailError }}</span>
            <span v-else-if="!hasDetail && (detailBusy || refreshing === 'detail')" class="badge b-info">读取中…</span>
            <span v-else-if="hasDetail" class="badge b-info">应到 {{ summary.expected }} · 实到 {{ summary.present }}</span>
            <span v-else class="badge b-idle">暂无名单</span>
            <button class="btn sm" :disabled="refreshing === 'detail'" @click="store.refreshDetail"
                    title="本地明细滞后时才需要点：先同步飞书到本地库，再只读本地渲染">
              {{ refreshing === 'detail' ? '同步中…' : '同步飞书' }}
            </button>
            <span v-if="detailAt" class="footnote" :title="`名单取自 ${detailAt}`" style="font-size: 11px; color: #8890a0">{{ detailAt }}</span>
          </div>
        </div>

        <div v-if="currentDetail.length" class="tbwrap">
          <table class="tb">
            <thead>
              <tr>
                <th style="width: 96px">学号</th>
                <th style="width: 84px">姓名</th>
                <th style="width: 92px">状态</th>
                <th style="width: 86px">来源</th>
                <th style="width: 86px">签到时间</th>
                <th>备注</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in currentDetail" :key="r.id">
                <td class="num">{{ r.id }}</td>
                <td>{{ r.name }}</td>
                <td><span :style="{ color: tone(r.status), fontWeight: 500 }">{{ STATUS_LABEL[r.status] }}</span></td>
                <td>{{ r.source === 'chaoxing' ? '学习通' : r.source === 'lark' ? '飞书' : r.source === 'manual' ? '手工录入' : '—' }}</td>
                <td class="num">{{ r.signedAt ?? '—' }}</td>
                <td>
                  <span v-if="r.status === 'leave'">{{ leaveText(r.leaveCode) }}</span>
                  <span v-else-if="r.note">{{ r.note.replace(/^飞书[:：]\s*/, '') }}</span>
                  <span v-else>—</span>
                  <button class="btn sm" style="margin-left: 6px" @click="askMark(r)">改判</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else-if="!detailError" class="empty">
          <span v-if="refreshing === 'detail' || detailBusy">正在从飞书读取名单…首次打开约需 10–15 秒，读到后自动填充</span>
          <span v-else>该堂课暂无明细，可点「重读名单」从飞书重新拉取。</span>
        </div>
        <div v-else class="empty">明细读取失败，请点「重读名单」重试。</div>

        <div class="kbar" style="padding: 11px 16px; border-top: 1px solid var(--line2)">
          <span>应到 <b>{{ hasDetail ? summary.expected : '—' }}</b></span>
          <span>实到 <b>{{ hasDetail ? summary.present : '—' }}</b></span>
          <span>迟到 <b>{{ hasDetail ? summary.late : '—' }}</b></span>
          <span>请假 <b>{{ hasDetail ? reportCounts.leave : '—' }}</b></span>
          <span>旷课 <b>{{ hasDetail ? summary.absent : '—' }}</b></span>
          <span style="margin-left: auto; color: var(--ink3)">出勤率
            <b v-if="hasDetail" style="color: var(--ok)">{{ summary.rate }}%</b>
            <b v-else style="color: var(--ink3)">—</b>
          </span>
        </div>

        <div v-if="pending" class="markbar">
          <span class="mb-l">改判：<b>{{ pending.name }}</b>（{{ pending.id }}）</span>
          <select v-model="pendingStatus" class="mb-sel" :disabled="markBusy">
            <option v-for="s in STATUS_CHOICES" :key="s" :value="s">{{ s }}</option>
          </select>
          <span class="mb-tip">写回飞书「考勤异常表」，仅作备份修正</span>
          <button class="btn sm primary" :disabled="markBusy" @click="doMark">
            {{ markBusy ? '写入中…' : '确认写入' }}
          </button>
          <button class="btn sm" :disabled="markBusy" @click="pending = null">取消</button>
        </div>
        <p v-if="markErr" class="markerr">{{ markErr }}</p>
        <p v-else-if="markMsg" class="markok">{{ markMsg }}</p>
      </div>

    <div class="card side">
      <div class="card-h">
        <span class="t">出勤分析</span>
        <span class="h-sub">{{ ana?.range ? `${ana.range.cls || '全部班级'} · ${ana.range.sessions} 场` : '读飞书' }}</span>
        <div class="rt"><router-link class="link" to="/analysis">完整 →</router-link></div>
      </div>
      <div class="card-b">
        <div class="toprow">
          <span v-for="d in ANA_RANGES" :key="d" class="chip sm" :class="{ on: anaDays === d }"
                @click="anaDays = d">{{ d }}天</span>
          <span v-if="anaBusy" class="busy">读取中…</span>
        </div>

        <p v-if="anaErr" class="anaerr">{{ anaErr }}</p>

        <template v-if="ana">
          <div class="kpis">
            <div class="kc"><b :class="{ ok: ana.kpi.rate >= 90 }">{{ ana.kpi.rate }}%</b><span>出勤率</span></div>
            <div class="kc"><b>{{ ana.kpi.abnormal }}</b><span>异常人次</span></div>
            <div class="kc"><b class="warn">{{ ana.kpi.leave }}</b><span>请假</span></div>
            <div class="kc"><b class="bad">{{ ana.kpi.absent }}</b><span>旷课</span></div>
          </div>

          <div class="sec">
            <div class="sh"><span>近 8 场出勤率</span><em>红＝低于 90%</em></div>
            <div class="cols">
              <div v-for="t in sideTrend" :key="t.key" class="col"
                   :title="`${t.date} ${t.session} · 应到 ${t.expected} 实到 ${t.present}`">
                <em :class="{ low: t.rate < 90 }">{{ t.rate }}%</em>
                <div class="colbar">
                  <i :class="{ low: t.rate < 90 }"
                     :style="{ height: Math.max(6, Math.min(100, t.rate)) + '%' }"></i>
                </div>
                <span>{{ t.date }}</span>
              </div>
            </div>
          </div>

          <div class="sec">
            <div class="sh"><span>异常构成</span><em>{{ ana.kpi.abnormal }} 人次 · 占比 {{ ana.kpi.expected ? (ana.kpi.abnormal / ana.kpi.expected * 100).toFixed(1) : '0.0' }}%</em></div>
            <div v-for="t in sideTypes" :key="t.k" class="bline">
              <span class="k">{{ t.label }}</span>
              <div class="bar"><i :class="'tone-' + t.k" :style="{ width: t.width + '%' }"></i></div>
              <span class="v num">{{ t.v }}</span>
            </div>
            <p v-if="!sideTypes.length && (ana.kpi.abnormal ?? 0) > 0" class="anaempty">
              异常明细暂未读到，点一下区间重载
            </p>
          </div>

          <div class="sec">
            <div class="sh"><span>需关注</span><em>按异常次数</em></div>
            <div v-if="sideWatch.length" class="wlist">
              <div v-for="s in sideWatch" :key="s.id + s.className" class="wrow">
                <span class="wn">{{ s.name }}</span>
                <em>{{ s.last }}</em>
                <span class="wc">{{ s.count }} 次</span>
              </div>
            </div>
            <p v-else class="anaempty">区间内没有异常学生，出勤良好。</p>
          </div>

          <div class="sidefoot">
            <button class="btn sm" @click="copyAna">复制摘要</button>
            <button class="btn sm" :disabled="!ana.students?.length" @click="exportAna">导出清单</button>
            <span v-if="anaMsg" class="busy">{{ anaMsg }}</span>
          </div>
        </template>
      </div>
    </div>
  </div>

  <div class="card repbar">
    <div class="rep-h">
      <span class="t">出勤汇报</span>
      <span class="h-sub">固定模板 · 自动填充 · 出勤率 {{ hasDetail ? summary.rate + '%' : '—' }}</span>
      <div class="rt">
        <span class="link" @click="tplOpen = true">模板设置</span>
        <button class="btn sm primary" @click="copyPhrase">{{ copied ? '已复制' : '复制文本' }}</button>
      </div>
    </div>
    <p class="rphrase">{{ reportPhrase || (detailBusy || refreshing === 'detail' ? '正在读取名单，读完自动填充…' : '选一场点名后自动生成汇报文本。') }}</p>
  </div>

  <ConfirmDialog
    v-model:open="tplOpen"
    title="出勤汇报模板"
    subtitle="只读展示，模板与口径固定，改动需在规则里统一调整。"
    :rows="tplRows"
    confirm-text="知道了"
  />
</template>

<style scoped>
.phead { margin-bottom: 18px; }
.phead h1 { margin: 0; font-size: 22px; letter-spacing: 0.3px; }
.phead p { margin: 4px 0 0; font-size: 12px; color: var(--ink3); }

.filters { display: flex; align-items: center; gap: 8px; padding: 2px 0 14px; flex-wrap: wrap; }
.filters .rt { margin-left: auto; display: flex; gap: 6px; }

/* 三列等高：左场次 / 中明细 / 右简析，内部各自滚动 */
.layout {
  display: grid;
  grid-template-columns: 320px minmax(0, 1fr) 340px;
  gap: 14px;
  height: min(680px, calc(100vh - 240px));
  min-height: 520px;
  margin-bottom: 14px;
}
.layout > .card { display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
.layout > .card > .card-b,
.layout > .card > .tbwrap { flex: 1; min-height: 0; overflow: auto; }
.side .card-b { overflow: auto; }

.item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 9px;
  border-bottom: 1px solid var(--line2);
  cursor: pointer;
}
.item:last-child { border-bottom: none; }
.item.on { background: var(--brand-soft); border-bottom-color: transparent; }
.item .grow { flex: 1; min-width: 0; }
.item .nm { font-size: 12.5px; font-weight: 500; color: var(--ink); }
.item .sm { font-size: 10.5px; color: var(--ink3); margin-top: 1px; }

.tbwrap { max-height: none; padding: 2px 6px 0; }
.empty { padding: 40px 16px; text-align: center; font-size: 12px; color: var(--ink3); }

/* 数据分析 */
.anaerr { padding: 10px 0; font-size: 12px; color: var(--bad); }
.kpirow { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; margin-bottom: 14px; }
.kpi { background: var(--bg2, #f7f8fa); border: 1px solid var(--line2); border-radius: 9px; padding: 9px 11px; }
.kpi b { display: block; font-size: 19px; font-weight: 700; line-height: 1.2; }
.kpi b.bad { color: #c0392b; }
.kpi b.warn { color: #b9770e; }
.kpi span { font-size: 10.5px; color: var(--ink3); }
.anagrid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.anabox { min-width: 0; }
.anah { font-size: 11.5px; font-weight: 600; color: var(--ink2, #555); margin-bottom: 7px; }
.tline, .tyline { display: flex; align-items: center; gap: 8px; margin-bottom: 5px; }
.tl { flex: 0 0 106px; font-size: 10.5px; color: var(--ink3); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tbar { flex: 1; height: 8px; background: #eef1f5; border-radius: 5px; overflow: hidden; }
.tbar i { display: block; height: 100%; background: #2f855a; border-radius: 5px; }
.tbar i.blue { background: #2b6cb0; }
.tv { flex: 0 0 46px; text-align: right; font-size: 10.5px; color: var(--ink2, #555); }
.sturow { display: flex; flex-wrap: wrap; gap: 8px; }
.stuchip {
  display: flex; align-items: baseline; gap: 6px;
  border: 1px solid var(--line2); border-radius: 8px; padding: 6px 9px;
  background: #fff; font-size: 11px;
}
.stuchip b { font-size: 12px; }
.stuchip .num { color: #c0392b; font-weight: 600; }
.stuchip em { font-style: normal; color: var(--ink3); font-size: 10px; }
.anaempty { font-size: 11px; color: var(--ink3); padding: 6px 0; }
.anafoot { margin: 12px 0 0; font-size: 10.5px; color: var(--ink3); line-height: 1.6; }

/* 手工改判 */
.markbar {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 9px 16px; border-top: 1px dashed var(--line2); background: #fffbea;
}
.mb-l { font-size: 12px; color: var(--ink); }
.mb-sel {
  height: 28px; padding: 0 8px; border: 1px solid var(--line2); border-radius: 7px;
  background: #fff; font-size: 12px; color: var(--ink);
}
.mb-tip { font-size: 10.5px; color: var(--ink3); margin-left: auto; }
.markerr { margin: 0; padding: 8px 16px; font-size: 11.5px; color: var(--bad); }
.markok { margin: 0; padding: 8px 16px; font-size: 11.5px; color: var(--ok); }

/* 右侧简析（单卡紧凑版） */
.side .card-b { padding-top: 12px; }
.toprow { display: flex; align-items: center; gap: 6px; margin-bottom: 10px; }
.chip.sm { font-size: 10.5px; padding: 2px 8px; }
.busy { font-size: 10px; color: var(--ink3); margin-left: auto; }
.kpis { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.kc { background: #f7f8fa; border: 1px solid var(--line2); border-radius: 8px; padding: 6px 9px; }
.kc b { display: block; font-size: 16px; font-weight: 700; line-height: 1.25; font-variant-numeric: tabular-nums; }
.kc b.ok { color: #2f855a; }
.kc b.warn { color: #b9770e; }
.kc b.bad { color: #c0392b; }
.kc span { font-size: 10px; color: var(--ink3); }

.sec { margin-top: 12px; padding-top: 10px; border-top: 1px dashed var(--line2); }
.sh { display: flex; align-items: baseline; justify-content: space-between; margin-bottom: 7px; }
.sh span { font-size: 11px; font-weight: 600; color: var(--ink); }
.sh em { font-style: normal; font-size: 9.5px; color: var(--ink3); }

/* 柱状图：柱高按出勤率，柱顶标数值、柱底标日期 */
.cols { display: flex; align-items: flex-end; gap: 4px; padding-top: 2px; }
.col { flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: 3px; }
.col em { font-style: normal; font-size: 9.5px; font-variant-numeric: tabular-nums; color: var(--ink2, #555); }
.col em.low { color: #c0392b; font-weight: 600; }
.colbar { width: 100%; max-width: 26px; height: 72px; display: flex; align-items: flex-end; background: #f4f6f8; border-radius: 5px; overflow: hidden; }
.colbar i { display: block; width: 100%; background: linear-gradient(180deg, #4caf83, #2f855a); border-radius: 5px; }
.colbar i.low { background: linear-gradient(180deg, #e06c5b, #c0392b); }
.col span { font-size: 9px; color: var(--ink3); white-space: nowrap; }

/* 出勤汇报（整宽一条） */
.repbar { padding: 12px 16px 14px; }
.rep-h { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.rep-h .t { font-size: 13px; font-weight: 600; }
.rep-h .h-sub { font-size: 10.5px; color: var(--ink3); }
.rep-h .rt { margin-left: auto; display: flex; align-items: center; gap: 10px; }
.rphrase { margin: 0; font-size: 13px; line-height: 1.8; color: var(--ink); background: #f9fbfd; border: 1px dashed #cfdbe8; border-radius: 10px; padding: 10px 14px; }

.bline { display: flex; align-items: center; gap: 8px; margin-bottom: 5px; }
.bline:last-child { margin-bottom: 0; }
.bline .k { flex: 0 0 74px; font-size: 10.5px; color: var(--ink3); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bline .bar { flex: 1; height: 7px; background: #eef1f5; border-radius: 5px; overflow: hidden; }
.bline .bar i { display: block; height: 100%; border-radius: 5px; background: #2f855a; }
.bline .bar i.low { background: #c0392b; }
.bline .bar i.tone-absent { background: #c0392b; }
.bline .bar i.tone-leave { background: #d68910; }
.bline .bar i.tone-late { background: #7f8c8d; }
.bline .v { flex: 0 0 30px; text-align: right; font-size: 10.5px; color: var(--ink2, #555); }

.wlist { display: flex; flex-direction: column; gap: 4px; }
.wrow { display: flex; align-items: baseline; gap: 8px; font-size: 11px; }
.wrow .wn { font-size: 12px; font-weight: 600; }
.wrow em { flex: 1; font-style: normal; font-size: 10px; color: var(--ink3); }
.wrow .wc { font-size: 11px; color: #c0392b; font-weight: 600; }

.sidefoot { display: flex; align-items: center; gap: 8px; margin-top: 12px; padding-top: 10px; border-top: 1px dashed var(--line2); }
.anaempty { font-size: 10.5px; color: var(--ink3); padding: 2px 0; }
.anaerr { margin: 0 0 8px; font-size: 11px; color: var(--bad); line-height: 1.5; }
@media (max-width: 1000px) {
  .layout { grid-template-columns: 1fr; }
}
/* —— 手机 / 窄屏：三列改成上下堆叠，卡片高度随内容，表格横向滑动 —— */
@media (max-width: 900px) {
  .layout {
    height: auto; min-height: 0; gap: 12px; margin-bottom: 12px;
    grid-template-columns: 1fr;
  }
  .layout > .card { overflow: visible; }
  .layout > .card > .card-b { overflow: visible; }
  .layout > .card > .tbwrap { overflow-x: auto; overflow-y: visible; }
  .card-h { flex-wrap: wrap; gap: 6px; }
  .card-h .rt { flex-wrap: wrap; }
  .tbwrap { padding: 0; overflow-x: auto; }
  .tb { min-width: 640px; }
  .tb td, .tb th { white-space: nowrap; }
  .kpirow { grid-template-columns: repeat(2, 1fr); }
  .anagrid { grid-template-columns: 1fr; gap: 12px; }
  .filters .rt { margin-left: 0; width: 100%; }
  .filters .rt .btn { flex: 1; }
  /* 卡片/图表允许收缩，柱图放不下就横向滑动，别把整卡撑宽 */
  .side, .side .card, .detailcard, .anagrid, .anabox { min-width: 0; }
  .cols { overflow-x: auto; }
}
</style>













