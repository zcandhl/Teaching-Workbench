<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? '/api/v1'
const TOKEN_KEY = 'wb_student_token'
const PRO_KEY = 'wb_student_profile'

interface Profile { sid: string; name: string; className: string; isTest: boolean }
interface TaskRow { label: string; value: number | null }
interface Card {
  student: { sid: string; name: string; className: string }
  summary: {
    classroom: number | null; attendance: number | null; practice: number | null
    projectDone: number | null; projectScore: number | null; total: number | null; rank: number | null
  }
  classroom: { count: number; delta: number; lastDate: string; reasons: { reason: string; count: number; delta: number }[] }
  practice: { tasks: TaskRow[]; recorded: number; missing: number }
  peers: { size: number; classAvg: number | null; rankInClass: number | null }
  warnings: { code: string; label: string; hint: string }[]
  updatedAt: number
  isTest?: boolean
}

const token = ref(localStorage.getItem(TOKEN_KEY) ?? '')
const profile = ref<Profile | null>(readProfile())
const stage = ref<'login' | 'change' | 'card'>(token.value ? 'card' : 'login')
const changeMode = ref<'first' | 'self'>('first')

const sid = ref(localStorage.getItem('wb_student_last_sid') ?? profile.value?.sid ?? '')
const pwd = ref('')
const pwdNew = ref('')
const pwdNew2 = ref('')
const showPwd = ref(false)
const err = ref('')
const loading = ref(false)
const data = ref<Card | null>(null)

function readProfile(): Profile | null {
  try { return JSON.parse(localStorage.getItem(PRO_KEY) ?? 'null') } catch { return null }
}

const fmt = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? '—' : Number(v).toFixed(d))
const clamp = (v: number | null | undefined) => Math.max(0, Math.min(100, Number(v ?? 0)))

const gap = computed(() => {
  const s = data.value?.summary
  const avg = data.value?.peers.classAvg
  if (!s || s.total === null || avg === null || avg === undefined) return null
  return s.total - avg
})
const updatedText = computed(() => {
  if (!data.value?.updatedAt) return ''
  const d = new Date(data.value.updatedAt * 1000)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
})
const doneTasks = computed(() => data.value?.practice.tasks ?? [])
const todoCount = computed(() => data.value?.practice.missing ?? 0)
const maskSid = computed(() => {
  const s = data.value?.student.sid ?? profile.value?.sid ?? ''
  return s.length > 6 ? `${s.slice(0, 4)}****${s.slice(-2)}` : s
})
const whoName = computed(() => data.value?.student.name ?? profile.value?.name ?? '')

async function call(path: string, body?: unknown, withAuth = false) {
  const headers: Record<string, string> = {}
  if (body) headers['Content-Type'] = 'application/json'
  if (withAuth && token.value) headers.Authorization = `Bearer ${token.value}`
  const res = await fetch(`${BASE}${path}`, {
    method: body ? 'POST' : 'GET',
    headers,
    body: body ? JSON.stringify(body) : undefined
  })
  if (res.status === 401) {
    const e = new Error('401') as Error & { code?: number }
    e.code = 401
    throw e
  }
  return (await res.json()) as Record<string, any>
}

async function login() {
  const id = sid.value.trim().toUpperCase()
  if (!id) { err.value = '请输入学号'; return }
  if (!pwd.value) { err.value = '请输入密码'; return }
  loading.value = true
  err.value = ''
  try {
    const js = await call('/student/login', { sid: id, password: pwd.value })
    if (!js.ok) { err.value = js.error || '登录失败'; return }
    token.value = js.token
    profile.value = { sid: js.sid, name: js.name, className: js.className, isTest: !!js.isTest }
    localStorage.setItem(TOKEN_KEY, js.token)
    localStorage.setItem(PRO_KEY, JSON.stringify(profile.value))
    localStorage.setItem('wb_student_last_sid', js.sid)
    pwd.value = ''
    if (js.mustChange) {
      changeMode.value = 'first'
      pwdNew.value = ''
      pwdNew2.value = ''
      stage.value = 'change'
      return
    }
    stage.value = 'card'
    await loadCard()
  } catch {
    err.value = '网络异常，请稍后重试'
  } finally {
    loading.value = false
  }
}

async function changePwd() {
  const np = pwdNew.value.trim()
  if (np.length < 6) { err.value = '新密码至少 6 位'; return }
  if (np === 'scsh1234') { err.value = '新密码不能继续使用初始密码'; return }
  if (np !== pwdNew2.value.trim()) { err.value = '两次输入的新密码不一致'; return }
  loading.value = true
  err.value = ''
  try {
    const js = await call('/student/change-password', { password: np }, true)
    if (!js.ok) { err.value = js.error || '修改失败'; return }
    token.value = js.token
    localStorage.setItem(TOKEN_KEY, js.token)
    pwdNew.value = ''
    pwdNew2.value = ''
    stage.value = 'card'
    await loadCard()
  } catch (e) {
    const code = (e as { code?: number }).code
    if (code === 401) { logout(); err.value = '登录已失效，请重新登录' }
    else err.value = '网络异常，请稍后重试'
  } finally {
    loading.value = false
  }
}

async function loadCard() {
  if (!token.value) { stage.value = 'login'; return }
  loading.value = true
  err.value = ''
  try {
    const js = await call('/student/me', undefined, true)
    if (!js.ok) { err.value = js.error || '读取成绩失败'; return }
    data.value = js as Card
  } catch (e) {
    const code = (e as { code?: number }).code
    if (code === 401) { logout() }
    else err.value = '网络异常，没能取到成绩，请稍后重试'
  } finally {
    loading.value = false
  }
}

function openSelfChange() {
  changeMode.value = 'self'
  pwdNew.value = ''
  pwdNew2.value = ''
  err.value = ''
  stage.value = 'change'
}

function logout() {
  token.value = ''
  profile.value = null
  data.value = null
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(PRO_KEY)
  stage.value = 'login'
}

function backToCard() {
  if (data.value) stage.value = 'card'
  else stage.value = 'login'
  err.value = ''
}

onMounted(() => {
  if (token.value) void loadCard()
})
</script>

<template>
  <div class="page">
    <!-- 登录 -->
    <section v-if="stage === 'login'" class="entry">
      <div class="entry-head">
        <p class="tag">学生端 · 只读本人</p>
        <h1>我的过程性成绩</h1>
        <p class="sub">用学号登录，只能看到本人的课堂表现、实操任务与综合得分。</p>
      </div>

      <div class="entry-form">
        <label for="sid">学号</label>
        <input id="sid" v-model="sid" inputmode="numeric" autocomplete="username"
               placeholder="例如 202510818" @keyup.enter="login" />
        <label class="mt" for="pwd">密码</label>
        <div class="pwdbox">
          <input id="pwd" v-model="pwd" :type="showPwd ? 'text' : 'password'" autocomplete="current-password"
                 placeholder="初始密码 scsh1234" @keyup.enter="login" />
          <button class="eye" type="button" @click="showPwd = !showPwd">{{ showPwd ? '隐藏' : '显示' }}</button>
        </div>
        <button class="primary" :disabled="loading" @click="login">
          {{ loading ? '登录中…' : '登录查看成绩' }}
        </button>
        <p class="tip">首次登录使用初始密码 <b>scsh1234</b>，登录后必须设置自己的新密码。</p>
        <p class="tip test">调试账号：<b>TEST001</b> / <b>scsh1234</b>（同样需要先改密）</p>
        <p v-if="err" class="err">{{ err }}</p>
      </div>
    </section>

    <!-- 首次登录 / 主动改密 -->
    <section v-else-if="stage === 'change'" class="entry">
      <div class="entry-head">
        <p class="tag">{{ changeMode === 'first' ? '首次登录 · 设置新密码' : '修改密码' }}</p>
        <h1>{{ changeMode === 'first' ? '先设置你的密码' : '设置新密码' }}</h1>
        <p class="sub">
          {{ changeMode === 'first'
            ? '初始密码所有同学都一样，为了成绩安全，请设置一个只有你自己知道的密码。'
            : '新密码至少 6 位，建议字母加数字。' }}
        </p>
      </div>

      <div class="entry-form">
        <p v-if="whoName" class="who-line">{{ whoName }} · {{ profile?.className }}</p>
        <label for="np">新密码</label>
        <div class="pwdbox">
          <input id="np" v-model="pwdNew" :type="showPwd ? 'text' : 'password'" autocomplete="new-password"
                 placeholder="至少 6 位，不能是 scsh1234" @keyup.enter="changePwd" />
          <button class="eye" type="button" @click="showPwd = !showPwd">{{ showPwd ? '隐藏' : '显示' }}</button>
        </div>
        <label class="mt" for="np2">确认新密码</label>
        <input id="np2" v-model="pwdNew2" :type="showPwd ? 'text' : 'password'" autocomplete="new-password"
               placeholder="再输入一次" @keyup.enter="changePwd" />
        <button class="primary" :disabled="loading" @click="changePwd">
          {{ loading ? '保存中…' : '保存并进入' }}
        </button>
        <button v-if="changeMode === 'self'" class="plain" type="button" @click="backToCard">返回成绩</button>
        <p v-if="err" class="err">{{ err }}</p>
      </div>
    </section>

    <!-- 成绩卡 -->
    <div v-else class="cardstage">
      <header class="hero">
        <div class="hero-top">
          <span class="tag">我的过程性成绩</span>
          <div class="acts">
            <button class="ghost" :disabled="loading" @click="loadCard">{{ loading ? '刷新中…' : '刷新' }}</button>
            <button class="ghost" @click="logout">退出</button>
          </div>
        </div>
        <p class="who">{{ data?.student.name ?? profile?.name }}</p>
        <p class="meta">{{ data?.student.className ?? profile?.className }} · {{ maskSid }}</p>
        <div v-if="data" class="total">
          <div class="total-num">
            {{ fmt(data.summary.total, 2) }}<span class="unit">分</span>
          </div>
          <div class="total-side">
            <p v-if="data.peers.rankInClass" class="rk">班级第 {{ data.peers.rankInClass }} / {{ data.peers.size }}</p>
            <p class="avg">班级均分 {{ fmt(data.peers.classAvg, 2) }}</p>
            <p v-if="gap !== null" class="dv" :class="gap >= 0 ? 'up' : 'down'">
              {{ gap >= 0 ? '高于' : '低于' }}均分 {{ fmt(Math.abs(gap), 2) }}
            </p>
          </div>
        </div>
        <p v-else class="meta">成绩读取中…</p>
      </header>

      <main v-if="data">
        <section v-if="data.warnings.length" class="card warn">
          <h2 class="card-h"><span class="dot"></span>学情预警 · {{ data.warnings.length }} 条</h2>
          <ul class="warn-list">
            <li v-for="w in data.warnings" :key="w.code">
              <p class="w-label">{{ w.label }}</p>
              <p class="w-hint">{{ w.hint }}</p>
            </li>
          </ul>
        </section>
        <section v-else class="card ok">
          <h2 class="card-h"><span class="dot green"></span>状态良好</h2>
          <p class="ok-text">当前没有触发预警，保持现在的节奏就好。</p>
        </section>

        <section class="card">
          <h2 class="card-h">分项构成</h2>
          <div class="row">
            <div class="row-main">
              <span class="row-k">出勤得分</span>
              <span class="row-v">{{ fmt(data.summary.attendance, 1) }}</span>
            </div>
            <div class="bar"><i :style="{ width: clamp(data.summary.attendance) + '%' }"></i></div>
          </div>
          <div class="row">
            <div class="row-main">
              <span class="row-k">实操平均分</span>
              <span class="row-v">{{ fmt(data.summary.practice, 2) }}</span>
            </div>
            <div class="bar"><i :style="{ width: clamp(data.summary.practice) + '%' }"></i></div>
          </div>
          <div class="row">
            <div class="row-main">
              <span class="row-k">项目完成度</span>
              <span class="row-v">{{ fmt(data.summary.projectScore, 1) }} <em>分</em></span>
            </div>
            <p class="row-note">完成度 {{ ((data.summary.projectDone ?? 0) * 100).toFixed(0) }}% · 已录 {{ data.practice.recorded }} / {{ data.practice.recorded + data.practice.missing }} 项</p>
          </div>
          <div class="row">
            <div class="row-main">
              <span class="row-k">课堂表现</span>
              <span class="row-v plus">{{ data.classroom.delta >= 0 ? '+' : '' }}{{ fmt(data.classroom.delta, 1) }} <em>分</em></span>
            </div>
            <p class="row-note">{{ data.classroom.count }} 次记录{{ data.classroom.lastDate ? ' · 最近 ' + data.classroom.lastDate : '' }}</p>
          </div>
        </section>

        <section class="card">
          <h2 class="card-h">课堂表现明细 <span class="cnt">{{ data.classroom.count }} 条</span></h2>
          <p v-if="!data.classroom.reasons.length" class="empty">暂无课堂表现记录</p>
          <div v-else class="chips">
            <div v-for="r in data.classroom.reasons" :key="r.reason" class="chip">
              <span class="chip-r">{{ r.reason }}</span>
              <span class="chip-d" :class="r.delta >= 0 ? 'up' : 'down'">
                {{ r.delta >= 0 ? '+' : '' }}{{ fmt(r.delta, 1) }}
              </span>
              <span v-if="r.count > 1" class="chip-n">×{{ r.count }}</span>
            </div>
          </div>
        </section>

        <section class="card">
          <h2 class="card-h">实操任务 <span class="cnt">{{ data.practice.recorded }} / {{ doneTasks.length }} 已录</span></h2>
          <p v-if="!doneTasks.length" class="empty">本学期还没有布置实操任务</p>
          <div v-for="t in doneTasks" :key="t.label" class="task" :class="{ pending: t.value === null }">
            <span class="task-n">{{ t.label }}</span>
            <span class="task-s" :class="t.value === null ? '' : (t.value >= 60 ? 'pass' : 'fail')">
              {{ t.value === null ? '未录入' : fmt(t.value, 0) }}
            </span>
          </div>
          <p v-if="todoCount" class="note">未录入表示老师还没登记该项成绩，或你尚未提交。</p>
        </section>

        <p v-if="err" class="err center">{{ err }}</p>
      </main>

      <footer class="foot">
        <p>数据来自课程过程性考核台账{{ updatedText ? ' · 更新于 ' + updatedText : '' }}</p>
        <p class="dev">
          账号 {{ maskSid }} · <a href="javascript:;" @click="openSelfChange">修改密码</a>
          <span v-if="profile?.isTest"> · 测试账号</span>
        </p>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.page {
  max-width: 520px;
  margin: 0 auto;
  min-height: 100vh;
  padding: 0 0 34px;
  background: var(--s-bg);
}

/* ---------- 入口 / 登录 ---------- */
.entry { padding: 56px 22px 0; }
.entry-head .tag {
  display: inline-block;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(47, 109, 224, 0.1);
  color: var(--s-blue);
  font-size: 12px;
  letter-spacing: 0.5px;
}
.entry-head h1 {
  margin: 14px 0 8px;
  font-size: 27px;
  font-weight: 900;
  letter-spacing: -0.5px;
  line-height: 1.25;
}
.entry-head .sub { margin: 0; color: var(--s-ink-2); font-size: 14px; line-height: 1.6; }

.entry-form {
  margin-top: 30px;
  padding: 20px 18px 18px;
  background: var(--s-card);
  border: 1px solid var(--s-line);
  border-radius: 18px;
  box-shadow: 0 10px 26px rgba(15, 44, 76, 0.06);
}
.entry-form label { display: block; font-size: 13px; color: var(--s-ink-3); margin-bottom: 8px; }
.entry-form label.mt { margin-top: 14px; }
.entry-form input {
  width: 100%;
  height: 50px;
  padding: 0 14px;
  border: 1px solid var(--s-line);
  border-radius: 12px;
  background: #F7F9FC;
  color: var(--s-ink);
  font-size: 17px;
  letter-spacing: 1px;
  outline: none;
}
.entry-form input:focus { border-color: var(--s-blue); background: #fff; }
.pwdbox { position: relative; }
.pwdbox input { padding-right: 62px; }
.pwdbox .eye {
  position: absolute;
  top: 0;
  right: 6px;
  height: 50px;
  padding: 0 10px;
  border: 0;
  background: transparent;
  color: var(--s-blue);
  font-size: 13px;
}
.who-line { margin: 0 0 14px; font-size: 13px; color: var(--s-ink-2); }
.primary {
  width: 100%;
  height: 50px;
  margin-top: 16px;
  border: 0;
  border-radius: 12px;
  background: linear-gradient(135deg, #2F6DE0, #1F54BC);
  color: #fff;
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 1px;
  box-shadow: 0 8px 18px rgba(47, 109, 224, 0.28);
}
.primary:disabled { opacity: 0.6; }
.plain {
  width: 100%;
  height: 42px;
  margin-top: 10px;
  border: 0;
  background: transparent;
  color: var(--s-ink-3);
  font-size: 13px;
}
.tip { margin: 14px 0 0; font-size: 12px; color: var(--s-ink-3); line-height: 1.6; }
.tip b { color: var(--s-ink-2); letter-spacing: 0.5px; }
.tip.test { margin-top: 6px; color: #97A3B4; }
.err { margin: 10px 0 0; font-size: 13px; color: var(--s-red); }
.err.center { text-align: center; padding: 0 16px 12px; margin: 0; }

/* ---------- 头部 ---------- */
.hero {
  padding: 44px 20px 26px;
  background: radial-gradient(120% 90% at 80% 0%, #1C4E8E 0%, #0F2C4C 62%, #0A2138 100%);
  color: #fff;
  border-radius: 0 0 24px 24px;
}
.hero-top { display: flex; align-items: center; justify-content: space-between; }
.acts { display: flex; gap: 8px; }
.tag {
  padding: 3px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.14);
  font-size: 12px;
  letter-spacing: 1px;
  color: rgba(255, 255, 255, 0.86);
}
.ghost {
  padding: 5px 12px;
  border: 1px solid rgba(255, 255, 255, 0.28);
  border-radius: 999px;
  background: transparent;
  color: rgba(255, 255, 255, 0.86);
  font-size: 12px;
}
.who { margin: 18px 0 2px; font-size: 24px; font-weight: 900; letter-spacing: 0.5px; }
.meta { margin: 0; font-size: 13px; color: rgba(255, 255, 255, 0.7); letter-spacing: 0.5px; }

.total { display: flex; align-items: flex-end; justify-content: space-between; margin-top: 20px; gap: 14px; }
.total-num {
  font-size: 46px;
  font-weight: 900;
  line-height: 1;
  letter-spacing: -1px;
  font-variant-numeric: tabular-nums;
}
.total-num .unit { margin-left: 4px; font-size: 14px; font-weight: 500; opacity: 0.72; }
.total-side { text-align: right; font-size: 12px; line-height: 1.75; color: rgba(255, 255, 255, 0.75); }
.total-side p { margin: 0; }
.total-side .rk { color: #fff; font-weight: 700; font-size: 13px; }
.total-side .up { color: #6FE3AE; }
.total-side .down { color: #FFB4A8; }

/* ---------- 卡片 ---------- */
main { padding: 16px 16px 0; }
.card {
  margin-bottom: 12px;
  padding: 16px 16px 10px;
  background: var(--s-card);
  border: 1px solid var(--s-line);
  border-radius: var(--s-radius);
  box-shadow: 0 6px 16px rgba(15, 44, 76, 0.045);
}
.card-h {
  display: flex;
  align-items: center;
  margin: 0 0 12px;
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 0.5px;
  color: var(--s-ink);
}
.card-h .cnt { margin-left: 8px; font-size: 12px; font-weight: 500; color: var(--s-ink-3); }
.card-h .dot { width: 6px; height: 6px; margin-right: 8px; border-radius: 50%; background: var(--s-amber); }
.card-h .dot.green { background: var(--s-green); }

.warn { border-color: #F6DFBE; background: linear-gradient(180deg, #FFFBF4, #fff 46%); }
.warn-list { margin: 0; padding: 0; list-style: none; }
.warn-list li { padding: 10px 0; border-top: 1px solid #F4E7D4; }
.warn-list li:first-child { padding-top: 0; border-top: 0; }
.w-label { margin: 0; font-size: 14px; font-weight: 700; color: #A35B05; }
.w-hint { margin: 2px 0 0; font-size: 13px; color: var(--s-ink-2); }
.ok-text { margin: 0; font-size: 13px; color: var(--s-ink-2); }

.row { padding: 9px 0 11px; border-top: 1px solid #F1F4F9; }
.row:first-of-type { border-top: 0; padding-top: 0; }
.row-main { display: flex; align-items: baseline; justify-content: space-between; }
.row-k { font-size: 13px; color: var(--s-ink-2); }
.row-v { font-size: 17px; font-weight: 700; font-variant-numeric: tabular-nums; }
.row-v em { font-size: 11px; font-weight: 500; color: var(--s-ink-3); font-style: normal; }
.row-v.plus { color: var(--s-green); }
.bar { height: 5px; margin-top: 8px; border-radius: 99px; background: #EEF2F8; overflow: hidden; }
.bar i { display: block; height: 100%; border-radius: 99px; background: linear-gradient(90deg, #4C8DF6, #2F6DE0); }
.row-note { margin: 6px 0 0; font-size: 12px; color: var(--s-ink-3); }

.chips { display: flex; flex-wrap: wrap; gap: 8px; padding-bottom: 6px; }
.chip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 11px;
  border-radius: 10px;
  background: #F4F7FC;
  border: 1px solid #E8EEF7;
}
.chip-r { font-size: 13px; color: var(--s-ink); }
.chip-d { font-size: 13px; font-weight: 700; }
.chip-d.up { color: var(--s-green); }
.chip-d.down { color: var(--s-red); }
.chip-n { font-size: 11px; color: var(--s-ink-3); background: #fff; padding: 1px 5px; border-radius: 6px; }

.task { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 9px 0; border-top: 1px solid #F1F4F9; }
.task:first-of-type { border-top: 0; }
.task-n { font-size: 13px; color: var(--s-ink); }
.task-s { font-size: 14px; font-weight: 700; font-variant-numeric: tabular-nums; }
.task-s.pass { color: var(--s-green); }
.task-s.fail { color: var(--s-red); }
.task.pending .task-n { color: var(--s-ink-3); }
.task.pending .task-s { font-size: 12px; font-weight: 500; color: var(--s-ink-3); }
.note { margin: 8px 0 6px; font-size: 12px; color: var(--s-ink-3); }
.empty { margin: 6px 0 10px; font-size: 13px; color: var(--s-ink-3); }

/* ---------- 底部 ---------- */
.foot { padding: 10px 22px 0; text-align: center; }
.foot p { margin: 0; font-size: 11.5px; color: var(--s-ink-3); }
.foot .dev { margin-top: 4px; color: #B7C2D0; }
.foot .dev a { color: #8FA6C6; }
</style>
