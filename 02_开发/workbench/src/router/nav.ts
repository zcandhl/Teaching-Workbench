/** 导航 + 作用域。
 *  scope 决定顶栏上下文：
 *  course    —— 绑某门课（一个飞书 base），显示课程下拉；
 *  term      —— 全学期视角（今天所有课），不绑课程；
 *  internship—— 岗位实习，挂专业，不绑课程；
 *  profession—— 专业建设 / 备课资源，专业或教师维度。
 */
export const NAV_ITEMS = [
  { group: '日常工作', path: '/today', label: '今日驾驶舱', icon: 'calendar', badge: 0, scope: 'term' },
  { group: '日常工作', path: '/attend', label: '课堂考勤', icon: 'check', badge: 0, scope: 'course' },
  { group: '日常工作', path: '/score', label: '过程性成绩', icon: 'chart', badge: 0, scope: 'course' },
  { group: '日常工作', path: '/accounts', label: '学生账号', icon: 'user', badge: 0, scope: 'course' },
  { group: '日常工作', path: '/analysis', label: '数据分析', icon: 'chart', badge: 0, scope: 'course' },
  { group: '日常工作', path: '/hours', label: '课时核算', icon: 'list', badge: 0, scope: 'course' },
  { group: '日常工作', path: '/report', label: '岗位实习周报', icon: 'doc', badge: 0, scope: 'internship' },
  { group: '建设与备课', path: '/build', label: '专业建设', icon: 'build', badge: 0, scope: 'profession' },
  { group: '建设与备课', path: '/prep', label: '备课资源', icon: 'list', badge: 0, scope: 'profession' }
] as const

/** 手机上放行的页面：只读为主，写操作仍回桌面端更稳 */
export const MOBILE_ALLOWED = ['/today', '/attend', '/score', '/analysis', '/hours', '/report', '/build', '/prep']

export type NavScope = 'course' | 'term' | 'internship' | 'profession'

/** 当前路由的作用域；没匹配到就按 course 处理（保守：宁可显示课程下拉） */
export function scopeOf(path: string): NavScope {
  const hit = NAV_ITEMS.find(i => path.startsWith(i.path))
  return (hit?.scope as NavScope) ?? 'course'
}
