/**
 * 后端适配层：唯一与 /api/v1 打交道的地方。
 * 所有函数在失败时抛错，由 store 决定降级到本地模拟数据。
 */
import type {
  Connection,
  Lesson,
  PrepRow,
  QualityItem,
  ScoreRow,
  Session,
  WeeklyReport
} from '@/mocks'
import type { AttendanceRecord } from '@/domain/attendance'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? '/api/v1'
const TIMEOUT = 4500
export const TEACHER_TOKEN_KEY = 'wb_teacher_token'
export const COURSE_KEY = 'wb_course_id'

/** 当前课程（一门课 = 一个飞书 base）；空字符串交给后端取默认课程 */
export function currentCourse(): string {
  return localStorage.getItem(COURSE_KEY) || ''
}

export function setCourse(id: string): void {
  if (id) localStorage.setItem(COURSE_KEY, id)
  else localStorage.removeItem(COURSE_KEY)
}

/** 只有「课程作用域」接口才带 course：成绩/考勤/分析/课时/预警/学生账号。
 *  岗位实习、专业建设、备课资源属于专业或教师维度，跟某门课无关，传 course 反而会误导。 */
const COURSE_SCOPED = [
  '/scores', '/attendance', '/analysis', '/hours', '/notify',
  '/student/accounts', '/state', '/sync', '/courses'
]

function withCourse(path: string): string {
  const cid = currentCourse()
  if (!cid) return path
  const base = path.split('?')[0]
  if (!COURSE_SCOPED.some(p => base === p || base.startsWith(`${p}/`))) return path
  return `${path}${path.includes('?') ? '&' : '?'}course=${encodeURIComponent(cid)}`
}

function authHeader(): Record<string, string> {
  const tk = localStorage.getItem(TEACHER_TOKEN_KEY)
  return tk ? { Authorization: `Bearer ${tk}` } : {}
}

function authFailed() {
  localStorage.removeItem(TEACHER_TOKEN_KEY)
  if (!location.hash.startsWith('#/login')) location.hash = '#/login'
}

async function get<T>(path: string, timeout = TIMEOUT): Promise<T> {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), timeout)
  try {
    const res = await fetch(`${BASE}${withCourse(path)}`, { signal: ctrl.signal, headers: authHeader() })
    if (res.status === 401) { authFailed(); throw new Error('HTTP 401') }
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return (await res.json()) as T
  } finally {
    clearTimeout(timer)
  }
}

async function post<T>(path: string, body: unknown, timeout = 60000): Promise<T> {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), timeout)
  try {
    const res = await fetch(`${BASE}${withCourse(path)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeader() },
      body: JSON.stringify(body),
      signal: ctrl.signal
    })
    if (res.status === 401) { authFailed(); throw new Error('HTTP 401') }
    return (await res.json()) as T
  } finally {
    clearTimeout(timer)
  }
}

export type Source = 'chaoxing' | 'lark' | 'db' | 'snapshot' | 'fallback' | 'mock'

export interface LessonsPayload {
  source: Source
  note: string
  updatedAt: string
  items: Lesson[]
}

export interface Summary {
  expected: number
  present: number
  late: number
  leave: number
  absent: number
  rate: number
}

export interface HealthPayload {
  items: Array<{ system: string; ok: boolean; detail: string; level: 'ok' | 'warn' | 'bad' }>
  serverTime: string
}

/** 综合成绩一行（飞书「学生表」公式字段） */
export interface SummaryRow {
  id: string
  name: string
  className: string
  classroom: number | null
  attendance: number | null
  practice: number | null
  projectDone: number | null
  projectScore: number | null
  total: number | null
  rank: number | null
}

/** 课堂表现加分/减分记录 */
export interface ClassroomRecord {
  sid: string
  name: string
  className: string
  date: string
  delta: number
  reason: string
  total: number | null
  rater: string
}

/** 课堂表现按学生汇总 */
export interface ClassroomStudent {
  sid: string
  name: string
  className: string
  delta: number
  count: number
  total: number | null
  reasons: { reason: string; delta: number; count: number }[]
  lastDate: string
  firstDate: string
}

/** 加减分原因构成 */
export interface ClassroomReason {
  reason: string
  count: number
  delta: number
  students: number
}

/** 指令接力任务 */
export interface AgentTask {
  id: string
  text: string
  page?: string
  cls?: string
  status: 'pending' | 'running' | 'done' | 'failed'
  result?: string
  ok?: boolean | null
  createdAt?: string
  claimedAt?: string
  finishedAt?: string
}

export interface AttendAnalysis {
  ok: boolean
  error?: string
  source?: string
  note?: string
  range?: { days: number; from: string; to: string; cls: string; sessions: number }
  kpi: {
    sessions: number
    expected: number
    present: number
    abnormal: number
    rate: number
    leave: number
    absent: number
    late: number
  }
  trend: Array<{
    label: string
    date: string
    session: string
    className: string
    expected: number
    present: number
    abnormal: number
    rate: number
  }>
  byClass: Array<{ cls: string; sessions: number; expected: number; present: number; abnormal: number; rate: number }>
  types: Array<{ k: 'absent' | 'leave' | 'late'; label: string; v: number }>
  students: Array<{
    id: string
    name: string
    className: string
    count: number
    types: Record<string, number>
    last: string
  }>
}

export interface AnalysisOverview {
  ok: boolean
  error?: string
  range?: { days: number; cls: string }
  attendance: AttendAnalysis
  scores: {
    n: number
    avgTotal: number
    avgPractice: number
    avgAttendance: number
    avgClassroom: number
    avgProject: number
    passRate: number
    max: number
    maxName: string
    min: number
    minName: string
    median: number
    std: number
  }
  bands: Array<{ k: string; v: number; pct: number }>
  parts: Array<{ k: string; v: number; full: number }>
  tasks: Array<{ k: string; submitted: number; cover: number; avg: number; pass: number }>
  taskNote?: string
  riskTotal: number
  risk: Array<{
    id: string; name: string; className: string
    total: number | null; practice: number | null; attendance: number | null
    bad: number; sev: number; why: string[]
  }>
  byClass: Array<{ cls: string; n: number; rate: number; practice: number; total: number }>
  compare: null | {
    cls: string
    mine: { n: number; rate: number; practice: number; total: number; pass: number }
    grade: { n: number; rate: number; practice: number; total: number; pass: number }
  }
  low: Array<{
    id: string
    name: string
    className: string
    classroom: number | null
    attendance: number | null
    practice: number | null
    projectDone: number | null
    total: number | null
    rank: number | null
  }>
  classes: string[]
}

export interface StudentAccountRow {
  sid: string
  name: string
  className: string
  state: 'none' | 'init' | 'changed'
  isTest: boolean
  updatedAt: number | null
}

/** 课程注册表一行：学期 + 课程 + base 坐标（一门课一个 base） */
export interface CourseItem {
  id: string
  name: string
  term_id: string
  term_name: string
  base_token: string
  /** 九个逻辑表：stu/classroom/practice/att_sum/att_sess/att_bad/proj/progress/taskplan */
  tables: Record<string, string>
  classes: string[]
  enabled: boolean
  sort: number
}

export const api = {
  health: () => get<HealthPayload>('/health'),
  meta: () => get<{ dateText: string; week: string; subtitle: string }>('/meta'),
  /** 课程注册表：一门课 = 一个飞书 base，顶栏三级下拉读这里 */
  courses: () =>
    get<{ items: CourseItem[]; current: string; default: string }>('/courses', 10000),
  saveCourse: (c: CourseItem) => post<{ ok: boolean; course: CourseItem }>('/courses', c, 15000),
  deleteCourse: async (id: string) => {
    const res = await fetch(`${BASE}/courses/${encodeURIComponent(id)}`, {
      method: 'DELETE',
      headers: authHeader()
    })
    if (res.status === 401) { authFailed(); throw new Error('HTTP 401') }
    return (await res.json()) as { ok: boolean }
  },
  lessons: (force = false) => get<LessonsPayload>(`/lessons${force ? '?force=true' : ''}`, 8000),
  sessions: (force = false) =>
    get<{ items: Session[]; source?: string; note?: string; updatedAt?: string }>(`/attendance/sessions${force ? '?force=true' : ''}`, 9000),
  attendance: (id: string, force = false) =>
    get<{
      session: Session
      records: AttendanceRecord[]
      summary: Summary | null
      phrase: string | null
      source?: string
      note?: string
      fetchedAt?: string
    }>(
      `/attendance/${id}${force ? '?force=true' : ''}`,
      30000
    ),
  /** 手工改判考勤状态：写回飞书异常表，返回重读后的明细 */
  attendanceMark: (id: string, body: { id: string; name?: string; status: string; note?: string }) =>
    post<{ ok: boolean; error?: string; markNote?: string; warning?: string } & Record<string, unknown>>(
      `/attendance/${id}/mark`, body, 60000),
  /** 数据分析总览：出勤 + 实操/综合成绩合并（独立页） */
  analysisOverview: (cls = '', days = 30) =>
    get<AnalysisOverview>(`/analysis/overview?cls=${encodeURIComponent(cls)}&days=${days}`, 90000),
  /** 考勤分析：区间趋势、班级对比、异常构成、需关注学生（只读） */
  attendanceAnalysis: (cls = '', days = 30) =>
    get<AttendAnalysis>(`/attendance/analysis?cls=${encodeURIComponent(cls)}&days=${days}`, 60000),
  scores: (cls?: string, force = false) =>
    get<{
      class: string
      tasks: Array<{ key: string; label: string }>
      rows: ScoreRow[]
      classes: string[]
      slots: number
      source: string
      note: string
      updatedAt?: string
    }>(
      `/scores?${[
        cls ? `cls=${encodeURIComponent(cls)}` : '',
        force ? 'force=true' : ''
      ].filter(Boolean).join('&')}`,
      8000
    ),
  reports: () =>
    get<{ items: WeeklyReport[]; commentSample: string; tail: string }>('/reports'),
  /** 快速登记：任务列 → 实操成绩表；只有加减分 → 课堂表现成绩表 */
  quickScore: (body: {
    who: string
    task?: string
    score?: number | null
    reason?: string
    cls?: string
  }) =>
    post<{
      ok: boolean
      error?: string
      data?: {
        target: 'practice' | 'classroom'
        student: string
        sid: string
        task?: string
        score?: number
        delta?: number
        reason?: string
        detail: string
      }
    }>('/scores/quick', body, 120000),
  /** 批量登记：多行「学号 分数」一次提交，逐条返回结果 */
  quickScoreBatch: (body: {
    items: { who: string; score: number | null; task?: string; reason?: string }[]
    task?: string
    reason?: string
    cls?: string
    dry?: boolean
  }) =>
    post<{
      ok: boolean
      error?: string
      done?: number
      failed?: number
      results?: {
        who: string
        ok: boolean
        error?: string
        note?: string
        data?: {
          target: 'practice' | 'classroom'
          student: string
          sid: string
          task?: string
          score?: number
          delta?: number
          reason?: string
          detail: string
        }
      }[]
    }>('/scores/quick_batch', body, 300000),
  /** 指令接力：页面把指令入队，定时任务接单执行后回写结果 */
  agentTaskAdd: (body: { text: string; page?: string; cls?: string }) =>
    post<{ ok: boolean; error?: string; task: AgentTask }>('/agent/tasks', body, 15000),
  agentTasks: (status = '', limit = 20) =>
    get<{ ok: boolean; items: AgentTask[] }>(`/agent/tasks?status=${status}&limit=${limit}`, 15000),
  /** 综合成绩：读飞书「学生表」的公式汇总（总分/排名/各分项） */
  scoreSummary: (cls?: string, force = false) =>
    get<{
      ok: boolean
      error?: string
      rows: SummaryRow[]
      classes: string[]
      source?: string
      note?: string
    }>(`/scores/summary?${[
      cls ? `cls=${encodeURIComponent(cls)}` : '',
      force ? 'force=true' : ''
    ].filter(Boolean).join('&')}`, force ? 90000 : 12000),
  /** 本地库镜像的同步状态（上次同步时间/耗时/结果） */
  syncStatus: () =>
    get<{
      ok: boolean
      at: number
      atText: string
      note: string
      ms: number
      running: boolean
    }>(`/sync/status`, 8000),
  /** 手动同步一次飞书成绩到本地库 */
  syncRun: () =>
    post<{ ok: boolean; note: string; ms: number; atText: string }>(`/sync/run`, {}, 120000),
  /** 课堂表现：读飞书「课堂表现成绩表」的加减分明细 */
  scoreClassroom: (cls?: string, force = false) =>
    get<{
      ok: boolean
      error?: string
      records: ClassroomRecord[]
      students: ClassroomStudent[]
      reasons: ClassroomReason[]
      classes: string[]
      source?: string
      note?: string
    }>(`/scores/classroom?${[
      cls ? `cls=${encodeURIComponent(cls)}` : '',
      force ? 'force=true' : ''
    ].filter(Boolean).join('&')}`, 12000),
  /** 校友邦：登录态（是否登录、心跳结果、快照时间、保活设置） */
  xybSession: () =>
    get<{
      enabled: boolean
      intervalMin: number
      startHour: number
      endHour: number
      running: boolean
      lastPing: string
      lastResult: string
      login: boolean
      user: string
      error: string
      snapshotAt: string
      browserUp: boolean
    }>('/xyb/session', 20000),
  /** 校友邦：立刻探一次登录态 */
  xybSessionPing: () =>
    post<{ ok: boolean; login: boolean; user?: string; msg?: string; error?: string; browserUp?: boolean }>(
      '/xyb/session/ping',
      {},
      90000,
    ),
  /** 校友邦：把当前登录写成快照（下次开浏览器先回灌） */
  xybSessionSave: () =>
    post<{ ok: boolean; savedAt?: string; count?: number; error?: string }>('/xyb/session/save', {}, 90000),
  /** 校友邦：启动/前置专用 Chrome，供人工登录一次 */
  xybSessionOpen: () =>
    post<{ ok: boolean; error?: string }>('/xyb/session/open', {}, 90000),
  /** 校友邦心跳保活开关（默认 10 分钟一次，7–23 点） */
  xybKeepalive: (body: { enabled?: boolean; intervalMin?: number; startHour?: number; endHour?: number }) =>
    post<{ ok: boolean; enabled: boolean; intervalMin: number }>('/xyb/session/keepalive', body, 20000),
  /** 校友邦：一键登录（代填学校/账号/密码并点登录，验证码需人工点选） */
  xybSessionLogin: (wait = 180) =>
    post<{
      ok: boolean
      login?: boolean
      needCaptcha?: boolean
      needCreds?: boolean
      watching?: boolean
      filled?: { school: boolean; user: boolean; pwd: boolean }
      message?: string
      error?: string
    }>('/xyb/session/login', { wait }, 150000),
  /** 校友邦：保存账号密码（后端 DPAPI 加密落盘，不回传明文） */
  xybCredsSave: (body: { school: string; account: string; password: string }) =>
    post<{ ok: boolean; saved?: boolean; school?: string; accountMasked?: string; error?: string }>(
      '/xyb/session/credentials',
      body,
      30000,
    ),
  /** 校友邦：专用浏览器状态（学年/学期与各状态篇数），只读 */
  xybState: () =>
    get<{
      ok?: boolean
      error?: string
      browserUp?: boolean
      term?: { year: string; term: string } | null
      counts?: { wait: number; pass: number; back: number; all: number }
    }>('/xyb/state', 120000),
  /** 校友邦：周志列表（wait/pass/return/all），不含正文 */
  xybBlogs: (status: 'wait' | 'pass' | 'return' | 'all' = 'wait', limit = 200) =>
    get<{
      ok?: boolean
      error?: string
      term?: { year: string; term: string } | null
      status?: string
      counts?: { wait: number; pass: number; back: number; all: number }
      students?: Array<{
        name: string
        sid: string
        plan: string
        mode: string
        need: number
        submit: number
        pass: number
        back: number
        wait: number
      }>
    }>(`/xyb/blogs?status=${status}&limit=${limit}`, 180000),
  /** 校友邦：单个学生某篇周志正文 */
  xybBlog: (sid: string, week = '') =>
    get<{
      ok?: boolean
      error?: string
      detail?: {
        header: string
        weeks: Array<{ week: string; active: boolean }>
        title: string
        status: string
        metas: string[]
        body: string
        review: string
      }
    }>(`/xyb/blog?sid=${encodeURIComponent(sid)}&week=${encodeURIComponent(week)}`, 150000),
  /** 校友邦：待批阅周志（含正文） */
  xybPending: (max = 10) =>
    get<{
      ok?: boolean
      error?: string
      tabs?: string[]
      count?: number
      items?: Array<{
        sid: string
        name: string
        title: string
        head: string
        metas: string
        body: string
        weeks: string[]
      }>
    }>(`/xyb/pending?max=${max}`, 300000),
  /** 校友邦：写回批阅（后端会先校验姓名与学号一致，再提交并回读核验） */
  xybApprove: (body: { sid: string; score: number; comment: string; name?: string; title?: string; source?: string }) =>
    post<{ ok?: boolean; sid?: string; name?: string; mode?: string; verified?: boolean; message?: string; error?: string }>(
      '/xyb/approve',
      body,
      300000
    ),
  /** 本地批阅记录（分页 + 关键字/结果/时间筛选） */
  xybReviews: (p: { limit?: number; offset?: number; sid?: string; kw?: string; ok?: 'ok' | 'fail' | ''; days?: number } = {}) => {
    const q = new URLSearchParams()
    q.set('limit', String(p.limit ?? 40))
    q.set('offset', String(p.offset ?? 0))
    if (p.sid) q.set('sid', p.sid)
    if (p.kw) q.set('kw', p.kw)
    if (p.ok) q.set('ok', p.ok)
    if (p.days) q.set('days', String(p.days))
    return get<{
      total: number
      items: Array<{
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
      }>
    }>(`/xyb/reviews?${q.toString()}`, 30000)
  },
  /** 按学生汇总的本地批阅情况（纯本地库，秒回） */
  xybProgress: () =>
    get<{
      items: Array<{
        sid: string
        name: string
        reviewed: number
        okCount: number
        failCount: number
        avgScore: number | null
        lastAt: string
      }>
    }>('/xyb/progress', 15000),
  /** 批语草稿 */
  xybDrafts: () =>
    get<{
      items: Array<{ sid: string; title: string; name: string; score: number | null; comment: string; author: string; updatedAt: string }>
    }>('/xyb/drafts', 15000),
  xybDraftSave: (body: { sid: string; title: string; name?: string; score?: number | null; comment: string }) =>
    post<{ ok: boolean }>('/xyb/drafts', body, 15000),
  /** 批量写回（逐篇串行，含姓名校验与回读核验） */
  xybApproveBatch: (items: Array<{ sid: string; score: number; comment: string; name?: string; title?: string; source?: string }>) =>
    post<{
      ok: boolean
      done: number
      total: number
      results: Array<{ sid: string; name: string; ok: boolean; verified: boolean; error: string }>
    }>('/xyb/approve-batch', { items, stopOnError: false }, 600000),
  /** 批阅状态（自动批阅已停用，由本地记录推导） */
  xybScheduler: () =>
    get<{
      plan: string
      auto?: boolean
      autoNote?: string
      lastRun: string
      lastOk: boolean | null
      lastCount: number
      lastName?: string
      lastSource?: string
      lastSync?: string
      lastSyncNote?: string
      note?: string
      updatedAt?: string
    }>('/xyb/scheduler', 15000),
  /** 周志本地镜像概览（纯 SQLite，毫秒级） */
  xybMirror: () =>
    get<{
      dataAt: string
      running: boolean
      plan: { startDate: string; weeks: number; elapsedWeeks: number; source: string }
      lastReview: { at: string; name: string; ok: boolean; count: number; source: string } | null
      counts: {
        wait: number
        pass: number
        back: number
        all: number
        mirrored: number
        due: number
        dueDone: number
        missing: number
      }
      sync: { id: number; status: string; message: string; done: number; total: number; startedAt: string; finishedAt: string } | null
      students: Array<{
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
      }>
    }>('/xyb/mirror', 20000),
  /** 本期缺交名单（应交/已交/缺交/最后提交） */
  xybMissing: () =>
    get<{
      plan: { startDate: string; weeks: number; elapsedWeeks: number; source: string }
      total: number
      people: number
      items: Array<{ sid: string; name: string; due: number; submit: number; miss: number; last: string; lastStatus: string }>
    }>('/xyb/missing', 20000),
  /** 镜像里的周志正文（含本地评语与分数） */
  xybMirrorBlogs: (sid = '') =>
    get<{
      total: number
      items: Array<{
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
        fetchedAt: string
      }>
    }>(`/xyb/mirror/blogs${sid ? `?sid=${encodeURIComponent(sid)}` : ''}`, 20000),
  /** 触发一次后台镜像同步（限速抓取，可只同步一个学生） */
  xybSync: (sid = '', students = 50, maxWeeks = 45) => {
    const q = new URLSearchParams({ students: String(students), max_weeks: String(maxWeeks) })
    if (sid) q.set('sid', sid)
    return post<{ ok: boolean; syncId: number; kind: string }>(`/xyb/sync?${q.toString()}`, {}, 30000)
  },
  xybSyncStatus: () =>
    get<{ running: boolean; latest: { status: string; message: string; done: number; total: number } | null }>(
      '/xyb/sync',
      15000
    ),
  profession: () =>
    get<{ quality: { items: QualityItem[]; done: number; total: number }; prep: { items: PrepRow[] } }>(
      '/profession'
    ),
  /** 成绩预警邮件：今日待发名单（dry run，不发信） */
  notifyPreview: (cls = '') => get<{
    ok: boolean
    queue: number
    checked: number
    ready: boolean
    smtpUser: string
    hour: string
    dedupeDays: number
    skipped: { noEmail: number; recent: number; noAlert: number }
    items: Array<{
      sid: string; name: string; className: string; email: string; total: number | null
      subject: string
      alerts: Array<{ code: string; label: string; hint: string }>
      body: string
    }>
  }>(`/notify/preview?cls=${encodeURIComponent(cls)}`, 20000),
  /** 成绩预警邮件：邮箱覆盖率 */
  notifyContacts: () => get<{
    ok: boolean
    ready: boolean
    smtpUser: string
    hour: string
    total: number
    withEmail: number
    missing: number
    classes: Array<{ cls: string; total: number; have: number }>
  }>('/notify/contacts', 15000),
  /** 课时核算：全学期场次（已去重）+ 人数分档折算，支持按月份看 */
  hours: () => get<{
    ok: boolean
    source: string
    updatedAt: string
    termStart: string
    months: Array<{ k: string; label: string; sessions: number; hours: number }>
    rows: Array<{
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
    }>
    totals: { classes: number; sessions: number; hours: number; theory: number; students: number }
  }>('/hours', 20000),
  /** 学生端账号台账：谁还没开通、谁还在用初始密码、谁已改密 */
  studentAccounts: (cls = '') => get<{
    ok: boolean
    accounts: StudentAccountRow[]
    stats: { total: number; none: number; init: number; changed: number }
  }>(`/student/accounts?cls=${encodeURIComponent(cls)}`, 15000),
  /** 批量开通初始密码：只处理还没有账号的学生 */
  studentAccountsInit: (cls = '') =>
    post<{ ok: boolean; created: number; initPwd: string; stats: { total: number; none: number; init: number; changed: number } }>(
      '/student/accounts/init', { cls }, 30000),
  /** 教师重置某学生密码为初始密码 */
  studentAccountReset: (sid: string) =>
    post<{ ok: boolean; error?: string; initPwd?: string }>('/student/accounts/reset', { sid }, 15000),
  /** 触发一次采集：读学习通 → 写本地库 → 写飞书（后端进程执行，非页面直连学习通） */
  collect: async (cmd: 'attendance' | 'lessons' | 'sessions' | 'scores' | 'full' = 'attendance') => {
    const res = await fetch(`${BASE}/admin/collect?cmd=${cmd}`, {
      method: 'POST',
      headers: { 'X-Ingest-Token': 'local-workbench' }
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return (await res.json()) as { ok?: boolean; command?: string; lines?: string[] }
  },
  /** 教师登录：账号密码换取 12 小时 token */
  teacherLogin: async (username: string, password: string) => {
    const res = await fetch(`${BASE}/teacher/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    })
    return (await res.json()) as { ok: boolean; token?: string; username?: string; name?: string; mustChange?: boolean; error?: string }
  },
  teacherMe: () => get<{ ok: boolean; username: string; name: string; mustChange: boolean }>('/teacher/me', 10000),
  teacherChangePwd: (password: string) =>
    post<{ ok: boolean; token?: string; mustChange?: boolean; error?: string }>('/teacher/change-password', { password }, 15000)
}

/** 后端四个系统状态 → 顶栏小灯 */
export function toConnections(payload: HealthPayload): Connection[] {
  const tone = (l: string): Connection['tone'] => (l === 'ok' ? 'ok' : l === 'warn' ? 'warn' : 'bad')
  return payload.items.map(i => ({ name: i.system, tone: tone(i.level), text: i.detail }))
}


