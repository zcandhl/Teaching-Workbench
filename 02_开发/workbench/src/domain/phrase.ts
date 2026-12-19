/**
 * 出勤汇报话术拼装（纯函数）
 * 已定稿模板：{班级}，{节次}，《{课程}》，应到{N}人，实到{M}人{请假段}。
 *
 * 变体规则：
 * 1. 全勤（无请假、无旷课）→ 收尾「无缺席」
 * 2. 多类型请假按类型分列，顿号连接姓名
 * 3. 出现旷课 → 追加「旷课X人（姓名）」
 * 4. 迟到不写进汇报，只在明细里体现
 */

export interface LeaveGroup {
  type: string
  names: string[]
}

export interface PhraseInput {
  className: string
  /** 节次，如「5-6节」 */
  session: string
  course: string
  expected: number
  present: number
  leaves?: LeaveGroup[]
  absentees?: string[]
}

function nameList(names: string[]): string {
  return names.join('、')
}

export function buildReportPhrase(input: PhraseInput): string {
  const { className, session, course, expected, present } = input
  const leaves = (input.leaves ?? []).filter(l => l.names.length > 0)
  const absentees = input.absentees ?? []

  const segments: string[] = []

  leaves.forEach(l => {
    segments.push(`${l.type}${l.names.length}人（${nameList(l.names)}）`)
  })

  if (absentees.length > 0) {
    segments.push(`旷课${absentees.length}人（${nameList(absentees)}）`)
  }

  const tail = segments.length > 0 ? `，${segments.join('，')}` : '，无缺席'

  return `${className}，${session}，《${course}》，应到${expected}人，实到${present}人${tail}。`
}
