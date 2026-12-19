/**
 * 过程性成绩等级判定（纯函数）
 */

export type GradeLevel = 'A' | 'B' | 'C' | 'D'

export function percentOf(score: number, total: number): number {
  if (total <= 0) return 0
  return Math.round((score / total) * 1000) / 10
}

export function levelOf(score: number, total: number): GradeLevel {
  const p = percentOf(score, total)
  if (p >= 85) return 'A'
  if (p >= 70) return 'B'
  if (p >= 60) return 'C'
  return 'D'
}

export function levelTone(level: GradeLevel): 'b-ok' | 'b-info' | 'b-warn' | 'b-bad' {
  return ({ A: 'b-ok', B: 'b-info', C: 'b-warn', D: 'b-bad' } as const)[level]
}
