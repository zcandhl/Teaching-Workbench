/**
 * 周报批语规则校验（纯函数）
 * 口径：160–220 字；必须落到具体事实；结尾固定「加油！在外实习注意安全哦！」
 */

export const COMMENT_TAIL = '加油！在外实习注意安全哦！'
export const COMMENT_MIN = 160
export const COMMENT_MAX = 220

export interface CommentCheck {
  length: number
  inRange: boolean
  hasTail: boolean
  ok: boolean
  hints: string[]
}

export function checkComment(text: string): CommentCheck {
  const trimmed = text.trim()
  const length = trimmed.replace(/\s/g, '').length
  const hasTail = trimmed.endsWith(COMMENT_TAIL)
  const hints: string[] = []

  if (!hasTail) hints.push(`结尾需加上「${COMMENT_TAIL}」`)
  if (length < COMMENT_MIN) hints.push(`还差 ${COMMENT_MIN - length} 字到下限`)
  if (length > COMMENT_MAX) hints.push(`超出 ${length - COMMENT_MAX} 字`)

  return {
    length,
    inRange: length >= COMMENT_MIN && length <= COMMENT_MAX,
    hasTail,
    ok: hasTail && length >= COMMENT_MIN && length <= COMMENT_MAX,
    hints
  }
}

export function appendTail(text: string): string {
  const trimmed = text.trim()
  if (trimmed.endsWith(COMMENT_TAIL)) return trimmed
  const room = COMMENT_MAX - COMMENT_TAIL.length
  const head = trimmed.length > room ? trimmed.slice(0, room) : trimmed
  return `${head}${COMMENT_TAIL}`
}
