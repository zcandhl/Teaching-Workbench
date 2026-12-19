/**
 * 课时折算（纯函数）
 * 口径：按在册人数分档，30–39 → 0.90；40–49 → 0.95；50–59 → 1.00
 */

export interface HourBand {
  label: string
  coef: number
}

const BANDS: Array<{ min: number; max: number; coef: number; label: string }> = [
  { min: 30, max: 39, coef: 0.9, label: '30–39 人' },
  { min: 40, max: 49, coef: 0.95, label: '40–49 人' },
  { min: 50, max: 59, coef: 1.0, label: '50–59 人' }
]

/**
 * 取人数对应的档位。
 * 不足 30 人暂按 0.90 兜底，超过 59 人暂按 1.00 兜底，两处口径待学校确认。
 */
export function bandOf(students: number): HourBand {
  const hit = BANDS.find(b => students >= b.min && students <= b.max)
  if (hit) return { label: hit.label, coef: hit.coef }
  return students < 30 ? { label: '不足 30 人', coef: 0.9 } : { label: '60 人以上', coef: 1.0 }
}

export interface HourRow {
  className: string
  course: string
  weekly: number
  students: number
  band: HourBand
  converted: number
  termTotal: number
}

export function computeHours(
  className: string,
  course: string,
  weekly: number,
  students: number,
  weeks = 13
): HourRow {
  const band = bandOf(students)
  const converted = Math.round(weekly * band.coef * 100) / 100
  return {
    className,
    course,
    weekly,
    students,
    band,
    converted,
    termTotal: Math.round(converted * weeks * 100) / 100
  }
}

/* ---------------- 按真实场次算课时（本月 / 上学期 / 本学期） ---------------- */

export type HourRange = 'month' | 'prev' | 'term'

/** 只需要场次里这几项，避免把整个 Session 类型拖进来 */
export interface HourSession {
  className?: string
  course?: string
  dateFull?: string
  expected?: number
}

export interface HourCalcRow extends HourRow {
  /** 区间内实际场次数（1 个大节 = 2 课时） */
  sessions: number
  /** 区间内折算课时 */
  rangeHours: number
  /** 本学期实际折算课时 */
  termActual: number
  /** 周课时 × 13 周的理论量，用于对比 */
  termTheory: number
  /** 区间文字，如 2026-11 */
  rangeLabel: string
}

const pad = (n: number) => String(n).padStart(2, '0')
const monthKey = (y: number, m: number) => `${y}-${pad(m)}`

/** 区间对应的年月集合；term 返回空集合表示全学期 */
export function rangeMonths(range: HourRange, now = new Date()): Set<string> {
  const y = now.getFullYear()
  const m = now.getMonth() + 1
  if (range === 'month') return new Set([monthKey(y, m)])
  if (range === 'prev') {
    const d = new Date(y, m - 2, 1)
    return new Set([monthKey(d.getFullYear(), d.getMonth() + 1)])
  }
  return new Set()
}

export function rangeLabelOf(range: HourRange, now = new Date()): string {
  if (range === 'term') return '本学期'
  const s = [...rangeMonths(range, now)]
  return s.length ? s[0] : '本月'
}

/** 一学期按 13 周估理论课时，与 computeHours 保持一致 */
const TERM_WEEKS = 13

export function computeHoursFromSessions(all: HourSession[], range: HourRange): HourCalcRow[] {
  const now = new Date()
  const months = rangeMonths(range, now)
  const byClass = new Map<string, HourSession[]>()
  for (const s of all) {
    if (!s.className) continue
    const list = byClass.get(s.className) ?? []
    list.push(s)
    byClass.set(s.className, list)
  }

  const rows: HourCalcRow[] = []
  for (const [className, list] of byClass) {
    const students = Math.max(...list.map(s => s.expected ?? 0), 1)
    const band = bandOf(students)
    const course = modeOf(list.map(s => s.course).filter(Boolean) as string[]) || '—'
    // 每周大节数：按自然周分组取最大值（同一周多个班多个大节取单班最大）
    const perWeek = new Map<string, number>()
    for (const s of list) {
      const d = new Date((s.dateFull ?? '1970-01-01') + 'T00:00:00')
      const monday = new Date(d)
      monday.setDate(d.getDate() - ((d.getDay() + 6) % 7))
      const key = monthKey(monday.getFullYear(), monday.getMonth() + 1) + '-' + pad(monday.getDate())
      perWeek.set(key, (perWeek.get(key) ?? 0) + 1)
    }
    const weekly = Math.max(0, ...perWeek.values()) * 2

    const inRange = months.size
      ? list.filter(s => months.has((s.dateFull ?? '').slice(0, 7)))
      : list
    const sessions = inRange.length
    const termSessions = list.length
    const round = (v: number) => Math.round(v * 100) / 100

    rows.push({
      className,
      course,
      weekly,
      students,
      band,
      converted: round(weekly * band.coef),
      termTotal: round(termSessions * 2 * band.coef),
      sessions,
      rangeHours: round(sessions * 2 * band.coef),
      termActual: round(termSessions * 2 * band.coef),
      termTheory: round(weekly * TERM_WEEKS * band.coef),
      rangeLabel: rangeLabelOf(range, now)
    })
  }
  return rows.sort((a, b) => b.rangeHours - a.rangeHours)
}

function modeOf(list: string[]): string {
  const count = new Map<string, number>()
  for (const v of list) count.set(v, (count.get(v) ?? 0) + 1)
  let best = ''
  let n = 0
  for (const [k, v] of count) if (v > n) { best = k; n = v }
  return best
}
