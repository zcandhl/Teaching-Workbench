/**
 * 页面状态仓库。
 * 启动时 load()：并行拉后端 → 任一失败就保留本地模拟数据，并在页头标注"离线/模拟"。
 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  CONNECTIONS,
  LESSONS,
  META,
  PREP,
  QUALITY,
  REPORTS,
  SCORE_ROWS,
  SESSIONS,
  TODOS,
  type Connection,
  type Lesson,
  type PrepRow,
  type QualityItem,
  type ScoreRow,
  type Session,
  type Todo,
  type WeeklyReport
} from '@/mocks'
import { api, currentCourse as savedCourseId, setCourse, toConnections, type CourseItem, type Source } from '@/adapters/api'
import { groupLeaves, summarize } from '@/domain/attendance'
import { buildReportPhrase } from '@/domain/phrase'

export const useWorkbench = defineStore('workbench', () => {
  /** 本地当前时刻，格式与后端一致（MM-DD HH:MM:SS） */
  function nowClock(): string {
    const d = new Date()
    const p = (n: number) => String(n).padStart(2, '0')
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
  }

  const meta = ref(META)
  const connections = ref<Connection[]>(CONNECTIONS)
  const lessons = ref<Lesson[]>(LESSONS)
  /** 待办里的成绩项跟着飞书真实行走，其余仍是示例 */
  const todos = computed<Todo[]>(() => {
    if (!scoreNote.value || !scoreRows.value.length) return TODOS
    const t17 = scoreTasks.value.find(t => t.label === '任务十七')
    const missing17 = t17
      ? scoreRows.value.filter(r => (r.scores?.[t17.key] ?? null) === null).length
      : 0
    return TODOS.map((t, i) =>
      i === 1
        ? { ...t, text: `过程性成绩 · 任务十七 尚有 ${missing17} 人未录`,
            note: `${scoreClass.value || '计网25级01班'} · 来自飞书实操成绩表` }
        : t
    )
  })
  const sessions = ref<Session[]>(SESSIONS)
  const currentSessionId = ref('S1')
  const scoreRows = ref<ScoreRow[]>(SCORE_ROWS)
  /** 飞书表里真实存在的班级；空数组表示还在用演示数据 */
  const scoreClasses = ref<string[]>([])
  const scoreNote = ref('')
  /** 当前成绩页正在看的班级 */
  const scoreClass = ref('')
  /** 表格里真实的项目列（列名与飞书字段一致） */
  const scoreTasks = ref<Array<{ key: string; label: string }>>([])
  const reports = ref<WeeklyReport[]>(REPORTS)
  /** 最近一次数据取回时间（后端返回的取数时间，不是前端点击时间），顶栏显示 */
  const dataAt = ref('')
  /** 当前场次明细取自什么时候（本地库/缓存/实时各有各的时间） */
  const detailAt = ref('')
  /** 成绩取回时间 */
  const scoreAt = ref('')
  const currentReportId = ref('R1')
  const quality = ref<QualityItem[]>(QUALITY)
  const prep = ref<PrepRow[]>(PREP)

  /** 课程注册表（一门课一个 base）：顶栏三级下拉与课程管理都用它 */
  const courses = ref<CourseItem[]>([])
  const courseId = ref('')
  /** 课程切换计数：各页面 watch 它重新拉本页数据，实现"不刷新页面只换内容" */
  const courseVersion = ref(0)
  const currentCourse = computed<CourseItem | undefined>(
    () => courses.value.find(c => c.id === courseId.value) ?? courses.value[0]
  )
  const courseClasses = computed(() => currentCourse.value?.classes ?? [])
  const termName = computed(() => currentCourse.value?.term_name || '2026—2027 上')

  async function loadCourses() {
    try {
      const d = await api.courses()
      courses.value = d.items
      // 以浏览器里记住的课程为准：后端 current 在没带 course 参数时会回默认课程，
      // 直接用它会把用户选好的课程又刷回「路由交换技术」。
      const saved = savedCourseId()
      const hit = saved && d.items.some(c => c.id === saved) ? saved : ''
      courseId.value = hit || d.current || d.default
      if (courseId.value && courseId.value !== saved) setCourse(courseId.value)
    } catch {
      /* 课程表读不到不影响其余数据 */
    }
  }

  /** 切课程：只重载内容，不整页刷新（导航与滚动位置都保持） */
  async function selectCourse(id: string) {
    if (!id || id === courseId.value) return
    setCourse(id)
    courseId.value = id
    courseVersion.value++
    // 先把上一门课的数据清掉，避免旧班级/旧场次短暂串显
    scoreClass.value = ''
    scoreRows.value = []
    scoreTasks.value = []
    scoreClasses.value = []
    sessions.value = []
    currentSessionId.value = ''
    detailError.value = ''
    await load()
  }

  /** 顶栏切班级：只影响成绩页当前班级 */
  function selectClass(cls: string) {
    if (!cls) return
    scoreClass.value = cls
    void loadScores(cls)
  }

  /** 数据来源与降级说明，页面角标据此显示，不冒充实时 */
  const dataSource = ref<Source>('mock')
  const dataNote = ref('本地模拟数据（后端未连接）')
  const loading = ref(false)
  const online = computed(() => dataSource.value !== 'mock')

  /** 指标只算真数据：课时来自真实课表，出勤率来自已拉到的班次；周报未接入就显示未接入 */
  const metrics = computed(() => {
    const done = quality.value.filter(q => q.state === 'done').length
    const periods = lessons.value.reduce((acc, l) => {
      const m = l.period.match(/(\d+)-(\d+)/)
      return acc + (m ? Number(m[2]) - Number(m[1]) + 1 : 1)
    }, 0)
    const withDetail = sessions.value.filter(s => s.detail?.length)
    const rate = withDetail.length
      ? (withDetail.reduce((a, s) => a + summarize(s.detail!).rate, 0) / withDetail.length).toFixed(1)
      : '—'
    return [
      { key: '今日课时', value: String(periods), unit: '节' },
      { key: '近期出勤率', value: rate, unit: withDetail.length ? '%' : '' },
      { key: '待批周报', value: '—', unit: '校友邦未接' },
      { key: '自查进度', value: `${done}/${quality.value.length}`, unit: '演示' }
    ]
  })

  const currentSession = computed<Session>(
    () => sessions.value.find(s => s.id === currentSessionId.value) ?? sessions.value[0]
  )

  const currentDetail = computed(() => currentSession.value?.detail ?? [])

  const summary = computed(() => summarize(currentDetail.value))

  const reportPhrase = computed(() => {
    // 名单还没到手时不要拼话术：否则会生成「应到0人，实到0人，无缺席」这种看着像真数据的空话术
    if (!currentDetail.value.length) return ''
    return buildReportPhrase({
      className: currentSession.value?.className ?? '计网25级60班',
      session: currentSession.value?.session ?? '3-4节',
      course: currentSession.value?.course ?? '路由交换技术',
      expected: summary.value.expected,
      present: summary.value.present,
      leaves: groupLeaves(currentDetail.value),
      absentees: currentDetail.value.filter(r => r.status === 'absent').map(r => r.name)
    })
  })

  const reportCounts = computed(() => {
    const leave = summary.value.leave
    return { leave, absent: summary.value.absent, late: summary.value.late }
  })

  /** 切换签到任务时才拉明细，避免一次扫十天所有名单 */
  const detailError = ref('')
  const detailBusy = ref(false)
  async function selectSession(id: string) {
    currentSessionId.value = id
    const s = sessions.value.find(x => x.id === id)
    if (!s || s.detail) return
    detailError.value = ''
    detailBusy.value = true
    let d: Awaited<ReturnType<typeof api.attendance>> | null = null
    try {
      // 飞书接口偶发超时/登录态刷新，最多重试 3 次再报错，避免一次波动就整片空白
      for (let i = 0; i < 3 && !d; i++) {
        try {
          d = await api.attendance(id)
        } catch {
          if (i < 2) await new Promise(r => setTimeout(r, 800 * (i + 1)))
        }
      }
    } finally {
      detailBusy.value = false
    }
    if (d) {
      sessions.value = sessions.value.map(x => (x.id === id ? { ...x, detail: d!.records } : x))
      detailAt.value = `${d.fetchedAt || nowClock()} · ${d.source === 'db' ? '本地库' : d.source === 'snapshot' ? '缓存' : '飞书实时'}`
      if (d.session?.session) {
        sessions.value = sessions.value.map(x =>
          x.id === id ? { ...x, session: d!.session.session, className: d!.session.className ?? x.className } : x
        )
      }
    } else {
      detailError.value = '该场次明细读取失败：飞书连续 3 次未返回，可能是登录态过期或网络波动，请点「刷新」重试'
    }
  }

  /** 切班级时才请求成绩，避免一次拉满 141 条再筛 */
  async function loadScores(cls?: string) {
    try {
      const d = await api.scores(cls)
      scoreRows.value = d.rows
      scoreClasses.value = d.classes ?? []
      scoreClass.value = d.class
      scoreTasks.value = d.tasks ?? []
      scoreNote.value = d.note ?? ''
      scoreAt.value = d.updatedAt || nowClock()
    } catch {
      scoreNote.value = '成绩读取失败，保留上一次数据'
    }
  }

  /** 并行拉取；单项失败只影响该项，其余照常更新 */
  async function load() {
    loading.value = true
    const [h, l, s, r, p] = await Promise.allSettled([
      api.health(),
      api.lessons(),
      api.sessions(),
      api.reports(),
      api.profession()
    ])
    // 日期与教学周以服务端为准（本地 mock 只是兜底）
    const m = await Promise.allSettled([api.meta()])
    await loadCourses()
    await loadScores()
    // 课程切换后若当前班级不在本课程名单里（如专周只开 02/60 班），自动落到本课第一个班
    if (courseClasses.value.length && !courseClasses.value.includes(scoreClass.value)) {
      scoreClass.value = courseClasses.value[0]
      await loadScores(scoreClass.value)
    }

    if (m[0].status === 'fulfilled' && m[0].value?.dateText) meta.value = m[0].value

    if (h.status === 'fulfilled') connections.value = toConnections(h.value)

    if (l.status === 'fulfilled') {
      lessons.value = l.value.items.map(i => ({ ...i, remainText: i.remainText ?? i.note }))
      dataSource.value = l.value.source
      dataNote.value =
        l.value.source === 'chaoxing'
          ? `学习通实时 · ${l.value.updatedAt}`
          : l.value.source === 'db'
            ? `本地库 · ${l.value.updatedAt}`
            : l.value.source === 'snapshot'
              ? `缓存版本 · ${l.value.updatedAt}（${l.value.note}）`
              : `兜底数据 · ${l.value.note}`
    }

    if (r.status === 'fulfilled') reports.value = r.value.items
    if (p.status === 'fulfilled') {
      quality.value = p.value.quality.items
      prep.value = p.value.prep.items
    }
    if (s.status === 'fulfilled') {
      if (s.value.source === 'db' && dataSource.value === 'mock') dataSource.value = 'db'
      dataAt.value = s.value.updatedAt || nowClock()
      sessions.value = s.value.items.map(x => ({
        ...x,
        className: x.className ?? (x as unknown as { class?: string }).class,
        session: x.session || '本节课',
        course: x.course ?? '路由交换技术'
      }))
      const first = sessions.value[0]
      if (first) {
        currentSessionId.value = first.id
        // 今天最多两三场，顺手把明细也拉回来，今日卡片才能显示真实实到人数
        const now = new Date()
        const todayKey = `${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
        const todaySessions = sessions.value.filter(s => s.date === todayKey).slice(0, 3)
        const targets = todaySessions.length ? todaySessions : [first]
        for (const s of targets) {
          try {
            const d = await api.attendance(s.id)
            sessions.value = sessions.value.map(x =>
              x.id === s.id
                ? { ...x, detail: d.records, session: d.session?.session || x.session }
                : x
            )
          } catch {
            /* 单场失败不影响其他场次 */
          }
        }
        const presentByClass: Record<string, number> = {}
        for (const s of sessions.value) {
          if (s.detail?.length && s.className) {
            presentByClass[s.className] = summarize(s.detail).present
          }
        }
        lessons.value = lessons.value.map(l =>
          presentByClass[l.className] !== undefined
            ? { ...l, present: presentByClass[l.className] }
            : l
        )
      }
    }

    loading.value = false
  }

  /** 手动刷新：先让后端把飞书同步进本地库（一次同步四块），再只读本地库渲染 */
  const refreshing = ref<'sessions' | 'detail' | 'scores' | ''>('')

  async function syncThenNote(): Promise<string> {
    try {
      const s = await api.syncRun()
      if (!s.ok) return s.note ? `飞书同步未完全成功：${s.note}` : '飞书同步未成功'
      return ''
    } catch {
      return '飞书同步失败（可能是令牌过期），已显示本地镜像'
    }
  }

  async function refreshSessions() {
    refreshing.value = 'sessions'
    detailError.value = ''
    try {
      const warn = await syncThenNote()
      const d = await api.sessions(false)
      sessions.value = d.items.map(x => ({
        ...x,
        className: x.className ?? (x as unknown as { class?: string }).class,
        session: x.session || '本节课',
        course: x.course ?? '路由交换技术'
      }))
      if (!currentSessionId.value && sessions.value[0]) currentSessionId.value = sessions.value[0].id
      dataAt.value = d.updatedAt || nowClock()
      if (warn) detailError.value = warn
    } catch {
      detailError.value = '本地库读取失败，保留当前列表'
    } finally {
      refreshing.value = ''
    }
  }

  async function refreshDetail() {
    const id = currentSessionId.value
    if (!id) return
    refreshing.value = 'detail'
    detailError.value = ''
    try {
      const warn = await syncThenNote()
      const d = await api.attendance(id, false)
      sessions.value = sessions.value.map(x =>
        x.id === id ? { ...x, detail: d.records, session: d.session?.session || x.session } : x
      )
      detailAt.value = `${d.fetchedAt || nowClock()} · 本地库`
      if (warn) detailError.value = warn
    } catch {
      detailError.value = '本地明细读取失败，保留当前明细'
    } finally {
      refreshing.value = ''
    }
  }

  async function refreshScores() {
    refreshing.value = 'scores'
    try {
      const warn = await syncThenNote()
      const d = await api.scores(scoreClass.value || undefined, false)
      scoreRows.value = d.rows
      scoreClasses.value = d.classes ?? []
      scoreClass.value = d.class
      scoreTasks.value = d.tasks ?? []
      scoreNote.value = warn || (d.note ?? '')
      scoreAt.value = d.updatedAt || nowClock()
    } catch {
      scoreNote.value = '本地成绩读取失败，保留上一次数据'
    } finally {
      refreshing.value = ''
    }
  }

  return {
    dataAt,
    detailAt,
    scoreAt,
    meta,
    metrics,
    connections,
    lessons,
    todos,
    sessions,
    currentSessionId,
    currentSession,
    currentDetail,
    summary,
    reportPhrase,
    reportCounts,
    scoreRows,
    reports,
    currentReportId,
    quality,
    prep,
    courses,
    courseId,
    courseVersion,
    currentCourse,
    courseClasses,
    termName,
    loadCourses,
    selectCourse,
    selectClass,
    dataSource,
    dataNote,
    loading,
    online,
    load,
    selectSession,
    detailError,
    detailBusy,
    scoreClasses,
    scoreClass,
    scoreNote,
    scoreTasks,
    loadScores,
    refreshing,
    refreshSessions,
    refreshDetail,
    refreshScores
  }
})



