/**
 * 考勤领域逻辑（纯函数，不参与任何网络与存储）
 */

export type AttendStatus = 'signed' | 'late' | 'leave' | 'absent' | 'exempt' | 'dropped'

export interface AttendanceRecord {
  id: string
  name: string
  status: AttendStatus
  /** 学习通请假状态码：7 事假 / 8 病假 / 12 其他 */
  leaveCode?: 7 | 8 | 12
  signedAt?: string
  source?: 'chaoxing' | 'lark' | 'manual'
  note?: string
}

/** 状态码以真实名单为准：韩军、周希红等 status=8 都是事假 */
export const LEAVE_LABEL: Record<7 | 8 | 12, string> = {
  7: '病假',
  8: '事假',
  12: '公假'
}

export const STATUS_LABEL: Record<AttendStatus, string> = {
  signed: '已签',
  late: '迟到',
  leave: '请假',
  absent: '旷课',
  exempt: '免修',
  dropped: '退学'
}

export interface AttendanceSummary {
  expected: number
  present: number
  late: number
  leave: number
  absent: number
  rate: number
}

/** 出勤率 = (已签 + 迟到 + 公假) / 应到；病假、事假、旷课算未到。公假按正常到课计 */
export function summarize(records: AttendanceRecord[]): AttendanceSummary {
  const counted = records.filter(r => r.status !== 'dropped')
  const expected = counted.length
  const signed = counted.filter(r => r.status === 'signed').length
  const late = counted.filter(r => r.status === 'late').length
  const pub = counted.filter(r => r.status === 'leave' && r.leaveCode === 12).length
  const leave = counted.filter(r => r.status === 'leave' && r.leaveCode !== 12).length
  const absent = counted.filter(r => r.status === 'absent').length
  const present = signed + late + pub
  const rate = expected === 0 ? 0 : Math.round((present / expected) * 1000) / 10
  return { expected, present, late, leave, absent, rate }
}

/** 请假学生按类型归并，用于汇报话术 */
export function groupLeaves(records: AttendanceRecord[]) {
  const map = new Map<7 | 8 | 12, string[]>()
  records.forEach(r => {
    if (r.status !== 'leave' || !r.leaveCode) return
    const list = map.get(r.leaveCode) ?? []
    list.push(r.name)
    map.set(r.leaveCode, list)
  })
  return Array.from(map.entries()).map(([code, names]) => ({
    type: LEAVE_LABEL[code],
    names,
    count: names.length
  }))
}
