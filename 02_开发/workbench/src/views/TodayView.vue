<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useRouter } from 'vue-router'
import { useWorkbench } from '@/stores/workbench'
import CourseCard from '@/components/CourseCard.vue'
import MetricBlock from '@/components/MetricBlock.vue'
import StatusLight from '@/components/StatusLight.vue'
import SectionHead from '@/components/SectionHead.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import { api } from '@/adapters/api'

const store = useWorkbench()
const { connections, lessons, reportPhrase, metrics, meta, sessions, scoreRows, scoreTasks, scoreClass } = storeToRefs(store)
const router = useRouter()

const confirmOpen = ref(false)
const copied = ref(false)
const cmds = ['出勤汇报', '统计考勤', '登记成绩', '批周报', '查课表']

async function copyPhrase() {
  try {
    await navigator.clipboard.writeText(reportPhrase.value)
  } catch {
    /* 剪贴板受限时静默降级 */
  }
  copied.value = true
  setTimeout(() => (copied.value = false), 1600)
}

const confirmRows = computed(() => {
  const s = store.currentSession
  return [
    { k: '对象', v: s?.label ?? '当前进行中的场次' },
    { k: '操作', v: '读学习通签到 → 写本地库 → 写飞书考勤表（后端进程执行）' },
    { k: '影响', v: s ? `应到 ${s.expected ?? '—'} · 实到 ${s.present ?? '—'} · 异常 ${s.abnormal ?? '—'}` : '幂等写入，重复执行不会产生重复行' }
  ]
})

/** 统计考勤：真的触发一次采集，不是空按钮 */
const collecting = ref(false)
const collectMsg = ref('')
const collectTone = ref<'ok' | 'bad'>('ok')
async function runCollect() {
  confirmOpen.value = false
  collecting.value = true
  collectMsg.value = '正在采集…'
  try {
    const r = await api.collect('attendance')
    const one = (r.lines ?? []).filter(Boolean).pop() ?? ''
    collectMsg.value = one || (r.ok === false ? '采集完成但未同步飞书' : '已采集并同步飞书')
    collectTone.value = /失败|错误|error/i.test(collectMsg.value) ? 'bad' : 'ok'
    await store.refreshSessions()
  } catch (e) {
    collectMsg.value = `采集失败：${(e as Error).message}`
    collectTone.value = 'bad'
  } finally {
    collecting.value = false
    setTimeout(() => (collectMsg.value = ''), 6000)
  }
}

/** 顶部标题跟着真实课表走，不再写死"下午还有 2 堂课" */
const pending = computed(() => lessons.value.filter(l => l.state === 'idle' || l.state === 'running'))
const remainCount = computed(() => pending.value.length)
/** 一句话指令占位文案：跟着当前签到任务走，不写死节次 */
const cmdText = computed(() => {
  const s = store.currentSession
  return `${s?.className ?? '计网25级60班'} ${s?.session ?? '3-4节'} 出勤汇报`
})
/** 顶部 TODAY 日期跟着系统日期走 */
const todayLabel = computed(() => {
  const d = new Date()
  return `${String(d.getMonth() + 1).padStart(2, '0')} / ${String(d.getDate()).padStart(2, '0')}`
})
const heroSub = computed(() => {
  const next = pending.value[0]
  if (next) return `${next.start} 开始，签到 ${next.signStart} 开启 · ${next.room}`
  const last = lessons.value[lessons.value.length - 1]
  return last ? `今日已于 ${last.end} 全部结束 · 明日课表 07:00 推送` : '今日无课'
})

/* ---------------- 今日待办：全部从真实数据推 ---------------- */
const riskTotal = ref(0)
const mailMissing = ref(0)
const xybWait = ref(0)
const statsAt = ref('')

const todayKey = computed(() => {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())}`
})
const todaySessions = computed(() => sessions.value.filter(s => s.date === todayKey.value))
const todayLessons = computed(() => lessons.value.filter(l => l.state === 'idle' || l.state === 'running' || l.state === 'done'))
/** 已到下课时段的课，才算“该有签到但没场次” */
const endedLessons = computed(() => {
  const d = new Date()
  const nowMin = d.getHours() * 60 + d.getMinutes()
  return todayLessons.value.filter(l => {
    const [h, m] = (l.end || '00:00').split(':').map(Number)
    return nowMin >= h * 60 + m
  })
})

/** 当前班级最后一个实操任务还有多少人没录 */
const missingTask = computed(() => {
  const t = scoreTasks.value[scoreTasks.value.length - 1]
  if (!t) return null
  const n = scoreRows.value.filter(r => (r.scores?.[t.key] ?? null) === null).length
  return n ? { label: t.label, n } : null
})

const liveTodos = computed(() => {
  const out: Array<{ level: string; text: string; note: string; action: string; to: string }> = []
  const undone = todaySessions.value.filter(s => s.state !== 'done')
  if (undone.length) {
    out.push({ level: 'h', text: `今日还有 ${undone.length} 场考勤未统计`,
      note: undone.map(s => `${s.className} ${s.session}`).join(' · '), action: '去统计', to: '/attend' })
  } else if (todaySessions.value.length) {
    out.push({ level: 'l', text: `今日 ${todaySessions.value.length} 场考勤已统计完`,
      note: '场次明细已写入本地库与飞书', action: '查看', to: '/attend' })
  } else if (endedLessons.value.length) {
    out.push({ level: 'm', text: `今天 ${endedLessons.value.length} 节课还没有签到场次`,
      note: '课表有课但考勤表没对应场次，先补采集', action: '去核对', to: '/attend' })
  }
  if (missingTask.value) {
    out.push({ level: 'm', text: `${missingTask.value.label} 尚有 ${missingTask.value.n} 人未录`,
      note: `${scoreClass.value || '当前班级'} · 实操成绩表`, action: '去登记', to: '/score' })
  }
  if (riskTotal.value) {
    out.push({ level: 'h', text: `学情预警 ${riskTotal.value} 人待跟进`,
      note: '综合/实操/出勤/项目任一触发，近 30 天口径', action: '看名单', to: '/analysis' })
  }
  if (mailMissing.value) {
    out.push({ level: 'm', text: `学生邮箱还缺 ${mailMissing.value} 人`,
      note: '缺邮箱的学生收不到成绩预警邮件', action: '去处理', to: '/analysis' })
  }
  if (xybWait.value) {
    out.push({ level: 'm', text: `校友邦待批周报 ${xybWait.value} 篇`,
      note: '岗位实习周志', action: '去批阅', to: '/report' })
  }
  return out.slice(0, 5)
})

async function loadStats() {
  statsAt.value = ''
  const jobs = [
    api.analysisOverview('', 30).then(v => { riskTotal.value = v.riskTotal ?? 0 }).catch(() => {}),
    api.xybState().then(v => { xybWait.value = v.counts?.wait ?? 0 }).catch(() => {}),
    api.notifyContacts().then(v => { mailMissing.value = v.missing ?? 0 }).catch(() => {})
  ]
  await Promise.all(jobs)
  statsAt.value = new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

/* ---------------- 一句话指令：本地可执行的命令直接跑 ---------------- */
const cmdInput = ref('')
const cmdMsg = ref('')
const cmdTone = ref<'ok' | 'bad' | 'info'>('info')

function fillCmd(c: string) {
  cmdInput.value = `${cmdText.value.replace(/\s*(出勤汇报|统计考勤|登记成绩|批周报|查课表)\s*$/, '')} ${c}`
  cmdMsg.value = ''
}

async function runCmd() {
  const text = cmdInput.value.trim()
  if (!text) return
  cmdMsg.value = ''
  cmdTone.value = 'info'
  if (/登记成绩|成绩登记|录分/.test(text)) {
    cmdMsg.value = '已切到成绩页，选好班级与任务后按学号登记。'
    router.push('/score')
    return
  }
  if (/周报|批阅/.test(text)) {
    cmdMsg.value = '已切到岗位实习周报页。'
    router.push('/report')
    return
  }
  if (/查课表|课表/.test(text)) {
    const rows = todayLessons.value
    cmdMsg.value = rows.length
      ? rows.map(l => `${l.className} ${l.period} ${l.start}-${l.end} ${l.room}`).join('\n')
      : '今天没有排课。'
    return
  }
  if (/统计考勤|采集考勤|同步考勤/.test(text)) {
    cmdMsg.value = '统计考勤会写本地库并回写飞书，已弹出确认框，确认后执行。'
    confirmOpen.value = true
    return
  }
  if (/出勤汇报|考勤汇报|汇报/.test(text)) {
    if (!reportPhrase.value) {
      cmdMsg.value = '当前场次还没有名单，先到「课堂考勤」选一场读名单。'
      cmdTone.value = 'bad'
      return
    }
    cmdMsg.value = reportPhrase.value
    cmdTone.value = 'ok'
    return
  }
  cmdMsg.value = '可执行的指令：出勤汇报 / 统计考勤 / 登记成绩 / 批周报 / 查课表。其余交给「交给豆包」指令台。'
  cmdTone.value = 'bad'
}

async function copyCmdResult() {
  if (!cmdMsg.value) return
  try {
    await navigator.clipboard.writeText(cmdMsg.value)
    cmdMsg.value += '\n（已复制）'
  } catch {
    /* 剪贴板受限时忽略 */
  }
}

onMounted(() => {
  loadStats()
  alignSession()
})

/** 首屏把当前场次对齐到「今天最近一节课」，避免指令框里的班级和今日课程不一致（数据加载是并行的，所以等两次） */
let aligned = false
async function alignSession() {
  if (aligned || !store.online) return
  const focus = pending.value[0] ?? todayLessons.value.find(l => l.state === 'running') ?? todayLessons.value[0]
  if (!focus) return
  const norm = (x = '') => {
    const m = x.match(/(\d+)\s*[-~至]\s*(\d+)/)
    return m ? `${m[1]}-${m[2]}` : x.replace(/[^0-9]/g, '')
  }
  const hit = sessions.value.find(s => s.className === focus.className && norm(s.session || '') === norm(focus.period))
    ?? sessions.value.find(s => s.className === focus.className)
  if (!hit) return
  aligned = true
  await store.selectSession(hit.id)
  cmdInput.value = cmdText.value
}
watch([pending, lessons, sessions, () => store.online], alignSession, { immediate: true })
</script>

<template>
  <div class="phead">
    <h1>今日驾驶舱</h1>
    <p>{{ meta.dateText }} · {{ meta.week }}</p>
  </div>

  <section class="hero">
    <div class="hero-l">
      <div class="eyebrow">TODAY · {{ todayLabel }}</div>
      <h1 v-if="remainCount">还有 <em>{{ remainCount }}</em> 堂课</h1>
      <h1 v-else>今日课程已全部结束</h1>
      <p class="hsub">{{ heroSub }}</p>
      <div class="lights">
        <StatusLight
          v-for="c in connections"
          :key="c.name"
          :name="c.name"
          :tone="c.tone"
          :text="c.text"
        />
      </div>
    </div>
    <div class="hero-r">
      <MetricBlock
        v-for="m in metrics"
        :key="m.key"
        :label="m.key"
        :value="m.value"
        :unit="m.unit"
      />
    </div>
  </section>

  <div class="sect">
    <SectionHead title="今日课程" sub="课表与实际签到双向核对">
      <span class="link" @click="router.push('/attend')">查看签到任务</span>
      <span v-if="collectMsg" class="badge" :class="collectTone === 'ok' ? 'b-ok' : 'b-bad'" style="margin-left: 8px">{{ collectMsg }}</span>
      <span v-if="collecting" class="badge b-idle" style="margin-left: 8px">采集中…</span>
    </SectionHead>

    <CourseCard
      v-for="lesson in lessons"
      :key="lesson.id"
      :lesson="lesson"
      :note="lesson.state === 'running' ? '课堂实到按真实签到统计' : ''"
      @list="router.push('/attend')"
      @copy="copyPhrase"
      @stats="confirmOpen = true"
      @sign="router.push('/attend')"
    />
  </div>

  <div class="sect">
    <div class="grid2">
      <div class="card side">
        <div class="card-h">
          <span class="t">今日待办</span>
          <span class="h-sub">{{ statsAt ? `按真实数据生成 · ${statsAt} 刷新` : '按真实数据生成' }}</span>
          <div class="rt"><span class="link" @click="loadStats">刷新</span></div>
        </div>
        <div class="card-b" style="padding-top: 4px; padding-bottom: 8px">
          <div v-for="(t, i) in liveTodos" :key="i" class="todo">
            <span class="pri" :class="t.level"></span>
            <div class="txt">{{ t.text }}<em>{{ t.note }}</em></div>
            <button class="btn sm" @click="router.push(t.to)">{{ t.action }}</button>
          </div>
          <div v-if="!liveTodos.length" class="todo">
            <span class="pri low"></span>
            <div class="txt">今天没有待处理事项<em>课表、考勤、成绩、周报都已对齐</em></div>
          </div>
        </div>
        <p class="todofoot">待办来自课表、考勤场次、实操成绩、学情预警与校友邦待批，全部只读统计。</p>
      </div>

      <div class="sidecol">
        <div class="card side">
          <div class="card-h"><span class="t">一句话指令</span><span class="h-sub">本地直接执行</span></div>
          <div class="card-b">
            <div class="cmdrow">
              <input v-model="cmdInput" class="cmdinput" placeholder="例如：计网25级01班 3-4节 出勤汇报"
                     @keyup.enter="runCmd" />
              <button class="btn sm" @click="runCmd">执行</button>
            </div>
            <div class="chips">
              <span v-for="c in cmds" :key="c" class="chip" @click="fillCmd(c)">{{ c }}</span>
            </div>
            <div v-if="cmdMsg" class="cmdout" :class="cmdTone">
              <pre>{{ cmdMsg }}</pre>
              <span class="copy" @click="copyCmdResult">复制</span>
            </div>
            <p class="cmdnote">出勤汇报按当前场次生成整句；统计考勤会弹确认后回写；成绩/周报直接跳页。更复杂的任务用右上「交给豆包」指令台。</p>
          </div>
        </div>

        <div class="card side">
          <div class="card-h">
            <span class="t">课前提醒推送</span>
            <span class="h-sub">飞书机器人 · 每节课前 30 分钟</span>
            <div class="rt"><span class="badge b-ok">已开启</span></div>
          </div>
          <div class="card-b pushv">
            <span><b class="num">07:00</b> 当日课表汇总</span>
            <span><b class="num">13:30</b> 第 5-6 节提醒（含签到入口）</span>
            <span><b class="num">15:40</b> 第 7-8 节提醒</span>
            <span class="tail">推送渠道：飞书机器人 · 手机端可点直达</span>
          </div>
        </div>
      </div>
    </div>
  </div>

  <ConfirmDialog
    v-model:open="confirmOpen"
    title="考勤统计回写"
    :rows="confirmRows"
    confirm-text="确认回写"
    @confirm="runCollect"
  />
</template>

<style scoped>
.phead { margin-bottom: 18px; }
.phead h1 { margin: 0; font-size: 22px; letter-spacing: 0.3px; }
.phead p { margin: 4px 0 0; font-size: 12px; color: var(--ink3); }

.hero {
  position: relative;
  overflow: hidden;
  border-radius: 18px;
  background: linear-gradient(122deg, #0a1c30 0%, #123152 46%, #0d2540 100%);
  color: #fff;
  padding: 26px 28px;
  display: flex;
  gap: 28px;
  align-items: center;
  flex-wrap: wrap;
  box-shadow: 0 20px 40px -24px rgba(11, 30, 51, 0.55);
}
.hero::after {
  content: '';
  position: absolute;
  right: -90px;
  top: -120px;
  width: 420px;
  height: 420px;
  background: radial-gradient(circle, rgba(64, 140, 255, 0.2), transparent 62%);
}
.hero::before {
  content: '';
  position: absolute;
  inset: 0;
  background-image: linear-gradient(rgba(255, 255, 255, 0.035) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255, 255, 255, 0.035) 1px, transparent 1px);
  background-size: 36px 36px;
  pointer-events: none;
}
.hero-l { flex: 1 1 520px; min-width: 0; position: relative; z-index: 1; }
.eyebrow { font-size: 11px; letter-spacing: 1.6px; color: #8fb3dc; margin-bottom: 10px; }
.hero h1 { margin: 0; font-size: 27px; letter-spacing: 0.4px; }
.hero h1 em {
  font-style: normal;
  color: #78b4ff;
  font-size: 34px;
  font-weight: 900;
  margin: 0 3px;
}
.hsub { margin: 7px 0 0; font-size: 12.5px; color: #a8c4e0; }
.lights { display: flex; gap: 18px; margin-top: 16px; flex-wrap: wrap; }
.hero-r { flex: 0 1 auto; display: flex; flex-wrap: wrap; gap: 14px 0; position: relative; z-index: 1; }

.grid2 { display: grid; grid-template-columns: 1.25fr 1fr; gap: 14px; align-items: stretch; }
.sidecol { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
.side { display: flex; flex-direction: column; }
.todofoot { margin: auto 0 0; padding: 10px 16px 12px; border-top: 1px dashed var(--line2); font-size: 10.5px; color: var(--ink3); }
.chips { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }
.cmdrow { display: flex; gap: 8px; align-items: center; }
.cmdinput {
  flex: 1; min-width: 0; height: 34px; padding: 0 11px; border-radius: 9px;
  border: 1px solid var(--line); background: #fff; color: var(--ink);
  font: inherit; font-size: 12px; outline: none;
}
.cmdinput:focus { border-color: var(--brand); box-shadow: 0 0 0 3px rgba(31, 111, 235, 0.1); }
.cmdout {
  position: relative; margin-top: 10px; padding: 9px 11px; border-radius: 9px;
  border: 1px solid var(--line2); background: #fafbfc; font-size: 11.5px;
}
.cmdout.ok { background: #f3fbf6; border-color: #bfe8cd; }
.cmdout.bad { background: #fff6f5; border-color: #f6cdc7; }
.cmdout pre {
  margin: 0; padding-right: 34px; font: inherit; font-size: 11.5px;
  white-space: pre-wrap; word-break: break-word; color: var(--ink2);
}
.cmdout .copy {
  position: absolute; top: 7px; right: 9px; cursor: pointer;
  font-size: 10.5px; color: var(--brand); user-select: none;
}
.cmdout .copy:hover { text-decoration: underline; }
.cmdnote {
  font-size: 10.5px;
  color: var(--ink3);
  margin: 11px 0 0;
  padding-top: 10px;
  border-top: 1px dashed var(--line2);
}
.push, .pushv { font-size: 12px; color: var(--ink2); }
.pushv { display: flex; flex-direction: column; gap: 7px; }
.pushv .tail { color: var(--ink3); font-size: 11px; margin-top: 3px; padding-top: 8px; border-top: 1px dashed var(--line2); }

@media (max-width: 1180px) {
  .grid2 { grid-template-columns: 1fr; }
  .hero-l { flex: 1 1 100%; }
  .hero-r { width: 100%; }
}
@media (max-width: 760px) {
  .hero { padding: 20px 18px; border-radius: 16px; }
  .hero h1 { font-size: 21px; }
  .hero h1 em { font-size: 26px; }
  .hero-r { gap: 0; }
}
</style>




