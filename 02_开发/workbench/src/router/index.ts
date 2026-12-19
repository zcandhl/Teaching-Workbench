import { createRouter, createWebHashHistory } from 'vue-router'
import { MOBILE_ALLOWED } from './nav'

const routes = [
  { path: '/', redirect: '/today' },
  { path: '/login', name: 'login', component: () => import('@/views/TeacherLoginView.vue'), meta: { title: '教师登录' } },
  { path: '/today', name: 'today', component: () => import('@/views/TodayView.vue'), meta: { title: '今日驾驶舱' } },
  { path: '/attend', name: 'attend', component: () => import('@/views/AttendanceView.vue'), meta: { title: '课堂考勤' } },
  { path: '/score', name: 'score', component: () => import('@/views/ScoreView.vue'), meta: { title: '过程性成绩' } },
  { path: '/accounts', name: 'accounts', component: () => import('@/views/StudentAccountsView.vue'), meta: { title: '学生账号' } },
  { path: '/analysis', name: 'analysis', component: () => import('@/views/AnalysisView.vue'), meta: { title: '数据分析' } },
  { path: '/hours', name: 'hours', component: () => import('@/views/HoursView.vue'), meta: { title: '课时核算' } },
  { path: '/report', name: 'report', component: () => import('@/views/ReportView.vue'), meta: { title: '岗位实习周报' } },
  { path: '/build', name: 'build', component: () => import('@/views/BuildView.vue'), meta: { title: '专业建设' } },
  { path: '/prep', name: 'prep', component: () => import('@/views/PrepView.vue'), meta: { title: '备课资源' } }
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 })
})

/** 手机端守卫：录入类页面直接回退到今日驾驶舱 */
router.beforeEach(to => {
  const token = localStorage.getItem('wb_teacher_token')
  const must = localStorage.getItem('wb_teacher_must_change') === '1'
  if (to.path === '/login') {
    if (token && !must) return '/today'
    return true
  }
  if (!token || must) return '/login'
  const isMobile = window.matchMedia('(max-width: 760px)').matches
  if (isMobile && !MOBILE_ALLOWED.includes(to.path)) {
    return '/today'
  }
  document.title = `${to.meta.title ?? ''} · 教师工作台`
  return true
})

export default router
