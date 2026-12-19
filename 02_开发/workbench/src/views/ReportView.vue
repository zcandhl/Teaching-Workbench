<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '@/adapters/api'
import { COMMENT_MAX, COMMENT_MIN, appendTail, checkComment } from '@/domain/comment'
import { downloadCsv, stamp } from '@/utils/download'

type MirrorStudent = {
  sid: string
  name: string
  plan: string
  mode: string
  need: number
  submit: number
  pass: number
  back: number
  wait: number
  mirrored: number
  fetchedAt: string
  blogAt: string
}
type Blog = {
  sid: string
  name: string
  week: string
  title: string
  status: string
  submitted: string
  words: number
  body: string
  comment: string
  score: number | null
  period: string
  fetchedAt: string
}
type ReviewRow = {
  sid: string
  name: string
  title: string
  plan: string
  score: number
  comment: string
  mode: string
  ok: boolean
  err: string
  source: string
  at: string
}

/* ---------- 本地镜像 ---------- */
const students = ref<MirrorStudent[]>([])
const dataAt = ref('')
const counts = ref({ wait: 0, pass: 0, back: 0, all: 0, mirrored: 0, due: 0, dueDone: 0, missing: 0 })
const plan = ref<{ startDate: string; weeks: number; elapsedWeeks: number; source: string }>({
  startDate: '',
  weeks: 28,
  elapsedWeeks: 0,
  source: ''
})
const syncInfo = ref<{ status: string; message: string; startedAt: string; finishedAt: string } | null>(null)
const syncing = ref(false)
const syncMsg = ref('')
const errText = ref('')

/* ---------- 校友邦登录态 ---------- */
const session = ref<{
  login: boolean
  user: string
  lastPing: string
  intervalMin: number
  snapshotAt: string
  credSaved: boolean
  accountMasked: string
}>({
  login: false,
  user: '',
  lastPing: '',
  intervalMin: 10,
  snapshotAt: '',
  credSaved: false,
  accountMasked: ''
})
const sessionBusy = ref(false)
const credOpen = ref(false)
const credForm = ref({ school: '某高职院校', account: '', password: '' })
const credBusy = ref(false)

const curSid = ref('')
const blogs = ref<Blog[]>([])
const curWeek = ref('')
const curBlog = computed(() => blogs.value.find((b) => b.week === curWeek.value) || null)

/* ---------- 评语 ---------- */
const score = ref(86)
const comment = ref('')
const submitting = ref(false)
const result = ref<{ ok: boolean; text: string } | null>(null)
const check = computed(() => checkComment(comment.value))

/* ---------- 台账 ---------- */
const reviews = ref<ReviewRow[]>([])
const reviewTotal = ref(0)
const reviewsLoading = ref(false)
const page = ref(0)
const pageSize = 12
const fKw = ref('')
const fOk = ref<'' | 'ok' | 'fail'>('')
const fDays = ref(0)

const sched = ref<{
  plan: string
  lastRun: string
  lastOk: boolean | null
  lastCount: number
  lastName?: string
  lastSource?: string
  lastSync?: string
  auto?: boolean
  autoNote?: string
} | null>(null)
const progMap = ref<Record<string, { avgScore: number | null; lastAt: string }>>({})

const err = computed(() => {
  const e = errText.value
  if (!e) return ''
  if (/webSocket|fetch failed|ECONNREFUSED/i.test(e)) return '专用 Chrome 未启动或未登录，同步会失败；本地已抓到的内容照常可看。'
  return e.length > 100 ? e.slice(0, 100) + '…' : e
})

const shownStudents = computed(() =>
  students.value.slice().sort((a, b) => (b.wait - a.wait) || (b.back - a.back) || a.sid.localeCompare(b.sid))
)
/** 本周应交篇数：按实习已过周次算，不拿整学期的 28 周压人 */
const dueOf = (s: MirrorStudent) => Math.max(0, Math.min(plan.value.elapsedWeeks || 0, s.need || plan.value.weeks || 0))
const lackOf = (s: MirrorStudent) => Math.max(0, dueOf(s) - (s.submit || 0))
const lackTotal = computed(() => counts.value.missing)
const curStudent = computed(() => students.value.find((s) => s.sid === curSid.value) || null)
const totalPages = computed(() => Math.max(1, Math.ceil(reviewTotal.value / pageSize)))
const statusText = (s: string) => (s === 'pass' ? '已通过' : s === 'wait' ? '待批阅' : s === 'back' ? '已退回' : '未知')
const mask = (s: string) => (s === 'pass' ? 'st-pass' : s === 'wait' ? 'st-wait' : s === 'back' ? 'st-back' : 'st-unknown')
/** 周次标签：优先用站点给的「关联日期」起始日，没有再退回提交日期；同一周多篇时补序号 */
const weekLabel = (b: Blog, i: number) => {
  const d = (b.period || '').slice(5, 10) || (b.submitted || '').slice(5, 10)
  const base = d ? d.replace('.', '/') : '—'
  const same = blogs.value.filter((x) => ((x.period || '').slice(5, 10) || (x.submitted || '').slice(5, 10)) === d)
  return same.length > 1 ? `${base}·${same.indexOf(b) + 1}` : base
}

/* ---------- 加载 ---------- */
async function loadMirror() {
  try {
    const r = await api.xybMirror()
    students.value = r.students || []
    dataAt.value = r.dataAt || ''
    counts.value = r.counts || counts.value
    if (r.plan) plan.value = r.plan
    syncInfo.value = r.sync
    syncing.value = !!r.running
    if (!curSid.value && students.value.length) {
      const hot = students.value.find((s) => s.wait > 0) || students.value[0]
      await selectStudent(hot.sid)
    }
  } catch {
    errText.value = '读取本地镜像失败（后端未启动？）'
  }
}

async function selectStudent(sid: string) {
  curSid.value = sid
  try {
    const r = await api.xybMirrorBlogs(sid)
    blogs.value = r.items || []
    const prefer = blogs.value.find((b) => b.status === 'wait') || blogs.value[0]
    if (prefer) pickWeek(prefer.week)
    else {
      curWeek.value = ''
      comment.value = ''
    }
  } catch {
    blogs.value = []
  }
}

function pickWeek(week: string) {
  curWeek.value = week
  const b = curBlog.value
  comment.value = b?.comment || ''
  score.value = b?.score || 86
  result.value = null
}

async function runSync(sid = '') {
  if (syncing.value) return
  syncing.value = true
  syncMsg.value = sid ? '正在同步该学生的周志…' : '正在同步全部学生（限速抓取，约 1–3 分钟）…'
  try {
    await api.xybSync(sid)
    await pollSync()
  } catch (e) {
    syncMsg.value = `同步启动失败：${String((e as Error).message || e).slice(0, 60)}`
    syncing.value = false
  }
}

async function pollSync() {
  for (let i = 0; i < 180; i++) {
    await new Promise((r) => setTimeout(r, 3000))
    try {
      const s = await api.xybSyncStatus()
      if (!s.running) {
        syncing.value = false
        syncMsg.value = s.latest?.message || '同步完成'
        await Promise.all([loadMirror(), loadProgress()])
        if (curSid.value) await selectStudent(curSid.value)
        return
      }
    } catch {
      /* 单次轮询失败忽略 */
    }
  }
  syncing.value = false
  syncMsg.value = '同步仍在后台进行，稍后刷新页面查看'
}

async function loadProgress() {
  try {
    const r = await api.xybProgress()
    const m: Record<string, { avgScore: number | null; lastAt: string }> = {}
    for (const p of r.items) m[p.sid] = { avgScore: p.avgScore, lastAt: p.lastAt }
    progMap.value = m
  } catch {
    progMap.value = {}
  }
}

async function loadSched() {
  try {
    sched.value = await api.xybScheduler()
  } catch {
    sched.value = null
  }
}

async function loadReviews(reset = false) {
  if (reset) page.value = 0
  reviewsLoading.value = true
  try {
    const r = await api.xybReviews({
      limit: pageSize,
      offset: page.value * pageSize,
      kw: fKw.value.trim(),
      ok: fOk.value,
      days: fDays.value
    })
    reviews.value = r.items || []
    reviewTotal.value = r.total || 0
  } catch {
    reviews.value = []
    reviewTotal.value = 0
  } finally {
    reviewsLoading.value = false
  }
}

/* ---------- 写回 ---------- */
function ensureTail() {
  comment.value = appendTail(comment.value)
}

async function submit() {
  const b = curBlog.value
  if (!b) return
  submitting.value = true
  result.value = null
  try {
    const r = await api.xybApprove({
      sid: b.sid,
      score: score.value,
      comment: comment.value,
      name: b.name,
      title: b.title,
      source: 'manual'
    })
    if (r.ok) {
      result.value = { ok: true, text: `已写回校友邦（${r.name || b.name} · ${score.value} 分 · 操作记录已核验）` }
      await Promise.all([selectStudent(b.sid), loadMirror(), loadReviews(), loadProgress()])
    } else {
      result.value = { ok: false, text: r.error || '写回失败' }
    }
  } catch (e) {
    result.value = { ok: false, text: `请求失败：${String((e as Error).message || e).slice(0, 70)}` }
  } finally {
    submitting.value = false
  }
}

async function exportLedger() {
  try {
    const r = await api.xybReviews({ limit: 300, kw: fKw.value.trim(), ok: fOk.value, days: fDays.value })
    downloadCsv(
      `批阅台账_${stamp()}.csv`,
      ['时间', '学号', '姓名', '周志标题', '分数', '方式', '结果', '来源', '评语'],
      (r.items || []).map((x) => [x.at, x.sid, x.name, x.title, x.score, x.mode || '', x.ok ? '成功' : '失败', x.source, x.comment])
    )
  } catch {
    syncMsg.value = '导出失败，请稍后重试'
  }
}

async function exportMissing() {
  try {
    const r = await api.xybMissing()
    downloadCsv(
      `缺交名单_第${r.plan.elapsedWeeks}周_${stamp()}.csv`,
      ['学号', '姓名', '应交', '已交', '缺交', '最后提交', '最后状态'],
      r.items.map((x) => [
        x.sid,
        x.name,
        x.due,
        x.submit,
        x.miss,
        x.last || '',
        x.lastStatus === 'back' ? '已退回' : x.lastStatus === 'pass' ? '已通过' : '—'
      ])
    )
    syncMsg.value = r.people ? `已导出 ${r.people} 人 / 共缺 ${r.total} 篇` : '本周没有缺交'
  } catch {
    syncMsg.value = '导出失败，请稍后重试'
  }
}

async function copyRemind() {
  try {
    const r = await api.xybMissing()
    const head = `岗位实习周志（实习第${r.plan.elapsedWeeks}周，每人应交${r.plan.elapsedWeeks}篇）`
    const lines = r.items.length
      ? r.items.map((x) => `${x.name}（${x.sid}）已交${x.submit}篇，缺${x.miss}篇，最后提交${x.last || '—'}`)
      : ['本周无缺交']
    await navigator.clipboard.writeText([head, ...lines].join('\n'))
    syncMsg.value = r.people ? `提醒文案已复制（${r.people} 人）` : '本周无缺交，已复制说明'
  } catch {
    syncMsg.value = '复制失败，可改用「缺交名单」导出'
  }
}

/* ---------- 校友邦登录态 ---------- */
async function loadSession() {
  try {
    const s = await api.xybSession()
    session.value = {
      ...session.value,
      login: !!s.login,
      user: s.user || '',
      lastPing: s.lastPing || '',
      intervalMin: s.intervalMin || 10,
      snapshotAt: s.snapshotAt || '',
      credSaved: !!s.creds?.saved,
      accountMasked: s.creds?.accountMasked || ''
    }
    if (s.creds?.school) credForm.value.school = s.creds.school
  } catch {
    /* 浏览器没开时保持未登录提示即可 */
  }
}

/* 一键登录：后端代填学校/账号/密码并点「教师登录」，验证码由人工点几个字 */
async function autoLogin() {
  if (!session.value.credSaved) {
    credOpen.value = true
    syncMsg.value = '先保存一次校友邦账号密码（加密存在本机），以后就能一键登录'
    return
  }
  sessionBusy.value = true
  syncMsg.value = '正在把登录表单填好…'
  try {
    const r = await api.xybSessionLogin(180)
    if (r.login) {
      syncMsg.value = `已登录（${r.filled ? '表单自动填写' : '复用会话'}），心跳恢复`
    } else if (r.needCaptcha) {
      syncMsg.value = '表单已填好、验证码已弹出：请在浏览器窗口按顺序点出提示的字，点完自动登录'
      setTimeout(loadSession, 12000)
      setTimeout(loadSession, 30000)
      return
    } else {
      syncMsg.value = r.error || r.message || '登录未完成'
    }
    await loadSession()
  } catch (e) {
    syncMsg.value = `一键登录失败：${String((e as Error).message || e).slice(0, 60)}`
  } finally {
    sessionBusy.value = false
  }
}

async function saveCred() {
  if (!credForm.value.account.trim() || !credForm.value.password) {
    syncMsg.value = '账号和密码都要填'
    return
  }
  credBusy.value = true
  try {
    const r = await api.xybCredsSave({ ...credForm.value })
    if (r.ok) {
      credForm.value.password = ''
      credOpen.value = false
      session.value = { ...session.value, credSaved: true, accountMasked: r.accountMasked || '' }
      syncMsg.value = '账号已加密保存（DPAPI，换电脑或换 Windows 用户即失效）'
    } else {
      syncMsg.value = `保存失败：${r.error || ''}`
    }
  } catch (e) {
    syncMsg.value = `保存失败：${String((e as Error).message || e).slice(0, 60)}`
  } finally {
    credBusy.value = false
  }
}

async function loginXyb() {
  sessionBusy.value = true
  try {
    const r = await api.xybSessionOpen()
    syncMsg.value = r.ok
      ? '已打开专用浏览器，请在弹出的窗口登录校友邦；登录后点「记住登录」'
      : `打开失败：${r.error || '未知原因'}`
  } catch (e) {
    syncMsg.value = `打开失败：${String((e as Error).message || e).slice(0, 60)}`
  } finally {
    sessionBusy.value = false
  }
}

async function saveLogin() {
  sessionBusy.value = true
  try {
    const r = await api.xybSessionSave()
    session.value = { ...session.value, snapshotAt: r.savedAt || '' }
    syncMsg.value = r.ok ? `已记住登录（${r.count ?? 0} 条 cookie）` : `记住失败：${r.error || ''}`
  } catch (e) {
    syncMsg.value = `记住失败：${String((e as Error).message || e).slice(0, 60)}`
  } finally {
    sessionBusy.value = false
  }
}

watch(curSid, () => {
  if (!blogs.value.length) {
    curWeek.value = ''
    comment.value = ''
  }
})

onMounted(async () => {
  loadSession()
  await Promise.all([loadMirror(), loadProgress(), loadSched(), loadReviews()])
})
</script>

<template>
  <div class="phead">
    <div class="prow">
      <div>
        <h1>岗位实习周报</h1>
        <p>
          本地镜像 · 数据时间 {{ dataAt || '尚未同步' }} · 已存 {{ counts.mirrored }} 篇正文
          <span class="h-sub">
            · 实习第 {{ plan.elapsedWeeks }} / {{ plan.weeks }} 周（起算 {{ plan.startDate || '—' }}）
          </span>
          <span v-if="syncing" class="syncing">同步中…</span>
        </p>
      </div>
      <div class="pacts">
        <span class="authchip" :class="session.login ? 'on' : 'off'"
          :title="session.login ? `心跳保活每 ${session.intervalMin} 分钟一次，最近 ${session.lastPing || '—'}` : '登录态已失效，需登录一次'">
          <i></i>{{ session.login ? `校友邦 · ${session.user || '已登录'}` : '校友邦 · 未登录' }}
        </span>
        <button v-if="!session.login" class="btn sm primary" :disabled="sessionBusy" @click="autoLogin">
          {{ sessionBusy ? '正在登录…' : '一键登录' }}
        </button>
        <button v-if="!session.login" class="btn sm" :disabled="sessionBusy" @click="loginXyb">打开窗口</button>
        <button v-else class="btn sm" :disabled="sessionBusy" @click="saveLogin">记住登录</button>
        <button class="btn sm" :disabled="sessionBusy" @click="credOpen = true">
          {{ session.credSaved ? `账号 ${session.accountMasked}` : '填账号' }}
        </button>
        <button class="btn sm" :disabled="syncing" @click="runSync('')">
          {{ syncing ? '同步中…' : '同步全部' }}
        </button>
        <button class="btn sm" :disabled="syncing || !curSid" @click="runSync(curSid)">同步本生</button>
        <button class="btn sm" @click="exportMissing">缺交名单</button>
        <button class="btn sm" @click="copyRemind">复制提醒</button>
      </div>
    </div>
    <p v-if="!session.login" class="loginbar">
      校友邦登录已失效：点「一键登录」——学校/账号/密码会自动填好，你只需在弹出的验证码上按顺序点几个字；
      登录后后台每 {{ session.intervalMin }} 分钟心跳保活，浏览器不关就不用再登。
    </p>
    <p v-if="syncMsg" class="syncmsg">{{ syncMsg }}</p>
    <p v-if="err" class="errbar">{{ err }}</p>
    <div v-if="credOpen" class="credmask" @click.self="credOpen = false">
      <div class="credbox">
        <h3>校友邦教师账号</h3>
        <p class="credtip">
          密码用 Windows DPAPI 加密后只存本机，换电脑或换 Windows 用户即失效；接口不回传明文。
        </p>
        <label>学校<input v-model="credForm.school" placeholder="学校名称" /></label>
        <label>账号<input v-model="credForm.account" placeholder="工号" autocomplete="off" /></label>
        <label>密码<input v-model="credForm.password" type="password" placeholder="仅首次填写" autocomplete="new-password" /></label>
        <div class="credact">
          <button class="btn sm" @click="credOpen = false">取消</button>
          <button class="btn sm primary" :disabled="credBusy" @click="saveCred">
            {{ credBusy ? '保存中…' : '加密保存' }}
          </button>
        </div>
      </div>
    </div>
  </div>

  <div class="kpis">
    <div class="kpi">
      <span class="kl">待批阅</span>
      <b class="kv" :class="{ warn: counts.wait > 0 }">{{ counts.wait }}</b>
      <span class="kd">篇 · 已镜像 {{ counts.mirrored }} 篇</span>
    </div>
    <div class="kpi">
      <span class="kl">已通过</span>
      <b class="kv">{{ counts.pass }}</b>
      <span class="kd">篇 · 全学期 {{ counts.all }} 篇</span>
    </div>
    <div class="kpi">
      <span class="kl">本周缺交</span>
      <b class="kv" :class="{ warn: counts.missing > 0 }">{{ counts.missing }}</b>
      <span class="kd">篇 · 第 {{ plan.elapsedWeeks }} 周应交 {{ counts.due }}、已交 {{ counts.dueDone }}</span>
    </div>
    <div class="kpi">
      <span class="kl">批阅状态</span>
      <b class="kv sm" :class="{ ok: sched?.lastOk === true, warn: sched?.lastOk === false }">
        {{ sched?.lastOk === true ? '正常' : sched?.lastOk === false ? '有失败' : '暂无记录' }}
      </b>
      <span class="kd">
        {{
          sched?.lastRun
            ? `上次 ${sched.lastRun} · ${sched.lastCount} 篇${sched.lastName ? ' · ' + sched.lastName : ''}`
            : '手动批阅，无自动任务'
        }}
      </span>
    </div>
  </div>

  <div class="layout">
    <div class="card">
      <div class="card-h"><span class="t">学生</span><span class="h-sub">{{ students.length }} 人</span></div>
      <div class="card-b" style="padding: 6px">
        <div v-for="s in shownStudents" :key="s.sid" class="stu" :class="{ on: s.sid === curSid }" @click="selectStudent(s.sid)">
          <div class="grow">
            <div class="nm">{{ s.name }} <span class="h-sub">{{ s.sid }}</span></div>
            <div class="sm">
              已交 {{ s.submit }}/{{ dueOf(s) }}
              <span v-if="lackOf(s) > 0" class="tag bad">缺 {{ lackOf(s) }}</span>
              <span v-if="s.wait > 0" class="tag warn">待批 {{ s.wait }}</span>
              <span v-if="s.back > 0" class="tag bad">退回 {{ s.back }}</span>
            </div>
          </div>
          <span class="avg">{{ progMap[s.sid]?.avgScore ?? '—' }}</span>
        </div>
        <div v-if="!students.length" class="empty">
          本地还没有镜像数据<br /><span class="h-sub">点右上「同步全部」抓一次，之后都读本地</span>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-h">
        <span class="t">{{ curStudent?.name || '周志' }}</span>
        <span class="h-sub">共提交 {{ blogs.length }} 篇 · 本周应交 {{ curStudent ? dueOf(curStudent) : '—' }}</span>
      </div>
      <div class="weeks">
        <button
          v-for="(b, i) in blogs"
          :key="b.week + b.submitted"
          class="wk"
          :class="[mask(b.status), { on: b.week === curWeek }]"
          :title="`${b.title} · ${statusText(b.status)} · ${b.period || b.submitted}`"
          @click="pickWeek(b.week)"
        >
          {{ weekLabel(b, i) }}
        </button>
        <span v-if="!blogs.length" class="h-sub">该生暂无已镜像的周志</span>
      </div>
      <div class="card-b">
        <template v-if="curBlog">
          <div class="meta">
            <span class="badge" :class="curBlog.status === 'pass' ? 'b-ok' : curBlog.status === 'wait' ? 'b-warn' : 'b-idle'">
              {{ statusText(curBlog.status) }}
            </span>
            <span>{{ curBlog.title }}</span>
            <span v-if="curBlog.period">周次 {{ curBlog.period }}</span>
            <span>提交 {{ curBlog.submitted || '—' }}</span>
            <span>{{ curBlog.words || (curBlog.body || '').length }} 字</span>
            <span class="h-sub">抓取于 {{ curBlog.fetchedAt }}</span>
          </div>
          <p class="sec-b" style="white-space: pre-wrap">{{ curBlog.body || '（正文为空）' }}</p>
          <div v-if="curBlog.comment" class="teacher">
            <div class="th">我的评语 <span class="h-sub">{{ curBlog.score }} 分</span></div>
            <p>{{ curBlog.comment }}</p>
          </div>
        </template>
        <div v-else class="empty">左侧选一个学生，中间点一篇周志</div>
      </div>
    </div>

    <div class="card">
      <div class="card-h">
        <span class="t">评分与批语</span>
        <span class="h-sub">写回前自动核对姓名学号</span>
        <div class="rt"><span class="badge b-info">{{ curBlog?.name || '未选择' }}</span></div>
      </div>
      <div class="card-b">
        <div class="scorebig">
          <b class="num">{{ score }}</b><small>/ 100</small>
          <input v-model.number="score" type="range" min="50" max="100" class="slider" />
        </div>
        <div class="editorbox">
          <div class="ebar">
            <span>批语</span>
            <span class="badge b-idle">长辈口吻 · 有温度</span>
          </div>
          <textarea v-model="comment" class="editor" rows="10" placeholder="先肯定具体事实，再给关心与建议，结尾固定一句安全提醒"></textarea>
          <div class="edfoot">
            <span class="num" :style="{ color: check.inRange ? 'var(--ink3)' : 'var(--bad)' }">
              {{ check.length }} / {{ COMMENT_MAX }} 字（下限 {{ COMMENT_MIN }}）
            </span>
            <span v-if="check.hasTail" class="badge b-ok">尾句已附加</span>
            <button v-else class="btn sm" @click="ensureTail">补上尾句</button>
          </div>
          <p v-if="check.hints.length" class="hints">{{ check.hints[0] }}</p>
          <p class="rule">结尾固定「加油！在外实习注意安全哦！」</p>
        </div>
        <div class="acts">
          <button class="btn primary" style="flex: 1" :disabled="!curBlog || submitting || !check.ok" @click="submit">
            {{ submitting ? '写回中…' : '通过并写回校友邦' }}
          </button>
        </div>
        <p v-if="result" class="res" :class="result.ok ? 'ok' : 'bad'">{{ result.text }}</p>
        <p class="footnote" style="margin-top: 8px">
          写回会核对抽屉里的姓名与学号，再回读「操作记录」比对评语前缀，不一致即判失败。
        </p>
      </div>
    </div>
  </div>

  <div class="card" style="margin-top: 14px">
    <div class="card-h">
      <span class="t">批阅台账</span>
      <span class="h-sub">共 {{ reviewTotal }} 条</span>
      <div class="rt"><span class="link" @click="exportLedger">导出当前筛选 CSV</span></div>
    </div>
    <div class="filters">
      <input v-model="fKw" class="inp" placeholder="搜姓名 / 学号 / 标题 / 评语" @keyup.enter="loadReviews(true)" />
      <select v-model="fOk" class="inp sel" @change="loadReviews(true)">
        <option value="">全部结果</option>
        <option value="ok">成功</option>
        <option value="fail">失败</option>
      </select>
      <select v-model.number="fDays" class="inp sel" @change="loadReviews(true)">
        <option :value="0">全部时间</option>
        <option :value="7">近 7 天</option>
        <option :value="30">近 30 天</option>
      </select>
      <button class="btn sm" @click="loadReviews(true)">{{ reviewsLoading ? '查询中…' : '查询' }}</button>
    </div>
    <div style="padding: 2px 6px 6px; max-height: 420px; overflow: auto">
      <table class="tb">
        <thead>
          <tr><th>时间</th><th>学生</th><th>周志</th><th>分数</th><th>方式</th><th>结果</th><th>评语</th></tr>
        </thead>
        <tbody>
          <tr v-for="(r, i) in reviews" :key="i">
            <td class="num" style="white-space: nowrap">{{ r.at }}</td>
            <td>{{ r.name }}<span class="h-sub"> {{ r.sid }}</span></td>
            <td style="max-width: 140px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">{{ r.title }}</td>
            <td class="num">{{ r.score }}</td>
            <td>{{ r.mode === 'again' ? '重新批阅' : '首次批阅' }}</td>
            <td><span class="badge" :class="r.ok ? 'b-ok' : 'b-warn'">{{ r.ok ? '成功' : '失败' }}</span></td>
            <td style="max-width: 420px">{{ r.ok ? r.comment : r.err || r.comment }}</td>
          </tr>
          <tr v-if="!reviews.length && !reviewsLoading">
            <td colspan="7" class="empty" style="padding: 26px 10px">没有符合条件的记录</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="pager">
      <button class="btn sm" :disabled="page === 0" @click="(page--, loadReviews())">上一页</button>
      <span class="h-sub">{{ page + 1 }} / {{ totalPages }}</span>
      <button class="btn sm" :disabled="page + 1 >= totalPages" @click="(page++, loadReviews())">下一页</button>
    </div>
  </div>
</template>

<style scoped>
.phead { margin-bottom: 14px; }
.prow { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.phead h1 { margin: 0; font-size: 22px; letter-spacing: 0.3px; }
.phead p { margin: 4px 0 0; font-size: 12px; color: var(--ink3); }
.pacts { display: flex; gap: 8px; }
.syncing { color: var(--brand); margin-left: 6px; }
.syncmsg { margin: 6px 0 0; font-size: 11.5px; color: var(--ink2); }
.errbar { margin: 8px 0 0; padding: 8px 10px; border-radius: 8px; background: var(--bad-soft); color: #a03123; font-size: 11.5px; line-height: 1.6; border: 1px solid #f3d3ce; }
.authchip { display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 9px; border-radius: 999px; font-size: 11px; border: 1px solid var(--line); background: #fff; color: var(--ink2); white-space: nowrap; }
.authchip i { width: 6px; height: 6px; border-radius: 50%; background: #c9ccd1; }
.authchip.on { color: #1a7f37; border-color: #cfe8d5; background: #f4fbf5; }
.authchip.on i { background: #2fb457; }
.authchip.off { color: #a03123; border-color: #f3d3ce; background: #fdf4f2; }
.authchip.off i { background: #d9534f; }
.loginbar { margin: 8px 0 0; padding: 8px 10px; border-radius: 8px; background: #fff8e6; border: 1px solid #f2e2b6; color: #8a6a17; font-size: 11.5px; line-height: 1.6; }
.credmask { position: fixed; inset: 0; background: rgba(17, 24, 39, .38); display: flex; align-items: center; justify-content: center; z-index: 90; }
.credbox { width: min(420px, 92vw); background: #fff; border-radius: 12px; padding: 18px 20px; box-shadow: 0 18px 48px rgba(15, 23, 42, .22); }
.credbox h3 { margin: 0 0 6px; font-size: 15px; color: var(--ink); }
.credtip { margin: 0 0 12px; font-size: 11.5px; line-height: 1.6; color: var(--ink2); }
.credbox label { display: block; margin-bottom: 10px; font-size: 11.5px; color: var(--ink2); }
.credbox input { display: block; width: 100%; margin-top: 4px; height: 34px; padding: 0 10px; border: 1px solid var(--line); border-radius: 8px; font-size: 12.5px; color: var(--ink); outline: none; box-sizing: border-box; }
.credbox input:focus { border-color: #8ea8ff; box-shadow: 0 0 0 3px rgba(90, 125, 255, .12); }
.credact { display: flex; justify-content: flex-end; gap: 8px; margin-top: 14px; }

.kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px; }
.kpi { background: #fff; border: 1px solid var(--line); border-radius: 12px; padding: 12px 14px; display: flex; flex-direction: column; gap: 2px; }
.kpi .kl { font-size: 11px; color: var(--ink3); }
.kpi .kv { font-size: 26px; font-weight: 900; letter-spacing: -0.5px; line-height: 1.2; }
.kpi .kv.sm { font-size: 18px; }
.kpi .kv.ok { color: #1a7f37; }
.kpi .kd { font-size: 10.5px; color: var(--ink3); }
.warn { color: #c2410c; }
.bad { color: #c2410c; }

.layout { display: grid; grid-template-columns: 290px minmax(0, 1fr) 380px; gap: 14px; align-items: stretch; }
.layout .card { display: flex; flex-direction: column; }
.layout .card > .card-b { flex: 1; min-height: 0; overflow: auto; }

.stu { display: flex; align-items: center; gap: 8px; padding: 9px 10px; border-radius: 9px; border-bottom: 1px solid var(--line2); cursor: pointer; }
.stu:last-child { border-bottom: none; }
.stu.on { background: var(--brand-soft); border-bottom-color: transparent; }
.stu .grow { flex: 1; min-width: 0; }
.stu .nm { font-size: 12.5px; font-weight: 500; color: var(--ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.stu .sm { font-size: 10.5px; color: var(--ink3); margin-top: 2px; display: flex; gap: 6px; flex-wrap: wrap; }
.stu .avg { font-size: 12px; font-weight: 700; color: var(--ink2); }

.tag { padding: 0 4px; border-radius: 4px; }
.tag.warn { background: #fff3e6; color: #c2410c; }
.tag.bad { background: #fdeceb; color: #a03123; }

.weeks { display: flex; gap: 6px; flex-wrap: wrap; padding: 10px 12px; border-bottom: 1px solid var(--line2); }
.wk { min-width: 54px; height: 28px; border-radius: 7px; border: 1px solid var(--line); background: #fff; font-size: 11px; color: var(--ink2); cursor: pointer; padding: 0 8px; }
.wk.on { border-color: var(--brand); color: var(--brand); font-weight: 700; box-shadow: 0 0 0 2px var(--brand-soft); }
.wk.st-pass { background: #eef8f0; border-color: #cbe6d3; color: #1a7f37; }
.wk.st-wait { background: #fff6e8; border-color: #f7dcb4; color: #b45309; }
.wk.st-back { background: #fdeeed; border-color: #f3cdc8; color: #a03123; }
.wk.st-unknown { background: #f7f8fa; }

.meta { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; font-size: 11px; color: var(--ink3); margin-bottom: 10px; }
.sec-b { margin: 0; font-size: 12.5px; color: var(--ink2); line-height: 1.95; }
.teacher { margin-top: 14px; padding: 10px 12px; border-radius: 10px; background: #f7f9fc; border: 1px solid var(--line2); }
.teacher .th { font-size: 11px; color: var(--ink3); margin-bottom: 4px; }
.teacher p { margin: 0; font-size: 12px; line-height: 1.9; color: var(--ink2); }
.empty { padding: 40px 10px; text-align: center; font-size: 12px; color: var(--ink3); line-height: 1.9; }

.scorebig { display: flex; align-items: center; gap: 8px; }
.scorebig b { font-size: 30px; font-weight: 900; letter-spacing: -0.5px; }
.scorebig small { font-size: 11px; color: var(--ink3); }
.slider { flex: 1; accent-color: var(--brand); height: 3px; }
.editorbox { margin-top: 12px; padding-top: 12px; border-top: 1px dashed var(--line2); }
.ebar { display: flex; align-items: center; font-size: 11px; color: var(--ink3); margin-bottom: 6px; }
.ebar .badge { margin-left: auto; }
.editor { width: 100%; border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; font-size: 12px; line-height: 1.85; color: var(--ink); resize: vertical; background: #fafbfc; }
.editor:focus { outline: none; border-color: #a9c6f0; background: #fff; }
.edfoot { display: flex; align-items: center; gap: 8px; margin-top: 8px; font-size: 10.5px; }
.hints { color: var(--bad); font-size: 10.5px; margin: 6px 0 0; }
.rule { font-size: 10.5px; color: var(--ink3); margin: 6px 0 0; line-height: 1.7; }
.acts { display: flex; gap: 7px; margin-top: 12px; }
.res { font-size: 11.5px; margin: 8px 0 0; line-height: 1.7; }
.res.ok { color: #1a7f37; }
.res.bad { color: #a03123; }

.filters { display: flex; gap: 8px; align-items: center; padding: 10px 14px 6px; flex-wrap: wrap; }
.inp { height: 30px; border: 1px solid var(--line); border-radius: 8px; padding: 0 10px; font-size: 12px; background: #fff; }
.inp:focus { outline: none; border-color: #a9c6f0; }
.inp.sel { min-width: 110px; }
.pager { display: flex; align-items: center; justify-content: flex-end; gap: 10px; padding: 8px 14px 12px; }

@media (max-width: 1400px) { .layout { grid-template-columns: 250px 1fr 340px; } }
@media (max-width: 1120px) { .layout { grid-template-columns: 1fr; } .kpis { grid-template-columns: repeat(2, 1fr); } }
</style>