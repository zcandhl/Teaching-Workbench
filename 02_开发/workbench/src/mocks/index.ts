/**
 * P2 阶段的模拟数据。
 * 结构与后端 /api/v1 的返回体保持一致，接入真实接口时只替换数据源，不改视图。
 */

import type { AttendanceRecord } from '@/domain/attendance'

export interface Lesson {
  id: string
  start: string
  end: string
  period: string
  className: string
  course: string
  room: string
  expected: number
  present: number
  state: 'running' | 'idle' | 'done' | 'failed'
  remainText?: string
  /** 后端给的补充说明，如"14:30 上课 · 签到 14:00 开启" */
  note?: string
  signStart: string
}

export interface Todo {
  level: 'h' | 'm' | 'l'
  text: string
  note: string
  action: string
}

export interface Connection {
  name: string
  tone: 'ok' | 'warn' | 'bad'
  text: string
}

export const META = {
  dateText: '2026 年 11 月 27 日 · 星期五',
  week: '第 13 教学周',
  title: '下午还有 2 堂课',
  subtitle: '下一节 14:30 开始，签到 14:00 开启 · 西208 + 计算机基础实训室三'
}

export const CONNECTIONS: Connection[] = [
  { name: '学习通', tone: 'ok', text: '已连接（12 分钟前校验）' },
  { name: '飞书表格', tone: 'ok', text: '已同步' },
  { name: '校友邦', tone: 'bad', text: '未登录' },
  { name: '课前提醒', tone: 'warn', text: '已开启' }
]

export const METRICS = [
  { key: '今日课时', value: '4', unit: '课时' },
  { key: '本周出勤率', value: '94.2', unit: '%' },
  { key: '待批周报', value: '—', unit: '校友邦' },
  { key: '自查进度', value: '11/16', unit: '' }
]

export const LESSONS: Lesson[] = [
  {
    id: 'L-20261127-56-60',
    start: '14:30',
    end: '15:15',
    period: '5-6 节 · 100 分钟',
    className: '计网25级60班',
    course: '路由交换技术',
    room: '西208 + 计算机基础实训室三',
    expected: 38,
    present: 37,
    state: 'running',
    remainText: '签到中 · 剩 18 分钟',
    signStart: '14:00'
  },
  {
    id: 'L-20261127-78-01',
    start: '16:40',
    end: '17:25',
    period: '7-8 节 · 100 分钟',
    className: '计应25级01班',
    course: '路由交换技术',
    room: '西101 + UI/UE 设计实训室',
    expected: 42,
    present: 0,
    state: 'idle',
    signStart: '16:10'
  }
]

export const TODOS: Todo[] = [
  {
    level: 'm',
    text: '过程性成绩 · 任务十七 尚有 8 人未录',
    note: '计网25级01班 · 截止本周五',
    action: '去登记'
  },
  {
    level: 'm',
    text: '专业质量监测自查材料 11-30 截止',
    note: '缺教师企业实践证明 2 份',
    action: '查进度'
  },
  {
    level: 'l',
    text: '第 14 周《华为堆叠与 mlog 结合配置》缺实验拓扑',
    note: '课件、讲稿已就绪',
    action: '去生成'
  }
]

const NAMES = [
  '示例学生01', '示例学生02', '示例学生03', '示例学生04', '示例学生05', '示例学生06', '示例学生07', '示例学生08',
  '示例学生09', '示例学生10', '示例学生11', '示例学生12', '示例学生13', '示例学生14', '示例学生15', '示例学生16',
  '示例学生17', '示例学生18', '示例学生19', '示例学生20', '示例学生21', '示例学生22', '示例学生23', '示例学生24',
  '示例学生25', '示例学生26', '示例学生27', '示例学生28', '示例学生29', '示例学生30', '示例学生31', '示例学生32',
  '示例学生33', '示例学生34', '示例学生35', '示例学生36', '示例学生37', '示例学生38'
]

/** 今日 3-4 节：37 人到、1 人事假（示例学生03），与真实汇报样例一致 */
export function buildTodayDetail(): AttendanceRecord[] {
  const records: AttendanceRecord[] = NAMES.map((name, i) => ({
    id: `25030601${String(i + 10).padStart(2, '0')}`,
    name,
    status: 'signed' as const,
    signedAt: i % 9 === 0 ? '09:32' : `09:${String(33 + (i % 20)).padStart(2, '0')}`,
    source: 'chaoxing' as const
  }))
  const idx = records.findIndex(r => r.name === '示例学生03')
  if (idx >= 0) {
    records[idx] = {
      ...records[idx],
      status: 'leave',
      leaveCode: 7,
      signedAt: undefined,
      source: 'manual',
      note: '事假 · 状态码 7'
    }
  }
  return records
}

export interface Session {
  id: string
  label: string
  sub: string
  state: 'running' | 'done' | 'failed'
  detail?: AttendanceRecord[]
  /** 后端会带上这三项，用于拼出勤汇报话术；没有则按页面默认值兜底 */
  className?: string
  session?: string
  course?: string
  /** 形如 11-27，用来判断是不是今天的场次 */
  date?: string
  time?: string
  /** 完整日期，用于课时核算按月归集 */
  dateFull?: string
  /** 应到/实到/异常人数，来自飞书场次表 */
  expected?: number
  present?: number
  abnormal?: number
  rate?: number
}

export const SESSIONS: Session[] = [
  {
    id: 'S1',
    label: '11-27 · 3-4 节 · 西208',
    sub: '09:30 发起 · 已签 37 / 38',
    state: 'running',
    className: '计网25级60班',
    session: '3-4节',
    course: '路由交换技术',
    detail: buildTodayDetail()
  },
  { id: 'S2', label: '11-26 · 5-6 节 · 西208', sub: '已签 36 / 38 · 迟到 2', state: 'done' },
  { id: 'S3', label: '11-25 · 5-6 节 · 西208', sub: '已签 35 / 38 · 请假 3', state: 'done' },
  { id: 'S4', label: '11-24 · 5-6 节 · 西208', sub: '登录态失效，未创建', state: 'failed' }
]

export interface ScoreRow {
  id: string
  name: string
  /** 与「实操成绩表」列名一一对应；列由后端按表字段返回 */
  scores?: Record<string, number | null>
  className?: string
  /** 已得分（12 项累计） */
  earned?: number | null
  /** 总成绩（已录项均分，0-100） */
  avg?: number | null
  recorded?: number | null
  missing?: number | null
  level?: 'A' | 'B' | 'C' | 'D'
  /** 演示数据用的四个字段，真实数据走 scores */
  t8?: number | null
  t10?: number | null
  t17?: number | null
  t20?: number | null
}

export const SCORE_ROWS: ScoreRow[] = [
  { id: '2503010112', name: '示例学生01', t8: 92, t10: 88, t17: null, t20: null },
  { id: '2503010113', name: '示例学生02', t8: 85, t10: 90, t17: null, t20: null },
  { id: '2503010114', name: '示例学生03', t8: 76, t10: 68, t17: null, t20: null },
  { id: '2503010116', name: '示例学生05', t8: 58, t10: 62, t17: null, t20: null },
  { id: '2503010117', name: '示例学生04', t8: 88, t10: 84, t17: null, t20: null },
  { id: '2503010118', name: '示例学生06', t8: 90, t10: null, t17: null, t20: null },
  { id: '2503010119', name: '示例学生07', t8: 79, t10: 83, t17: null, t20: null }
]

export const TASKS = [
  { key: 't8', label: '任务八' },
  { key: 't10', label: '任务十' },
  { key: 't17', label: '任务十七' },
  { key: 't20', label: '任务二十' }
] as const

export interface WeeklyReport {
  id: string
  name: string
  company: string
  week: string
  submittedAt: string
  words: number
  flag?: { text: string; tone: 'b-ok' | 'b-warn' | 'b-bad' | 'b-info' }
  sections: Array<{ title: string; body: string }>
  score: number
}

export const REPORTS: WeeklyReport[] = []

export interface QualityItem {
  item: string
  value: number
  state: 'done' | 'doing' | 'todo'
  gap: string
}

export const QUALITY: QualityItem[] = [
  { item: '专业定位与人才培养方案', value: 10, state: 'done', gap: '—' },
  { item: '师资队伍与双师比例', value: 15, state: 'doing', gap: '缺 2 份企业实践证明' },
  { item: '课程体系与课程标准', value: 20, state: 'doing', gap: '缺 3 门课程标准' },
  { item: '实训条件与基地建设', value: 20, state: 'done', gap: '—' },
  { item: '教学质量与学生发展', value: 20, state: 'todo', gap: '需导出成绩与就业数据' },
  { item: '社会服务与产教融合', value: 15, state: 'todo', gap: '需合作协议扫描件' }
]

export interface PrepRow {
  week: string
  topic: string
  slides: 'have' | 'doing' | 'miss'
  script: 'have' | 'doing' | 'miss'
  topology: 'have' | 'doing' | 'miss'
  exercises: 'have' | 'doing' | 'miss'
}

export const PREP: PrepRow[] = [
  { week: '第 13 周', topic: 'MSTP 协议原理与配置', slides: 'have', script: 'have', topology: 'doing', exercises: 'have' },
  { week: '第 14 周', topic: '华为堆叠与 mlog 结合配置', slides: 'doing', script: 'miss', topology: 'miss', exercises: 'miss' },
  { week: '第 15 周', topic: '最长匹配原则与路由选路', slides: 'miss', script: 'miss', topology: 'miss', exercises: 'miss' }
]

