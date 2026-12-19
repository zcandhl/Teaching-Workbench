<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkbench } from '@/stores/workbench'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import { TASKS, type ScoreRow } from '@/mocks'
import { levelOf, levelTone } from '@/domain/grade'
import { downloadCsv, stamp } from '@/utils/download'
import { api, type ClassroomReason, type ClassroomRecord, type ClassroomStudent, type SummaryRow } from '@/adapters/api'

const store = useWorkbench()
const { scoreRows, scoreClasses, scoreNote, scoreTasks, refreshing } = storeToRefs(store)
const { refreshScores } = store

/** 班级以飞书表里真实存在的为准，读不到才用固定列表 */
const classes = computed(() =>
  scoreClasses.value.length ? scoreClasses.value : ['计网25级01班', '计网25级60班', '计应25级01班']
)
const activeClass = ref('')
/** 项目筛选：'' 为全部，否则只看这一个项目列 */
const activeTask = ref('')
const confirmOpen = ref(false)

/** 列完全跟随表格字段，不做裁剪 */
const tasks = computed(() =>
  scoreTasks.value.length ? scoreTasks.value : TASKS.map(t => ({ key: t.label, label: t.label }))
)

function pickClass(c: string) {
  activeClass.value = c
  void store.loadScores(c)
  if (mode.value === 'summary') void loadSummary()
  if (mode.value === 'classroom') void loadClassroom()
}

/* ======== 综合成绩 / 课堂表现：同一页面的另外两块构成 ======== */
type Mode = 'skill' | 'summary' | 'classroom'
const mode = ref<Mode>('skill')
const summaryRows = ref<SummaryRow[]>([])
const classroomRecords = ref<ClassroomRecord[]>([])
const classroomStudents = ref<ClassroomStudent[]>([])
const classroomReasons = ref<ClassroomReason[]>([])
const summaryNote = ref('')
const busySummary = ref(false)
const busyClassroom = ref(false)

/* 成绩登记：单条 / 批量共用同一张卡，共用项目与原因 */
const regMode = ref<'single' | 'batch'>('single')
const qWho = ref('')
const qTask = ref('')
const qScore = ref<number | string>('')
const qReason = ref('')
const qBusy = ref(false)
const qMsg = ref('')
const qErr = ref('')
/** 与飞书「课堂表现成绩表 · 加减分原因」选项保持一致 */
const reasons = ['打扫卫生', '上课开小差', '玩手机', '课堂睡觉', '迟到', '早退',
  '影响课堂秩序', '主动帮助同学', '额外完成任务', '竞赛获奖加分']

async function submitQuick() {
  qMsg.value = ''
  qErr.value = ''
  const who = qWho.value.trim()
  if (!who) { qErr.value = '请填写学号或姓名'; return }
  const score = qScore.value === '' ? null : Number(qScore.value)
  if (score === null || Number.isNaN(score)) { qErr.value = '请填写分数或加减分'; return }
  if (!qTask.value && !qReason.value) { qErr.value = '记课堂表现需要选择加减分原因'; return }
  qBusy.value = true
  try {
    const r = await api.quickScore({
      who, task: qTask.value, score, reason: qReason.value,
      cls: activeClass.value
    })
    if (!r.ok) { qErr.value = r.error || '写入失败'; return }
    const d = r.data!
    qMsg.value = d.target === 'practice'
      ? `已写入 ${d.student} · ${d.task} · ${d.score} 分（${d.detail}）`
      : `已写入 ${d.student} · 课堂表现 ${d.delta! > 0 ? '+' : ''}${d.delta}（${d.reason}）`
    qWho.value = ''
    qScore.value = ''
    qReason.value = ''
    if (d.target === 'practice') void refreshScores()
    else void loadClassroom(true)
    if (mode.value === 'summary') void loadSummary(true)
  } catch (e) {
    qErr.value = `接口不可用：${(e as Error).message}`
  } finally {
    qBusy.value = false
  }
}

/* 批量登记：一行一条「学号 [姓名] 分数」，统一套用上面的项目/原因 */
const bText = ref('')
const bBusy = ref(false)
const regBusy = computed(() => qBusy.value || bBusy.value)
const bMsg = ref('')
const bErr = ref('')
const bRows = ref<{ who: string; ok: boolean; text: string }[]>([])

function parseBatch(text: string) {
  const out: { who: string; score: number | null }[] = []
  for (const line of text.split(/\r?\n/)) {
    const s = line.trim()
    if (!s) continue
    const parts = s.split(/[,，、\t ]+/).filter(Boolean)
    if (!parts.length) continue
    const who = parts[0]
    let score: number | null = null
    for (let i = parts.length - 1; i >= 1; i--) {
      const n = Number(parts[i])
      if (!Number.isNaN(n)) { score = n; break }
    }
    out.push({ who, score })
  }
  return out
}

const batchCount = computed(() => parseBatch(bText.value).length)

async function submitBatch() {
  bMsg.value = ''
  bErr.value = ''
  bRows.value = []
  const items = parseBatch(bText.value)
  if (!items.length) { bErr.value = '至少填一行「学号 分数」'; return }
  if (items.some(i => i.score === null)) { bErr.value = '有行缺分数：格式应为「学号 [姓名] 分数」'; return }
  if (!qTask.value && !qReason.value) { bErr.value = '记课堂表现需要先选加减分原因'; return }
  bBusy.value = true
  try {
    const r = await api.quickScoreBatch({
      items, task: qTask.value, reason: qReason.value, cls: activeClass.value
    })
    if (!r.ok && !r.results?.length) { bErr.value = r.error || '批量写入失败'; return }
    bRows.value = (r.results || []).map(x => ({
      who: x.who,
      ok: x.ok,
      text: x.ok
        ? (x.data?.target === 'practice'
            ? `${x.data?.student} · ${x.data?.task} · ${x.data?.score} 分（${x.data?.detail}）`
            : `${x.data?.student} · 课堂表现 ${(x.data?.delta ?? 0) > 0 ? '+' : ''}${x.data?.delta}（${x.data?.reason}）`)
        : (x.error || '失败')
    }))
    bMsg.value = `成功 ${r.done ?? 0} 条${r.failed ? `，失败 ${r.failed} 条` : ''}`
    if (r.done) {
      void refreshScores()
      void loadClassroom(true)
      if (mode.value === 'summary') void loadSummary(true)
    }
  } catch (e) {
    bErr.value = `接口不可用：${(e as Error).message}`
  } finally {
    bBusy.value = false
  }
}

function switchMode(m: Mode) {  mode.value = m
  if (m === 'summary' && !summaryRows.value.length) void loadSummary()
  if (m === 'classroom' && !classroomRecords.value.length) void loadClassroom()
}

async function loadSummary(force = false) {
  busySummary.value = true
  try {
    const r = await api.scoreSummary(activeClass.value || undefined, force)
    summaryRows.value = r.rows ?? []
    summaryNote.value = r.note ?? r.error ?? ''
  } catch {
    summaryRows.value = []
    summaryNote.value = '后端未就绪，暂无法读取飞书学生表'
  } finally {
    busySummary.value = false
  }
}

async function loadClassroom(force = false) {
  busyClassroom.value = true
  try {
    const r = await api.scoreClassroom(activeClass.value || undefined, force)
    classroomRecords.value = r.records ?? []
    classroomStudents.value = r.students ?? []
    classroomReasons.value = r.reasons ?? []
  } catch {
    classroomRecords.value = []
    classroomStudents.value = []
    classroomReasons.value = []
  } finally {
    busyClassroom.value = false
  }
}

/** 课堂表现分页：34 人以上时避免整卡被 max-height 裁掉 */
const cbPage = ref(1)
const cbSize = ref(15)
const cbCount = computed(() => Math.max(1, Math.ceil(classroomStudents.value.length / cbSize.value)))
const cbRows = computed(() => {
  const start = (cbPage.value - 1) * cbSize.value
  return classroomStudents.value.slice(start, start + cbSize.value)
})
function cbGoto(p: number) {
  cbPage.value = Math.min(Math.max(1, p), cbCount.value)
}
watch([activeClass, cbSize], () => {
  cbPage.value = 1
})

/** 课堂表现速览：人次、人数、人均、净加分 */
const cbStat = computed(() => {
  const n = classroomStudents.value.length
  const times = classroomRecords.value.length
  const sum = classroomStudents.value.reduce((a, s) => a + (s.delta || 0), 0)
  return { n, times, per: n ? (times / n).toFixed(2) : '—', sum }
})

/* 综合成绩右侧分析：分布、分项均分、需关注名单 */
const ana = computed(() => {
  const rows = summaryRows.value
  const totals = rows.map(r => r.total).filter((v): v is number => typeof v === 'number')
  const empty = { avg: '—', max: '—', min: '—', passRate: '—', std: '—',
    maxName: '', minName: '', buckets: [], parts: [], risk: [] }
  if (!totals.length) return empty

  const avg = totals.reduce((a, b) => a + b, 0) / totals.length
  const std = Math.sqrt(totals.reduce((a, b) => a + (b - avg) ** 2, 0) / totals.length)
  const top = rows.reduce((a, b) => ((b.total ?? -1) > (a.total ?? -1) ? b : a))
  const low = rows.reduce((a, b) => ((b.total ?? 999) < (a.total ?? 999) ? b : a))

  const defs = [
    { key: '≥85', tone: 'A', min: 85 },
    { key: '80-85', tone: 'B', min: 80 },
    { key: '75-80', tone: 'C', min: 75 },
    { key: '70-75', tone: 'D', min: 70 },
    { key: '<70', tone: 'E', min: -1 }
  ]
  const counts = defs.map(d => totals.filter(t => t >= d.min).length)
  // 逐级下减，得到每个区间的真实人数
  const buckets = defs.map((d, i) => {
    const count = i === 0 ? counts[0] : counts[i] - counts[i - 1]
    return { key: d.key, tone: d.tone, count, width: (count / rows.length) * 100 }
  })

  const meanOf = (k: 'classroom' | 'attendance' | 'practice' | 'projectScore') => {
    const list = rows.map(r => r[k]).filter((v): v is number => typeof v === 'number')
    return list.length ? list.reduce((a, b) => a + b, 0) / list.length : 0
  }
  const raw = [
    { key: '课堂表现', value: meanOf('classroom') },
    { key: '出勤', value: meanOf('attendance') },
    { key: '实操均分', value: meanOf('practice') },
    { key: '项目完成分', value: meanOf('projectScore') }
  ]
  const peak = Math.max(...raw.map(r => r.value), 1)
  const parts = raw.map(r => ({ ...r, value: fmt(r.value), width: (r.value / peak) * 100 }))

  const risk = [...rows]
    .filter(r => (r.total ?? 0) < 70 || (r.attendance ?? 100) < 90 || (r.practice ?? 100) < 70)
    .sort((a, b) => (a.total ?? 0) - (b.total ?? 0))
    .slice(0, 6)
    .map(r => {
      const why: string[] = []
      if ((r.total ?? 0) < 70) why.push('总分偏低')
      if ((r.attendance ?? 100) < 90) why.push(`出勤 ${fmt(r.attendance)}`)
      if ((r.practice ?? 100) < 70) why.push(`实操 ${fmt(r.practice)}`)
      return { id: r.id, name: r.name, total: fmt(r.total), why: why.join(' · ') }
    })

  return {
    avg: fmt(avg), std: fmt(std), max: fmt(top.total), min: fmt(low.total),
    maxName: top.name, minName: low.name,
    passRate: `${((totals.filter(t => t >= 60).length / totals.length) * 100).toFixed(0)}%`,
    buckets, parts, risk
  }
})

/** 页头说明随板块切换，避免综合/课堂页仍挂着技能成绩的来源说明 */
/** 页头说明：正文随板块切换 */
const headNote = computed(() => {
  if (mode.value === 'summary') return summaryNote.value || '综合成绩 · 读飞书多维表格「学生表」的公式汇总'
  if (mode.value === 'classroom') {
    return `课堂表现 · 读飞书多维表格「课堂表现成绩表」 · ${classroomStudents.value.length} 人 · 累计 ${classroomRecords.value.length} 次加减分`
  }
  return scoreNote.value || '班级 × 项目矩阵 · 读飞书多维表格「实操成绩表」'
})

function fmt(v: number | null | undefined, digits = 2) {
  if (typeof v !== 'number' || Number.isNaN(v)) return '—'
  return Number.isInteger(v) ? String(v) : v.toFixed(digits)
}

function fmtPct(v: number | null | undefined, digits = 0) {
  if (typeof v !== 'number' || Number.isNaN(v)) return '—'
  return `${(v * 100).toFixed(digits)}%`
}

/** 原因构成条形：按出现次数占比，最小 4% 保证可见 */
const reasonMax = computed(() =>
  classroomReasons.value.reduce((m, r) => Math.max(m, r.count), 0) || 1
)
function reasonWidth(n: number) {
  return `${Math.max(4, Math.round((n / reasonMax.value) * 100))}%`
}

function exportSummary() {
  const head = ['排名', '学号', '姓名', '班级', '课堂表现', '出勤', '实操均分', '项目完成度', '项目完成分', '总分']
  const body = summaryRows.value.map(r => [
    r.rank ?? '', r.id, r.name, r.className,
    fmt(r.classroom), fmt(r.attendance), fmt(r.practice),
    fmtPct(r.projectDone), fmt(r.projectScore), fmt(r.total)
  ])
  downloadCsv(`综合成绩-${activeClass.value || '全部'}-${stamp()}.csv`, head, body)
}

function val(r: ScoreRow, key: string): number | null {
  const v = r.scores?.[key] ?? (r as unknown as Record<string, number | null>)[key]
  return typeof v === 'number' ? v : null
}

const rows = computed(() =>
  scoreRows.value.map(r => ({ ...r, level: r.level ?? levelOf(r.avg ?? 0, 100) }))
)

/** 表格实际展示的项目列：选了某个项目就只留那一列 */
const shownTasks = computed(() =>
  activeTask.value ? tasks.value.filter(t => t.key === activeTask.value) : tasks.value
)

/** 单项目时表头写完整字段名（任务八 VLAN综合实战），全部时用短名 */
const headLabel = (t: { key: string; label: string }) => (activeTask.value ? t.key : t.label)

/** 全部模式把表格宽度锁成整数像素：列宽一旦被容器拉伸成小数，sticky 固定列就会漏出 1px 缝隙 */
const tableStyle = computed(() =>
  activeTask.value
    ? undefined
    : { width: `${96 + 74 + shownTasks.value.length * 96 + 68 + 68 + 56 + 52}px` }
)

/* 表头是独立的一张表：横向滚动靠 JS 跟表体同步，并预留表体纵向滚动条的宽度，左右固定列才能严格对齐 */
const headWrap = ref<HTMLElement | null>(null)
const bodyWrap = ref<HTMLElement | null>(null)

function syncHead() {
  const h = headWrap.value
  const b = bodyWrap.value
  if (!h || !b) return
  const sbw = b.offsetWidth - b.clientWidth
  if (h.style.paddingRight !== (sbw > 0 ? `${sbw}px` : '0px')) {
    h.style.paddingRight = sbw > 0 ? `${sbw}px` : '0px'
  }
  h.scrollLeft = b.scrollLeft
}

const activeTaskLabel = computed(() => tasks.value.find(t => t.key === activeTask.value)?.label ?? '')

const distribution = computed(() => {
  const buckets = { A: 0, B: 0, C: 0, D: 0 }
  const levels: Array<'A' | 'B' | 'C' | 'D'> = activeTask.value
    ? (scoreRows.value
        .map(r => val(r, activeTask.value as string))
        .filter((v): v is number => typeof v === 'number')
        .map(v => levelOf(v, 100)))
    : rows.value.map(r => r.level)
  levels.forEach(l => (buckets[l] += 1))
  const max = Math.max(1, ...Object.values(buckets))
  const total = Math.max(1, Object.values(buckets).reduce((a, b) => a + b, 0))
  return (['A', 'B', 'C', 'D'] as const).map(k => ({
    key: k,
    count: buckets[k],
    width: Math.round((buckets[k] / max) * 100),
    pct: Math.round((buckets[k] / total) * 100)
  }))
})

/** 单项目时的最高分 / 最低分 / 未交名单 */
const projectStats = computed(() => {
  if (!activeTask.value) return null
  const key = activeTask.value
  const scored = scoreRows.value
    .map(r => ({ name: r.name, v: val(r, key) }))
    .filter((x): x is { name: string; v: number } => typeof x.v === 'number')
  const missingNames = scoreRows.value.filter(r => val(r, key) === null).map(r => r.name)
  const total = scoreRows.value.length
  const done = scored.length
  const rate = total ? Math.round((done / total) * 100) : 0
  if (!scored.length) {
    return {
      max: null, maxNames: [], min: null, minNames: [],
      missing: missingNames.length, missingNames, done, total, rate,
      avg: null, passRate: 0
    }
  }
  const max = Math.max(...scored.map(s => s.v))
  const min = Math.min(...scored.map(s => s.v))
  const mean = Math.round((scored.reduce((a, s) => a + s.v, 0) / done) * 10) / 10
  const passRate = Math.round((scored.filter(s => s.v >= 60).length / done) * 100)
  return {
    max,
    maxNames: scored.filter(s => s.v === max).map(s => s.name),
    min,
    minNames: scored.filter(s => s.v === min).map(s => s.name),
    missing: missingNames.length,
    missingNames,
    done, total, rate, avg: mean, passRate
  }
})

/** 均分：选了项目就看该项目已录分数的平均，没选看「总成绩」平均 */
const avg = computed(() => {
  if (activeTask.value) {
    const vals = scoreRows.value.map(r => val(r, activeTask.value as string)).filter((v): v is number => typeof v === 'number')
    if (!vals.length) return 0
    return Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10
  }
  const vals = rows.value.map(r => r.avg).filter((v): v is number => typeof v === 'number')
  if (!vals.length) return 0
  return Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10
})

const avgLabel = computed(() => (activeTask.value ? `${activeTaskLabel.value} 均分` : '总成绩均分'))

/** 单项目已录人数 / 全班人数 */
const projectFill = computed(() => {
  if (!activeTask.value || !scoreRows.value.length) return ''
  const done = scoreRows.value.filter(r => val(r, activeTask.value as string) !== null).length
  return `${done}/${scoreRows.value.length}`
})

/** 每个项目还差多少人没录 */
const pending = computed(() =>
  tasks.value.map(t => ({
    label: t.label,
    key: t.key,
    count: scoreRows.value.filter(r => val(r, t.key) === null).length
  }))
)

/** 只在有学生已录、又有空白的项目上提示；全班都没录的单独汇总一句 */
const pendingVisible = computed(() =>
  pending.value.filter(p => p.count > 0 && p.count < scoreRows.value.length)
)
const untouched = computed(() => pending.value.filter(p => p.count === scoreRows.value.length).length)

/** 选了某个项目时，待录条只给这个项目，并列出具体学生 */
const activePending = computed(() => pending.value.find(p => p.key === activeTask.value) ?? null)
const activeMissingNames = computed(() => {
  if (!activeTask.value) return []
  return scoreRows.value.filter(r => val(r, activeTask.value) === null).map(r => r.name)
})

const fillRate = computed(() => {
  const cells = scoreRows.value.length * tasks.value.length
  if (!cells) return 0
  const done = scoreRows.value.reduce(
    (a, r) => a + tasks.value.filter(t => val(r, t.key) !== null).length,
    0
  )
  return Math.round((done / cells) * 100)
})

/* ---------- 表格分页：一页 15 人，表头固定在表格内，横向滑条始终可见 ---------- */

const page = ref(1)
const pageSize = ref(15)
const pageCount = computed(() => Math.max(1, Math.ceil(rows.value.length / pageSize.value)))
const pageRows = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return rows.value.slice(start, start + pageSize.value)
})

function goto(p: number) {
  page.value = Math.min(Math.max(1, p), pageCount.value)
}
watch([activeClass, activeTask, pageSize], () => {
  page.value = 1
})
watch(pageCount, n => {
  if (page.value > n) page.value = n
})

/** 导出现有成绩（含未录空列），CSV 落地不写任何平台 */
function exportScores() {
  if (!scoreRows.value.length) return
  const keys = tasks.value.map(t => t.key)
  downloadCsv(
    `过程性成绩_${activeClass.value || '全部班级'}_${stamp()}.csv`,
    ['学号', '姓名', ...tasks.value.map(t => t.label), '已得分', '总成绩', '录项', '等级'],
    rows.value.map(r => [
      r.id,
      r.name,
      ...keys.map(k => val(r, k) ?? ''),
      r.earned ?? '',
      r.avg ?? '',
      r.recorded ?? '',
      r.level
    ])
  )
}

/** 点项目标签 = 只看该项目；回「全部」再点标签又会切回单列 */
function onChip(t: { key: string; label: string }) {
  activeTask.value = t.key
}

const slots = computed(() => {
  const first = scoreRows.value[0]
  return (first?.recorded ?? 0) + (first?.missing ?? 0) || tasks.value.length
})

/** 提醒项：缺录最多、均分最低的人排前面 */
const weak = computed(() =>
  [...rows.value]
    .filter(r => tasks.value.some(t => val(r, t.key) === null))
    .sort((a, b) => (a.avg ?? 0) - (b.avg ?? 0))
    .slice(0, 2)
    .map(r => ({
      name: r.name,
      text: `已录 ${r.recorded ?? '—'}/${slots.value} 项，均分 ${r.avg ?? '—'}`,
      note: (r.avg ?? 0) < 60 ? '建议课后单独沟通' : '提醒补录剩余项目'
    }))
)

onMounted(async () => {
  await store.loadScores()
  activeClass.value = scoreClasses.value[0] ?? '计网25级01班'
  window.addEventListener('resize', syncHead)
})

/* 顶栏切课程（不整页刷新）：重拉本课程成绩并把班级落到新名单 */
watch(() => store.courseVersion, async () => {
  activeTask.value = ''
  await store.loadScores()
  activeClass.value = store.scoreClass || scoreClasses.value[0] || ''
  if (mode.value === 'summary') void loadSummary()
  if (mode.value === 'classroom') void loadClassroom()
})

/* 换视图/翻页/换班级后重新对齐表头与表体 */
watch([activeTask, page, pageSize, rows], () => void nextTick(syncHead))

/* 数据是异步到的：第一次拿到项目列时默认进单项目视图，之后用户选「全部」就不再抢回 */
let defaulted = false
watch(
  scoreTasks,
  list => {
    if (!defaulted && list.length) {
      activeTask.value = list[0].key
      defaulted = true
    }
  },
  { immediate: true }
)
</script>

<template>
  <div class="phead">
    <h1>过程性成绩</h1>
    <p>
      {{ headNote }}
      <span v-if="store.scoreAt" class="atime">数据时间 {{ store.scoreAt }}</span>
    </p>
  </div>

  <div class="modes">
    <span class="chip" :class="{ on: mode === 'skill' }" @click="switchMode('skill')">技能成绩</span>
    <span class="chip" :class="{ on: mode === 'summary' }" @click="switchMode('summary')">综合成绩</span>
    <span class="chip" :class="{ on: mode === 'classroom' }" @click="switchMode('classroom')">课堂表现</span>
    <span class="toolnote">
      {{ mode === 'skill' ? '按项目列看成绩矩阵' : mode === 'summary' ? '飞书学生表公式总分' : '课堂加减分明细' }}
    </span>
  </div>

  <div class="filters">
    <span class="flabel">班级</span>
    <div class="fgroup">
      <span v-for="c in classes" :key="c" class="chip" :class="{ on: activeClass === c }" @click="pickClass(c)">{{ c }}</span>
    </div>
    <template v-if="mode === 'skill'">
      <span class="flabel">项目</span>
      <div class="fgroup tasks">
        <span class="chip" :class="{ on: activeTask === '' }" @click="activeTask = ''">全部</span>
        <span
          v-for="t in tasks"
          :key="t.key"
          class="chip"
          :class="{ on: activeTask === t.key }"
          :title="t.key"
          @click="onChip(t)"
        >{{ t.label }}</span>
      </div>
    </template>
  </div>

  <!-- 综合成绩：直接沿用飞书学生表的公式总分与排名，不在本地重算 -->
  <div v-if="mode === 'summary'" class="layout">
    <div class="card">
      <div class="card-h">
        <span class="t">综合成绩（飞书公式汇总）</span>
        <span class="h-sub">
          {{ summaryRows.length }} 人 · 总分＝课堂表现＋出勤＋实操＋项目完成度
        </span>
        <div class="rt">
          <button class="btn sm" :disabled="busySummary" @click="loadSummary(true)">
            {{ busySummary ? '读取中…' : '刷新飞书' }}
          </button>
          <button class="btn sm" :disabled="!summaryRows.length" @click="exportSummary">导出</button>
        </div>
      </div>
      <div class="card-b">
        <table class="tb sumtb">
          <colgroup>
            <col style="width: 54px" /><col style="width: 98px" /><col style="width: 82px" />
            <col style="width: 118px" /><col style="width: 80px" /><col style="width: 66px" />
            <col style="width: 88px" /><col style="width: 92px" /><col style="width: 92px" />
            <col style="width: 72px" />
          </colgroup>
          <thead>
            <tr>
              <th>排名</th><th>学号</th><th>姓名</th><th>班级</th>
              <th>课堂表现</th><th>出勤</th><th>实操均分</th>
              <th title="飞书公式 完成比例">完成度</th><th>项目完成分</th><th>总分</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in summaryRows" :key="r.id">
              <td class="num">{{ r.rank ?? '—' }}</td>
              <td class="num">{{ r.id }}</td>
              <td>{{ r.name }}</td>
              <td>{{ r.className }}</td>
              <td class="num">{{ fmt(r.classroom) }}</td>
              <td class="num">{{ fmt(r.attendance) }}</td>
              <td class="num">{{ fmt(r.practice) }}</td>
              <td class="num" title="飞书项目完成度（完成比例）">{{ fmtPct(r.projectDone) }}</td>
              <td class="num">{{ fmt(r.projectScore) }}</td>
              <td class="num"><b>{{ fmt(r.total) }}</b></td>
            </tr>
            <tr v-if="!summaryRows.length"><td colspan="10" class="empty">暂无数据</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="side">
      <div class="card" style="margin-bottom: 14px">
        <div class="card-h"><span class="t">总分分布</span><span class="h-sub">均分 {{ ana.avg }}</span></div>
        <div class="card-b">
          <div v-for="b in ana.buckets" :key="b.key" class="barline sum">
            <span class="k">{{ b.key }}</span>
            <div class="bar"><i :class="'k' + b.tone" :style="{ width: b.width + '%' }"></i></div>
            <span class="v num">{{ b.count }} 人</span>
          </div>
          <div class="ana-grid">
            <div><span>最高</span><b>{{ ana.max }}</b><em>{{ ana.maxName }}</em></div>
            <div><span>最低</span><b>{{ ana.min }}</b><em>{{ ana.minName }}</em></div>
            <div><span>及格率</span><b>{{ ana.passRate }}</b><em>≥60 分</em></div>
            <div><span>标准差</span><b>{{ ana.std }}</b><em>离散度</em></div>
          </div>
        </div>
      </div>

      <div class="card" style="margin-bottom: 14px">
        <div class="card-h"><span class="t">分项均分</span><span class="h-sub">本班 / 折分前后对照</span></div>
        <div class="card-b">
          <div v-for="p in ana.parts" :key="p.key" class="partline">
            <span class="k">{{ p.key }}</span>
            <div class="bar"><i :style="{ width: p.width + '%' }"></i></div>
            <span class="v num">{{ p.value }}</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-h"><span class="t">需关注</span><span class="h-sub">按总分从低到高</span></div>
        <div class="card-b">
          <div v-if="ana.risk.length" class="alerts">
            <div v-for="r in ana.risk" :key="r.id" class="todo">
              <span class="pri m"></span>
              <div class="txt">{{ r.name }} {{ r.total }} 分<em>{{ r.why }}</em></div>
            </div>
          </div>
          <p v-else class="cmdnote">本班暂无低分或零分项学生。</p>
        </div>
      </div>
    </div>
  </div>

  <!-- 课堂表现：一人一行（累计分 + 原因合并），右侧原因构成 -->
  <div v-else-if="mode === 'classroom'" class="layout">
    <div class="card">
      <div class="card-h">
        <span class="t">课堂表现汇总</span>
        <span class="h-sub">{{ classroomStudents.length }} 人 · 累计 {{ classroomRecords.length }} 次 · 按累计分排序</span>
        <div class="rt">
          <button class="btn sm" :disabled="busyClassroom" @click="loadClassroom(true)">
            {{ busyClassroom ? '读取中…' : '刷新飞书' }}
          </button>
        </div>
      </div>
      <div class="card-b">
        <div class="tablewrap cwrap">
        <table class="tb cbtb">
          <thead>
            <tr>
              <th style="width: 92px">学号</th><th style="width: 76px">姓名</th>
              <th style="width: 52px">次数</th><th style="width: 86px">累计加减分</th>
              <th style="width: 96px">最近一次</th>
              <th>加减分明细（同因合并）</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in cbRows" :key="s.sid">
              <td class="num">{{ s.sid }}</td>
              <td>{{ s.name }}</td>
              <td class="num">{{ s.count }}</td>
              <td class="num strong" :class="{ up: s.delta > 0, down: s.delta < 0 }">
                {{ s.delta > 0 ? '+' : '' }}{{ fmt(s.delta) }}
              </td>
              <td class="num date">{{ s.lastDate || '—' }}</td>
              <td>
                <span v-for="rr in s.reasons" :key="rr.reason" class="rchip"
                      :class="{ up: rr.delta > 0, down: rr.delta < 0 }"
                      :title="`${rr.reason}：${rr.count} 次，合计 ${rr.delta > 0 ? '+' : ''}${fmt(rr.delta)}`">
                  {{ rr.reason }}<em>{{ rr.delta > 0 ? '+' : '' }}{{ fmt(rr.delta) }}</em><i v-if="rr.count > 1">×{{ rr.count }}</i>
                </span>
                <span v-if="!s.reasons.length" class="dim">—</span>
              </td>
            </tr>
            <tr v-if="!classroomStudents.length"><td colspan="6" class="empty">暂无数据</td></tr>
          </tbody>
        </table>
        </div>
        <div v-if="classroomStudents.length" class="pager">
          <span class="cnt">第 {{ cbPage }} / {{ cbCount }} 页 · 共 {{ classroomStudents.length }} 人</span>
          <div class="rt">
            <button class="btn sm" :disabled="cbPage <= 1" @click="cbGoto(cbPage - 1)">‹ 上一页</button>
            <button class="btn sm" :disabled="cbPage >= cbCount" @click="cbGoto(cbPage + 1)">下一页 ›</button>
            <span class="sz">
              每页
              <select v-model.number="cbSize">
                <option :value="15">15</option>
                <option :value="34">34</option>
                <option :value="60">60</option>
              </select>
            </span>
          </div>
        </div>
      </div>
    </div>

    <div class="side">
      <div class="card">
        <div class="card-h"><span class="t">原因构成</span><span class="h-sub">按次数排序</span></div>
        <div class="card-b">
          <div class="rsum">
            <div class="rscell"><span>累计人次</span><b>{{ cbStat.times }}<em>次</em></b></div>
            <div class="rscell"><span>涉及学生</span><b>{{ cbStat.n }}<em>人</em></b></div>
            <div class="rscell"><span>人均次数</span><b>{{ cbStat.per }}</b></div>
            <div class="rscell"><span>净加分</span><b :class="{ up: cbStat.sum > 0, down: cbStat.sum < 0 }">{{ cbStat.sum > 0 ? '+' : '' }}{{ fmt(cbStat.sum) }}</b></div>
          </div>
          <div v-for="r in classroomReasons" :key="r.reason" class="rrow">
            <div class="rtop">
              <span class="rname">{{ r.reason }}</span>
              <span class="rnum" :class="{ up: r.delta > 0, down: r.delta < 0 }">
                {{ r.delta > 0 ? '+' : '' }}{{ fmt(r.delta) }}
              </span>
            </div>
            <div class="rbar"><i :class="{ down: r.delta < 0 }" :style="{ width: reasonWidth(r.count) }"></i></div>
            <div class="rlab">{{ r.count }} 次 · {{ r.students }} 人</div>
          </div>
          <div v-if="!classroomReasons.length" class="empty">暂无数据</div>
          <p class="rfoot">累计加减分＝该生所有加减分之和，与「综合成绩」里的课堂表现得分一致；同一原因多次出现会合并成一枚标签。</p>
        </div>
      </div>
    </div>
  </div>

  <div v-if="mode === 'skill'" class="layout">
    <div class="card">
      <div class="card-h">
        <span class="t">成绩矩阵</span>
        <span class="h-sub">
          <template v-if="activeTask">
            {{ rows.length }} 人 · 只看 {{ activeTaskLabel }} · 已录 {{ projectFill }} · {{ avgLabel }} {{ avg }}
          </template>
          <template v-else>
            {{ rows.length }} 人 · {{ tasks.length }} 个项目 · 已录 {{ fillRate }}% · 总成绩＝已录项均分
          </template>
        </span>
        <div class="rt">
          <button
            v-if="!activeTask && tableWidth > 0"
            class="btn sm"
            title="向左翻一屏"
            @click="pageScroll(-1)"
          >‹</button>
          <button
            v-if="!activeTask && tableWidth > 0"
            class="btn sm"
            title="向右翻一屏"
            @click="pageScroll(1)"
          >›</button>
          <button class="btn sm" :disabled="refreshing === 'scores'" @click="refreshScores"
            title="先从飞书同步到本地库，再只读本地渲染（每天 22:00 也会自动同步一次）">
            {{ refreshing === 'scores' ? '同步中…' : '同步飞书' }}
          </button>
          <button class="btn sm" disabled title="写入飞书成绩接口未接入，暂不支持导入">批量导入</button>
          <button class="btn sm" :disabled="!scoreRows.length" @click="exportScores">导出</button>
        </div>
      </div>
      <!-- 表头独立成表：不参与纵向滚动，永远贴在表格上方，横向由 JS 与表体同步 -->
      <div ref="headWrap" class="tablehead">
        <table class="tb wide head" :class="{ single: !!activeTask }" :style="tableStyle">
          <colgroup>
            <col style="width: 96px" /><col style="width: 74px" />
            <col v-for="t in shownTasks" :key="t.key" :style="activeTask ? undefined : 'width: 96px'" />
            <col style="width: 68px" /><col style="width: 68px" /><col style="width: 56px" /><col style="width: 52px" />
          </colgroup>
          <thead>
            <tr>
              <th class="c-id">学号</th><th class="c-name">姓名</th>
              <th v-for="t in shownTasks" :key="t.key" class="c-task" :title="t.key">{{ headLabel(t) }}</th>
              <th class="c-sum">已得分</th><th class="c-sum">总成绩</th>
              <th class="c-rec">录项</th><th class="c-lv">等级</th>
            </tr>
          </thead>
        </table>
      </div>
      <div ref="bodyWrap" class="tablewrap" @scroll="syncHead">
        <table class="tb wide" :class="{ single: !!activeTask }" :style="tableStyle">
          <colgroup>
            <col style="width: 96px" /><col style="width: 74px" />
            <col v-for="t in shownTasks" :key="t.key" :style="activeTask ? undefined : 'width: 96px'" />
            <col style="width: 68px" /><col style="width: 68px" /><col style="width: 56px" /><col style="width: 52px" />
          </colgroup>
          <tbody>
            <tr v-for="r in pageRows" :key="r.id">
              <td class="num">{{ r.id }}</td>
              <td>{{ r.name }}</td>
              <td v-for="t in shownTasks" :key="t.key" class="num" :class="{ blank: val(r, t.key) === null }">
                <div v-if="activeTask" class="onecell" :class="{ missing: val(r, t.key) === null }">
                  <span class="sc">{{ val(r, t.key) ?? '未录' }}</span>
                  <span v-if="val(r, t.key) !== null" class="track"><i :style="{ width: (val(r, t.key) ?? 0) + '%' }"></i></span>
                  <span v-else class="track blank"></span>
                </div>
                <template v-else>{{ val(r, t.key) ?? '—' }}</template>
              </td>
              <td class="num">{{ r.earned ?? '—' }}</td>
              <td class="num" style="font-weight: 700">{{ r.avg ?? '—' }}</td>
              <td class="num" style="color: var(--ink3)">{{ r.recorded ?? '—' }}/{{ slots }}</td>
              <td><span class="badge" :class="levelTone(r.level)">{{ r.level }}</span></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="pager">
        <span class="cnt">第 {{ page }} / {{ pageCount }} 页 · 共 {{ rows.length }} 人</span>
        <div class="rt">
          <button class="btn sm" :disabled="page <= 1" @click="goto(page - 1)">‹ 上一页</button>
          <button class="btn sm" :disabled="page >= pageCount" @click="goto(page + 1)">下一页 ›</button>
          <span class="sz">
            每页
            <select v-model.number="pageSize">
              <option :value="15">15</option>
              <option :value="30">30</option>
              <option :value="50">50</option>
            </select>
          </span>
        </div>
      </div>
      <div class="kbar" style="padding: 10px 16px; border-top: 1px solid var(--line2); display: flex; flex-wrap: wrap; gap: 6px 12px; align-items: baseline">
        <template v-if="activeTask">
          <span>待录 · {{ activePending?.label ?? '' }} <b>{{ activePending?.count ?? 0 }}</b> 人</span>
          <span v-if="activeMissingNames.length" class="names">{{ activeMissingNames.join('、') }}</span>
          <span v-else style="color: var(--ink3)">该项目已全部录完</span>
        </template>
        <template v-else>
          <span v-for="p in pendingVisible" :key="p.key" style="margin-right: 14px">待录 · {{ p.label }} <b>{{ p.count }}</b> 人</span>
          <span v-if="untouched" style="margin-right: 14px; color: var(--ink3)">其余 {{ untouched }} 个项目全班未录</span>
        </template>
      </div>
    </div>

    <div class="side">
      <div class="card regcard">
        <div class="card-h">
          <span class="t">成绩登记</span>
          <span class="h-sub">写飞书 · 即时生效</span>
          <div class="rt">
            <span class="seg2">
              <span :class="{ on: regMode === 'single' }" @click="regMode = 'single'">单条</span>
              <span :class="{ on: regMode === 'batch' }" @click="regMode = 'batch'">批量</span>
            </span>
          </div>
        </div>
        <div class="card-b">
          <div class="regfield">
            <span class="flab">项目</span>
            <select v-model="qTask" class="qinput" :disabled="regBusy">
              <option value="">不选项目（记课堂表现）</option>
              <option v-for="t in tasks" :key="t.key" :value="t.key">{{ t.label }}</option>
            </select>
          </div>
          <div v-if="!qTask" class="regfield">
            <span class="flab">原因</span>
            <select v-model="qReason" class="qinput" :disabled="regBusy">
              <option value="">加减分原因</option>
              <option v-for="r in reasons" :key="r" :value="r">{{ r }}</option>
            </select>
        </div>

          <template v-if="regMode === 'single'">
            <div class="regfield">
              <span class="flab">对象</span>
              <input v-model="qWho" class="qinput" placeholder="学号或姓名" :disabled="regBusy" />
            </div>
            <div class="regfield">
              <span class="flab">分数</span>
              <input v-model="qScore" class="qinput" type="number" placeholder="0–100" :disabled="regBusy" />
            </div>
            <button class="btn primary wide" :disabled="regBusy" @click="submitQuick">
              {{ regBusy ? '写入中…' : '提交并确认' }}
            </button>
          </template>

          <template v-else>
            <textarea v-model="bText" class="qinput qta" :disabled="regBusy"
              placeholder="每行一条：学号 分数（可带姓名）&#10;202510818 冯玉荣 100&#10;202510053 85"></textarea>
            <button class="btn primary wide" :disabled="regBusy || !batchCount" @click="submitBatch">
              {{ regBusy ? '写入中…' : `批量写入 ${batchCount} 条` }}
            </button>
            <p class="qhint">已识别 {{ batchCount }} 条 · {{ qTask || qReason || '未选项目/原因' }}</p>
          </template>

          <p v-if="qErr || bErr" class="qmsg bad">{{ qErr || bErr }}</p>
          <p v-else-if="qMsg || bMsg" class="qmsg ok">{{ qMsg || bMsg }}</p>
          <div v-if="bRows.length" class="qres">
            <div v-for="(r, i) in bRows" :key="i" class="qresline" :class="r.ok ? 'ok' : 'bad'">
              <b>{{ r.who }}</b><span>{{ r.text }}</span>
            </div>
          </div>
          <p v-if="!qErr && !bErr && !qMsg && !bMsg && !bRows.length" class="cmdnote">
            选项目并填分数 → 写「实操成绩表」；不选项目、选原因 → 写「课堂表现成绩表」。
          </p>
        </div>
      </div>

      <div class="card">
        <div class="card-h"><span class="t">班级分布</span><span class="h-sub">{{ avgLabel }} {{ avg }}</span></div>
        <div class="card-b">
          <template v-if="projectStats">
            <div class="psgrid">
              <div class="pscell"><span>已录</span><b>{{ projectStats.done }}<em>/{{ projectStats.total }}</em></b></div>
              <div class="pscell"><span>录入率</span><b>{{ projectStats.rate }}<em>%</em></b></div>
              <div class="pscell"><span>均分</span><b>{{ projectStats.avg ?? '—' }}</b></div>
              <div class="pscell"><span>及格率</span><b>{{ projectStats.passRate }}<em>%</em></b></div>
            </div>
            <div class="prog"><i :style="{ width: projectStats.rate + '%' }"></i></div>
            <div class="proglab">未录 {{ projectStats.missing }} 人</div>
          </template>
          <div v-for="d in distribution" :key="d.key" class="barline">
            <span class="k">{{ d.key }}</span>
            <div class="bar"><i :class="'k' + d.key" :style="{ width: d.width + '%' }"></i></div>
            <span class="v num">{{ d.count }} 人</span>
            <span class="p num">{{ d.pct }}%</span>
          </div>
          <div v-if="projectStats" class="pstats">
            <div class="psrow">
              <span class="k">最高分</span><b>{{ projectStats.max ?? '—' }}</b>
              <span class="nm" :title="projectStats.maxNames.join('、')">{{ projectStats.maxNames.join('、') || '—' }}</span>
            </div>
            <div class="psrow">
              <span class="k">最低分</span><b>{{ projectStats.min ?? '—' }}</b>
              <span class="nm" :title="projectStats.minNames.join('、')">{{ projectStats.minNames.join('、') || '—' }}</span>
            </div>
            <div class="psrow">
              <span class="k">未交</span><b>{{ projectStats.missing }} 人</b>
              <span class="nm" :title="projectStats.missingNames.join('、')">{{ projectStats.missingNames.join('、') || '无' }}</span>
            </div>
          </div>
          <div v-else class="alerts">
            <div v-for="w in weak" :key="w.name" class="todo">
              <span class="pri m"></span>
              <div class="txt">{{ w.name }} {{ w.text }}<em>{{ w.note }}</em></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <ConfirmDialog
    v-model:open="confirmOpen"
    title="成绩登记确认"
    :rows="[
      { k: '对象', v: activeClass + ' · 待登记学生' },
      { k: '项目', v: '任务十七' },
      { k: '分数', v: '88' },
      { k: '说明', v: '当前只读接入，确认不会改动飞书表（写入接口待开发）' }
    ]"
  />
</template>

<style scoped>
.phead { margin-bottom: 18px; }
.phead h1 { margin: 0; font-size: 22px; letter-spacing: 0.3px; }
.phead p { margin: 4px 0 0; font-size: 12px; color: var(--ink3); }
.atime {
  display: inline-block; margin-left: 8px; padding: 1px 7px; border-radius: 10px;
  border: 1px solid var(--line); background: #fafbfc; font-size: 11px; color: var(--ink3);
  font-variant-numeric: tabular-nums;
}

.filters { display: flex; align-items: center; gap: 10px; padding: 0 0 14px; flex-wrap: nowrap; min-width: 0; }
.filters { align-items: flex-start; }
.filters > .flabel { padding-top: 6px; }
/* 三个板块切换：技能成绩 / 综合成绩 / 课堂表现 */
.modes { display: flex; align-items: center; gap: 8px; padding: 0 0 10px; }
.modes .chip { font-weight: 600; padding: 5px 14px; }
/* 筛选行：标签固定 + 胶囊单行滚动，避免换行参差 */
.flabel { flex: 0 0 auto; font-size: 10.5px; letter-spacing: 1px; color: var(--ink4); }
.fgroup { display: flex; gap: 5px; align-items: center; min-width: 0; overflow-x: auto; padding-bottom: 2px; scrollbar-width: none; }
.fgroup.tasks .chip { padding: 3px 7px; font-size: 10.5px; }
.fgroup::-webkit-scrollbar { height: 0; }
.fgroup.tasks { flex: 1; flex-wrap: wrap; overflow: visible; row-gap: 5px; }
.fgroup .chip { flex: 0 0 auto; }
.toolnote { margin-left: auto; font-size: 11px; color: var(--ink3); }
.toolnote { white-space: nowrap; }
.card-b table.tb td.up { color: #0f7a4d; font-weight: 600; }
.card-b table.tb td.down { color: var(--bad); font-weight: 600; }
.card-b table.tb td.empty { text-align: center; color: var(--muted); padding: 18px 0; }
.gap { font-size: 11px; color: var(--ink3); margin-left: 8px; }
.chip.dim { opacity: 0.45; cursor: not-allowed; }

.layout { display: grid; grid-template-columns: minmax(0, 1fr) 322px; gap: 14px; align-items: stretch; }
.layout > .card { min-width: 0; }
.tablewrap { overflow: auto; max-width: 100%; max-height: 58vh; }

/* 固定列宽 + 独立边框：sticky 才不会因自动分列而错位 */
.tb.wide { table-layout: fixed; width: 100%; border-collapse: separate; border-spacing: 0; }
.tb.wide th, .tb.wide td { white-space: nowrap; }
.tb.wide .c-id { width: 96px; }
.tb.wide .c-name { width: 74px; }
.tb.wide .c-task { width: 96px; }
.tb.wide .c-sum { width: 68px; }
.tb.wide .c-rec { width: 56px; }
.tb.wide .c-lv { width: 52px; }
/* 单项目模式：项目列吃掉剩余宽度，写完整字段名，分数后面跟一条进度轨道 */
.tb.wide.single th.c-task { width: auto; white-space: normal; text-align: center; }
.onecell { display: flex; align-items: center; gap: 12px; min-width: 190px; max-width: 420px; margin: 0 auto; padding-right: 6px; }
.onecell .sc { width: 44px; text-align: right; font-weight: 600; font-variant-numeric: tabular-nums; }
.onecell .sc.blank { color: var(--ink4); font-weight: 400; }
.track { flex: 1; height: 6px; background: #eef1f5; border-radius: 3px; overflow: hidden; }
.track.blank { background: transparent; border-bottom: 1px dashed #d4dbe4; height: 0; border-radius: 0; }
.onecell.missing .sc { color: var(--ink4); font-weight: 400; }
.track i { display: block; height: 100%; border-radius: 3px; background: linear-gradient(90deg, #7fb2fb, #1f6feb); }

/* 表头独立一张表，横向靠 JS 同步；它不参与纵向滚动，永远不会被行内容顶掉或漏出缝 */
.tablehead { overflow: hidden; }
.tb.wide thead th {
  height: 36px; line-height: 16px;
  background: #fafbfc; border-bottom: 1px solid var(--line);
}
.tb.wide tbody td { height: 36px; line-height: 18px; }
/* 左固定：学号 96px + 姓名 74px */
.tb.wide th.c-id, .tb.wide td:first-child { position: sticky; left: 0; z-index: 3; background: #fff; }
.tb.wide th.c-name, .tb.wide td:nth-child(2) {
  position: sticky; left: 96px; z-index: 3; background: #fff;
  box-shadow: 1px 0 0 #fff, 6px 0 8px -6px rgba(20, 30, 50, 0.16);
}
/* 右固定：已得分 / 总成绩 / 录项 / 等级 */
.tb.wide th.c-sum, .tb.wide th.c-rec, .tb.wide th.c-lv,
.tb.wide td:nth-last-child(-n+4) {
  position: sticky; z-index: 3; background: #fff;
  box-shadow: -1px 0 0 #fff;
}
.tb.wide td:nth-last-child(1), .tb.wide th:nth-last-child(1) { right: 0; }
.tb.wide td:nth-last-child(2), .tb.wide th:nth-last-child(2) { right: 52px; }
.tb.wide td:nth-last-child(3), .tb.wide th:nth-last-child(3) { right: 108px; }
.tb.wide td:nth-last-child(4), .tb.wide th:nth-last-child(4) { right: 176px; }
.tb.wide td:nth-last-child(4) { box-shadow: -1px 0 0 #fff, -6px 0 8px -6px rgba(20, 30, 50, 0.16); }
/* 表头里的固定列压住表体，并保留表头下沿的 1px 遮盖 */
.tb.wide thead th.c-id, .tb.wide thead th.c-name,
.tb.wide thead th.c-sum, .tb.wide thead th.c-rec, .tb.wide thead th.c-lv {
  z-index: 6; background: #fafbfc; box-shadow: 0 1px 0 #fafbfc, 1px 0 0 #fafbfc;
}

/* 单项目模式：汇总列居中排 */
.tb.wide.single th.c-sum, .tb.wide.single th.c-rec,
.tb.wide.single td:nth-last-child(-n+4) { text-align: center; }

.pager {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 8px 14px; border-top: 1px solid var(--line2); font-size: 11.5px; color: var(--ink3);
}
.pager .rt { display: flex; align-items: center; gap: 8px; }
.pager select { border: 1px solid var(--line2); border-radius: 6px; padding: 2px 4px; font-size: 11.5px; background: #fff; color: var(--ink); }
.pager .btn[disabled] { opacity: 0.4; cursor: not-allowed; }

/* 顶部横滑条：只是滚动条本体，透明、不占视觉重量 */
.hscroll { overflow-x: auto; overflow-y: hidden; height: 16px; margin: 0 6px 2px; }
.hspacer { height: 1px; }
.hscroll::-webkit-scrollbar { height: 10px; }
.hscroll::-webkit-scrollbar-track { background: transparent; }
.hscroll::-webkit-scrollbar-thumb { background: #d3dbe5; border-radius: 6px; }
.side { min-width: 0; display: flex; flex-direction: column; gap: 14px; }
.side .card { display: flex; flex-direction: column; }
.side .card:last-child { flex: 1; }
/* 单条 / 批量切换 */
.seg2 { display: inline-flex; padding: 2px; background: #f2f4f7; border-radius: 8px; gap: 2px; }
.seg2 span { font-size: 11px; padding: 3px 10px; border-radius: 6px; cursor: pointer; color: var(--ink2); }
.seg2 span.on { background: #fff; color: var(--brand-deep); font-weight: 700; box-shadow: 0 1px 2px rgba(14,27,42,.08); }
/* 表单：标签 + 控件一行，纵向间距统一 */
.regfield { display: grid; grid-template-columns: 40px 1fr; gap: 8px; align-items: center; margin-bottom: 8px; }
.regfield .flab { font-size: 11px; color: var(--ink3); }
.regfield .qinput { margin-bottom: 0; }
.wide { width: 100%; justify-content: center; }
.row2 { display: flex; gap: 8px; margin: 8px 0; }
.card-b .row2 .input { padding: 8px 10px; }
.input.off { background: #f5f7fa; color: var(--ink4); border-style: dashed; cursor: not-allowed; }

.blank { color: var(--ink4); }

.kbar .names { color: var(--ink3); font-size: 11.5px; line-height: 1.6; }

.cmdnote { font-size: 10.5px; color: var(--ink3); margin: 11px 0 0; padding-top: 10px; border-top: 1px dashed var(--line2); }
/* 快速登记表单 */
.qinput { width: 100%; height: 32px; padding: 0 10px; margin-bottom: 8px; border: 1px solid var(--line2); border-radius: 8px; background: #fff; font-size: 12px; color: var(--ink); outline: none; box-sizing: border-box; }
.qinput:focus { border-color: var(--pri); box-shadow: 0 0 0 2px rgba(31, 111, 235, .12); }
.qta { height: 96px; padding: 8px 10px; resize: vertical; font-family: inherit; line-height: 1.6; }
.qrow { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 6px; }
.qhint { font-size: 11px; color: var(--ink3); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.qres { margin-top: 8px; max-height: 180px; overflow: auto; border-top: 1px dashed var(--line2); padding-top: 6px; }
.qresline { display: flex; gap: 8px; font-size: 11px; padding: 3px 0; line-height: 1.5; }
.qresline b { flex: 0 0 84px; font-weight: 600; }
.qresline.ok { color: #1a7f4b; }
.qresline.bad { color: #b42318; }
.qmsg { font-size: 11px; margin: 10px 0 0; line-height: 1.5; }
.qmsg.ok { color: #0f7a4d; }
.qmsg.bad { color: var(--bad); }

.barline { display: flex; align-items: center; gap: 10px; font-size: 11.5px; margin-bottom: 8px; }
/* 综合成绩表：固定列比例 + 100% 宽，避免「班级」列吃掉所有空白 */
.sumtb { width: 100%; table-layout: fixed; }
.barline.sum .k { width: 52px; }
.barline.sum .bar i.kE { background: linear-gradient(90deg, #b9c0cb, #8d95a3); }
/* 右侧分析：四宫格指标与分项条 */
.ana-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 12px; padding-top: 10px; border-top: 1px dashed var(--line2); }
.ana-grid > div { display: flex; flex-direction: column; gap: 2px; }
.ana-grid span { font-size: 10.5px; color: var(--ink3); }
.ana-grid b { font-size: 14px; font-variant-numeric: tabular-nums; }
.ana-grid em { font-size: 10.5px; font-style: normal; color: var(--ink3); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.partline { display: flex; align-items: center; gap: 8px; font-size: 11.5px; margin-bottom: 8px; }
.partline .k { width: 60px; color: var(--ink3); }
.partline .bar { flex: 1; height: 7px; background: #eef1f5; border-radius: 4px; overflow: hidden; }
.partline .bar i { display: block; height: 100%; border-radius: 4px; background: linear-gradient(90deg, #8fb8ef, #1f6feb); }
.partline .v { width: 40px; text-align: right; font-variant-numeric: tabular-nums; }
.barline .k { width: 32px; color: var(--ink3); }
.barline .bar { flex: 1; height: 7px; background: #eef1f5; border-radius: 4px; overflow: hidden; }
.barline .bar i { display: block; height: 100%; border-radius: 4px; }
.barline .bar i.kA { background: linear-gradient(90deg, #3fa76f, #1e9e6a); }
.barline .bar i.kB { background: linear-gradient(90deg, #5a9bf8, #1f6feb); }
.barline .bar i.kC { background: linear-gradient(90deg, #f0be6a, #d08a1b); }
.barline .bar i.kD { background: linear-gradient(90deg, #e88478, #d6503f); }
.barline .v { width: 38px; text-align: right; }

.alerts { border-top: 1px dashed var(--line2); margin-top: 13px; padding-top: 8px; }
.alerts .todo { padding: 7px 0; border: none; }
.alerts .todo .txt { font-size: 11.5px; }

/* 单项目：最高分 / 最低分 / 未交 */
.pstats { border-top: 1px dashed var(--line2); margin-top: 13px; padding-top: 10px; }
.psrow { display: flex; gap: 8px; align-items: baseline; padding: 6px 0; font-size: 11.5px; }
.psrow .k { width: 44px; color: var(--ink3); flex: 0 0 44px; }
.psrow b { font-size: 15px; font-variant-numeric: tabular-nums; }
.psrow .nm { color: var(--ink3); line-height: 1.5; }

/* 课堂表现：一人一行 + 原因色标 */
.cwrap { max-height: none; }
.cbtb td.num.strong { font-weight: 700; font-size: 13px; }
.cbtb td.date { color: var(--ink3); font-size: 11px; }
.cbtb .rchip {
  display: inline-flex; align-items: baseline; gap: 3px; margin: 2px 5px 2px 0;
  padding: 2px 7px; border-radius: 999px; font-size: 11px; line-height: 1.5;
  background: #f1f5fa; color: var(--ink2); border: 1px solid var(--line);
}
.cbtb .rchip em { font-style: normal; font-weight: 600; font-variant-numeric: tabular-nums; }
.cbtb .rchip i { font-style: normal; color: var(--ink3); font-size: 10px; }
.cbtb .rchip.up { background: #eaf4ff; border-color: #cfe4ff; color: #1a5fb4; }
.cbtb .rchip.up em { color: #1a5fb4; }
.cbtb .rchip.down { background: #fdf1ef; border-color: #f6d9d3; color: #b4432f; }
.cbtb .rchip.down em { color: #b4432f; }
.cbtb .dim { color: var(--ink3); }

.rsum { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 12px; }
.rscell { background: #f7f9fb; border-radius: 8px; padding: 7px 10px; display: flex; flex-direction: column; gap: 1px; }
.rscell span { font-size: 10.5px; color: var(--ink3); }
.rscell b { font-size: 16px; font-variant-numeric: tabular-nums; line-height: 1.15; }
.rscell b em { font-style: normal; font-size: 10.5px; color: var(--ink3); font-weight: 500; }
.rscell b.up { color: #1a5fb4; }
.rscell b.down { color: #b4432f; }
.rrow { padding: 9px 0 8px; border-bottom: 1px dashed var(--line2); }
.rrow:last-of-type { border-bottom: none; }
.rtop { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; font-size: 12px; }
.rname { color: var(--ink); }
.rnum { font-variant-numeric: tabular-nums; font-weight: 600; color: var(--ink2); }
.rnum.up { color: #1a5fb4; }
.rnum.down { color: #b4432f; }
.rbar { height: 5px; border-radius: 3px; background: var(--line2); margin: 6px 0 4px; overflow: hidden; }
.rbar i { display: block; height: 100%; border-radius: 3px; background: linear-gradient(90deg, #7fb0f5, #1f6feb); }
.rbar i.down { background: linear-gradient(90deg, #efac9f, #d6503f); }
.rlab { font-size: 10.5px; color: var(--ink3); }
.rfoot { font-size: 10.5px; color: var(--ink3); line-height: 1.6; margin: 10px 0 0; padding-top: 8px; border-top: 1px dashed var(--line2); }

@media (max-width: 1000px) {
  .layout { grid-template-columns: 1fr; }
}
/* —— 手机 / 窄屏：单列堆叠，成绩矩阵横向滚动，筛选行允许换行 —— */
@media (max-width: 900px) {
  .phead { margin-bottom: 12px; }
  .phead h1 { font-size: 20px; }
  .phead p { font-size: 11.5px; }
  .modes { flex-wrap: wrap; gap: 6px; padding-bottom: 8px; }
  .filters { flex-wrap: wrap; gap: 6px; padding-bottom: 10px; }
  .fgroup { flex: 1 1 100%; overflow-x: auto; }
  .toolnote { margin-left: 0; }
  .layout { grid-template-columns: 1fr; gap: 12px; }
  .tablewrap { max-height: none; overflow-x: auto; overflow-y: visible; }
  .tb.wide { min-width: 700px; width: 760px; }
  .tb { min-width: 560px; }
}
/* 覆盖：班级分布底部统计按三列对齐，长名单省略不换行 */
.psrow { display: grid; grid-template-columns: 44px 58px 1fr; gap: 6px; align-items: baseline; padding: 7px 0; font-size: 11.5px; border-top: 1px dashed var(--line2); }
.psrow:first-child { border-top: none; }
.psrow .k { width: auto; flex: none; color: var(--ink3); }
.psrow b { font-size: 14px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.psrow .nm { width: auto; flex: none; color: var(--ink2); font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
/* 班级分布：录入进度四宫格 + 进度条 + 占比列 */
.psgrid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px; }
.pscell { background: #f7f9fb; border-radius: 8px; padding: 7px 10px; display: flex; flex-direction: column; gap: 1px; }
.pscell span { font-size: 10.5px; color: var(--ink3); }
.pscell b { font-size: 16px; font-variant-numeric: tabular-nums; line-height: 1.15; }
.pscell b em { font-style: normal; font-size: 10.5px; color: var(--ink3); font-weight: 500; }
.prog { height: 6px; background: #eef1f5; border-radius: 4px; overflow: hidden; }
.prog i { display: block; height: 100%; background: linear-gradient(90deg, #5a9bf8, #1f6feb); border-radius: 4px; }
.proglab { font-size: 10.5px; color: var(--ink3); margin: 5px 0 10px; }
.barline .p { width: 34px; text-align: right; color: var(--ink3); font-size: 10.5px; }
.barline { padding-bottom: 8px; margin-bottom: 0; border-bottom: 1px dashed var(--line2); }
.barline:last-of-type { border-bottom: none; }.psgrid { grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 9px; }
.pscell { padding: 6px 8px; }
.pscell span { font-size: 10px; }
.pscell b { font-size: 14.5px; }
.progrow { display: grid; grid-template-columns: 1fr 62px; gap: 8px; align-items: center; margin-bottom: 10px; }
.proglab { margin: 0; text-align: right; }
.barline { padding-bottom: 6px; margin-bottom: 6px; }
.pstats { padding-top: 8px; margin-top: 4px; }
.psrow { padding: 5px 0; }
/* 手机端表格宽度强制锁死，避免列被压成 1 个字 */
@media (max-width: 900px) {
  .tablewrap, .tablehead { overflow-x: auto; }
  .tb.wide { width: 720px !important; min-width: 720px !important; }
  .tb.wide .c-name { width: 80px; }
  /* 课堂表现：手机上收起学号/日期两列，明细换行显示，不用横向滑动 */
  .tb.cbtb { width: 100% !important; min-width: 0 !important; }
  .tb.cbtb th:nth-child(1), .tb.cbtb td:nth-child(1),
  .tb.cbtb th:nth-child(5), .tb.cbtb td:nth-child(5) { display: none; }
  .tb.cbtb td, .tb.cbtb th { white-space: normal; }
  .tb.cbtb th { white-space: nowrap; }
  .tb.cbtb th:nth-child(2) { width: 60px !important; }
  .tb.cbtb th:nth-child(3) { width: 48px !important; }
  .tb.cbtb th:nth-child(4) { width: 84px !important; }
  .tb.cbtb .rchip { font-size: 10px; padding: 1px 6px; }
  /* 手机端关掉右侧固定列，否则它会盖住姓名列只剩一个字 */
  .tb.wide th.c-sum, .tb.wide th.c-rec, .tb.wide th.c-lv,
  .tb.wide td:nth-last-child(-n+4) { position: static; box-shadow: none; right: auto; }
}
</style>



















