<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { api, type AnalysisOverview } from '@/adapters/api'
import { useWorkbench } from '@/stores/workbench'
import { downloadCsv, stamp } from '@/utils/download'
const store = useWorkbench()

const cls = ref('')
const days = ref(30)
const DAYS = [14, 30, 60, 90]
const data = ref<AnalysisOverview | null>(null)
const busy = ref(false)
const err = ref('')
const msg = ref('')

const classes = computed(() => data.value?.classes ?? [])
const att = computed(() => data.value?.attendance ?? null)
const trend = computed(() => (att.value?.trend ?? []).slice(-14))
const bandMax = computed(() => Math.max(1, ...(data.value?.bands ?? []).map(b => b.v)))
const totalMax = computed(() => Math.max(1, ...(data.value?.byClass ?? []).map(c => c.total)))
/** 预警原因构成（按当前列表中各标签计数） */
const riskWhy = computed(() => {
  const keys = ['综合不及格', '实操不及格', '项目完成严重滞后', '出勤低', '考勤异常']
  const rows = data.value?.risk ?? []
  const counts = keys.map(k => ({ k, v: rows.filter(r => (r.why ?? []).includes(k)).length }))
  const max = Math.max(1, ...counts.map(c => c.v))
  return counts.map(c => ({ ...c, p: Math.round((c.v / max) * 100) }))
})
const typeMax = computed(() => Math.max(1, ...(att.value?.types ?? []).map(t => t.v)))
const abnormalRate = computed(() => {
  const k = att.value?.kpi
  return k && k.expected ? (k.abnormal / k.expected * 100) : 0
})

/** 选中班级时：综合均分在年级的名次，以及分项里最薄弱的一项 */
const classRank = computed(() => {
  const d = data.value
  if (!d || !cls.value) return ''
  const list = d.byClass
  const i = list.findIndex(c => c.cls === cls.value)
  return i >= 0 ? `第 ${i + 1} / ${list.length}` : ''
})

/** 本班与年级差距的一句话解读 */
const compareNote = computed(() => {
  const c = data.value?.compare
  if (!c) return ''
  const cmp = (label: string, a: number, b: number, unit: '分' | 'pt') => {
    const d = a - b
    if (Math.abs(d) < 0.05) return `${label}与年级持平`
    return `${label}${d > 0 ? '高' : '低'} ${Math.abs(d).toFixed(unit === '分' ? 1 : 0)}${unit === '分' ? ' 分' : ' 个百分点'}`
  }
  const parts = [
    cmp('综合均分', c.mine.total, c.grade.total, '分'),
    cmp('实操均分', c.mine.practice, c.grade.practice, '分'),
    cmp('及格率', c.mine.pass, c.grade.pass, 'pt'),
    cmp('出勤率', c.mine.rate, c.grade.rate, 'pt')
  ]
  const better = parts.filter(p => p.includes('高') || p.includes('持平')).length
  return `本班${parts.join('，')}。${better >= 3 ? '整体优于年级基线，可作为示范班。' : '存在短板项，建议优先补实操与及格边缘学生。'}`
})
const weakPart = computed(() => {
  // 课堂表现是加减分项（满分 2 分），量纲不同，不参与“短板”比较
  const parts = (data.value?.parts ?? []).filter(p => p.k !== '课堂表现')
  if (!parts.length) return null
  return parts.reduce((a, b) => (partPct(b.v, b.full) < partPct(a.v, a.full) ? b : a))
})

async function load() {
  busy.value = true
  err.value = ''
  try {
    const r = await api.analysisOverview(cls.value, days.value)
    if (!r.ok) {
      err.value = r.error || '读取失败'
      data.value = null
    } else data.value = r
  } catch (e) {
    err.value = `接口不可用：${(e as Error).message}`
  } finally {
    busy.value = false
  }
}
onMounted(load)
watch([cls, days], load)
watch(() => store.courseVersion, () => { void load(); void loadMail() })

// 成绩预警邮件：覆盖率 + 今日待发（只读预览，真发在后端 20:00 自动跑）
const mail = ref<Awaited<ReturnType<typeof api.notifyPreview>> | null>(null)
const cover = ref<Awaited<ReturnType<typeof api.notifyContacts>> | null>(null)
const mailErr = ref('')
async function loadMail() {
  mailErr.value = ''
  try {
    const [m, c] = await Promise.all([api.notifyPreview(cls.value), api.notifyContacts()])
    mail.value = m
    cover.value = c
  } catch (e) {
    mailErr.value = `预警接口不可用：${(e as Error).message}`
  }
}
onMounted(loadMail)
watch(cls, loadMail)

function maskMail(v: string) {
  const at = v.indexOf('@')
  if (at <= 1) return v || '—'
  return `${v.slice(0, Math.min(2, at))}***${v.slice(at)}`
}

function bandTone(k: string) {
  return k === '<60' ? '#c0392b' : k === '60-69' ? '#d68910' : k === '70-79' ? '#8a94a6'
    : k === '80-89' ? '#2f855a' : '#2b6cb0'
}
function typeTone(k: string) {
  return k === 'absent' ? '#c0392b' : k === 'leave' ? '#d68910' : '#7f8c8d'
}
function fmt(v: number | null | undefined, digits = 1) {
  return v === null || v === undefined ? '—' : v.toFixed(digits)
}
function delta(a: number, b: number) {
  const d = a - b
  return `${d >= 0 ? '+' : ''}${d.toFixed(2)}`
}
function partPct(v: number, full: number) {
  return Math.max(0, Math.min(100, (v / (full || 100)) * 100))
}

function summaryText() {
  const d = data.value
  if (!d) return ''
  const s = d.scores
  const top = d.risk.slice(0, 5).map(x => `${x.name}（${x.why.join('、')}）`).join('；')
  return [
    `学情分析 · ${d.range?.cls ?? ''} · 近 ${d.range?.days} 天`,
    `出勤率 ${d.attendance.kpi.rate}%（${d.attendance.kpi.sessions} 场 / 应到 ${d.attendance.kpi.expected} 人次 / 异常 ${d.attendance.kpi.abnormal} 人次，异常率 ${abnormalRate.value.toFixed(1)}%）`,
    `实操均分 ${s.avgPractice}，综合均分 ${s.avgTotal}（中位 ${s.median}，标准差 ${s.std}），及格率 ${s.passRate}%，项目完成度 ${(s.avgProject * 100).toFixed(0)}%`,
    `最高 ${s.max}（${s.maxName}）／最低 ${s.min}（${s.minName}）`,
    `预警 ${d.riskTotal} 人：${top || '无人触发预警'}`
  ].join('\n')
}

async function copySummary() {
  msg.value = ''
  try {
    await navigator.clipboard.writeText(summaryText())
    msg.value = '摘要已复制'
  } catch {
    msg.value = '剪贴板未授权，可手动选取复制'
  }
}

function exportRisk() {
  const rows = data.value?.risk ?? []
  if (!rows.length) return
  downloadCsv(
    `学情预警_${cls.value || '全部'}_${stamp()}.csv`,
    ['班级', '学号', '姓名', '综合总分', '实操均分', '出勤得分', '考勤异常次数', '预警原因'],
    rows.map(r => [r.className, r.id, r.name, r.total ?? '', r.practice ?? '',
      r.attendance ?? '', r.bad, r.why.join(' / ')])
  )
}
</script>

<template>
  <div class="phead">
    <h1>数据分析</h1>
    <p>出勤 · 实操 · 综合成绩 · 学情预警（只读，不改数据）｜出勤率=实到/应到，成绩取学生表总分</p>
  </div>

  <div class="bar">
    <div class="chips">
      <button :class="{ on: cls === '' }" @click="cls = ''">全部班级</button>
      <button v-for="c in classes" :key="c" :class="{ on: cls === c }" @click="cls = c">{{ c }}</button>
    </div>
    <div class="chips">
      <button v-for="d in DAYS" :key="d" :class="{ on: days === d }" @click="days = d">近 {{ d }} 天</button>
    </div>
    <div class="acts">
      <span v-if="busy" class="hint">读取中…</span>
      <button class="ghost" @click="copySummary">复制摘要</button>
      <button class="ghost" @click="exportRisk">导出预警表</button>
      <button class="ghost" @click="load">刷新</button>
    </div>
  </div>

  <p v-if="err" class="err">{{ err }}</p>
  <p v-if="msg" class="ok">{{ msg }}</p>

  <template v-if="data">
    <div class="kpi">
      <div class="kc">
        <b>{{ att?.kpi.rate ?? 0 }}<span class="u">%</span></b>
        <span>出勤率（近 {{ days }} 天）</span>
        <em>{{ att?.kpi.sessions ?? 0 }} 场 · 异常 {{ att?.kpi.abnormal ?? 0 }} 人次</em>
      </div>
      <div class="kc">
        <b>{{ fmt(data.scores.avgPractice) }}</b>
        <span>实操均分</span>
        <em>{{ data.scores.n }} 名学生</em>
      </div>
      <div class="kc">
        <b>{{ fmt(data.scores.avgTotal) }}</b>
        <span>综合均分</span>
        <em>中位 {{ fmt(data.scores.median) }} · 标准差 {{ fmt(data.scores.std) }}</em>
      </div>
      <div class="kc">
        <b>{{ data.scores.passRate }}<span class="u">%</span></b>
        <span>综合及格率</span>
        <em>最高 {{ fmt(data.scores.max) }} · 最低 {{ fmt(data.scores.min) }}</em>
      </div>
      <div class="kc">
        <b>{{ (data.scores.avgProject * 100).toFixed(0) }}<span class="u">%</span></b>
        <span>项目平均完成度</span>
        <em>分数 {{ fmt(data.scores.avgProject) }}</em>
      </div>
      <div class="kc">
        <b :class="{ warn: data.riskTotal }">{{ data.riskTotal }}</b>
        <span>预警学生</span>
        <em>占比 {{ data.scores.n ? (data.riskTotal / data.scores.n * 100).toFixed(1) : 0 }}%</em>
      </div>
    </div>

    <div class="grid2">
      <section class="card">
        <header><h2>出勤趋势</h2><small>近 14 场，柱内为出勤率</small></header>
        <div class="cols">
          <div v-for="t in trend" :key="t.id" class="col">
            <i class="v">{{ t.rate }}%</i>
            <div class="colbar"><div class="fill" :class="{ low: t.rate < 90 }" :style="{ height: t.rate + '%' }" /></div>
            <span>{{ t.date.slice(5) }}</span>
          </div>
          <p v-if="!trend.length" class="empty">区间内没有考勤场次</p>
        </div>
      </section>

      <section class="card">
        <header><h2>综合成绩分布</h2><small>人数 / 占比</small></header>
        <div class="bands">
          <div v-for="b in data.bands" :key="b.k" class="brow">
            <span class="bk">{{ b.k }}</span>
            <div class="btrack">
              <div class="bfill" :style="{ width: (b.v / bandMax * 100) + '%', background: bandTone(b.k) }" />
            </div>
            <span class="bv">{{ b.v }} 人 · {{ b.pct }}%</span>
          </div>
        </div>
        <div class="mini">
          <span>最高 <b>{{ fmt(data.scores.max) }}</b> {{ data.scores.maxName }}</span>
          <span>最低 <b>{{ fmt(data.scores.min) }}</b> {{ data.scores.minName }}</span>
          <span>中位 <b>{{ fmt(data.scores.median) }}</b></span>
          <span>标准差 <b>{{ fmt(data.scores.std) }}</b></span>
        </div>
      </section>
    </div>

    <div class="grid3">
      <section class="card">
        <header><h2>分项均分</h2><small>看分差落在哪一项</small></header>
        <div class="parts">
          <div v-for="p in data.parts" :key="p.k" class="prow">
            <span class="pk">{{ p.k }}</span>
            <div class="ptrack">
              <div class="pfill" :style="{ width: partPct(p.v, p.full) + '%' }" />
            </div>
            <span class="pv">{{ fmt(p.v, p.full === 2 ? 2 : 1) }}<em>/{{ p.full }}</em></span>
          </div>
        </div>
        <div class="foot2">
          <span v-if="classRank">年级排名 <b>{{ classRank }}</b></span>
          <span v-if="weakPart && cls">短板 <b>{{ weakPart.k }}</b></span>
          <span v-if="!cls">按得分率定位短板</span>
        </div>
      </section>

      <section class="card">
        <header><h2>出勤异常构成</h2><small>区间内人次</small></header>
        <div class="types">
          <div v-for="t in att?.types ?? []" :key="t.k" class="trow">
            <span class="tk">{{ t.label }}</span>
            <div class="ttrack">
              <div class="tfill" :style="{ width: (t.v / typeMax * 100) + '%', background: typeTone(t.k) }" />
            </div>
            <span class="tv">{{ t.v }}</span>
          </div>
          <p v-if="!(att?.types ?? []).length" class="empty">区间内无异常记录</p>
        </div>
        <div class="foot2">
          <span>异常率 <b>{{ abnormalRate.toFixed(1) }}%</b></span>
          <span>应到 {{ att?.kpi.expected ?? 0 }} 人次</span>
        </div>
      </section>

      <section class="card">
        <header><h2>考勤需关注</h2><small>异常次数排序</small></header>
        <ul class="todo">
          <li v-for="s in (att?.students ?? []).slice(0, 5)" :key="s.id">
            <b>{{ s.name }}</b>
            <span>{{ s.className }} · 异常 {{ s.count }} 次</span>
          </li>
          <li v-if="!(att?.students ?? []).length" class="none">区间内无人异常</li>
        </ul>
        <div class="foot2">
          <span>共 {{ (att?.students ?? []).length }} 人需关注<em v-if="(att?.students ?? []).length > 5">（显示前 5）</em></span>
        </div>
      </section>
    </div>

    <section class="card tcard">
      <header><h2>实操任务完成情况</h2><small>{{ data.taskNote || '提交率 / 均分 / 及格率' }}</small></header>
      <div class="tasks2">
        <div v-for="(half, hi) in [data.tasks.slice(0, Math.ceil(data.tasks.length / 2)), data.tasks.slice(Math.ceil(data.tasks.length / 2))]" :key="hi" class="tasks">
          <div class="thead">
            <span>任务</span><span>提交率</span><span>均分</span><span>及格率</span>
          </div>
          <div v-for="t in half" :key="t.k" class="trow2">
            <span class="tname">{{ t.k }}</span>
            <div class="ttrack sm">
              <div class="tfill blue" :style="{ width: t.cover + '%' }" />
              <i>{{ t.submitted ? `${t.cover}%（${t.submitted} 人）` : '未布置' }}</i>
            </div>
            <span class="tavg">{{ t.submitted ? fmt(t.avg) : '—' }}</span>
            <span class="tpass" :class="{ bad: t.submitted && t.pass < 80 }">{{ t.submitted ? t.pass + '%' : '—' }}</span>
          </div>
        </div>
      </div>
      <p v-if="!data.tasks.length" class="empty">暂无实操任务数据</p>
    </section>

    <div class="grid2 bottom">
      <section class="card">
        <header><h2>学情预警</h2><small>综合不及格 / 出勤低 / 实操低 / 项目滞后 / 考勤异常</small></header>
        <ul class="risk" style="margin-bottom: 10px">
          <li v-for="r in data.risk" :key="r.id" :class="r.sev === 2 ? 'r2' : 'r1'">
            <i class="dot" />
            <b>{{ r.name }}</b>
            <span class="tags"><em v-for="w in r.why" :key="w">{{ w }}</em></span>
            <span class="rt">总分 {{ fmt(r.total) }} · 实操 {{ fmt(r.practice) }} · 出勤 {{ fmt(r.attendance) }}</span>
          </li>
          <li v-if="!data.risk.length" class="none">当前范围内无预警学生</li>
        </ul>
        <p v-if="data.riskTotal > data.risk.length" class="foot">共 {{ data.riskTotal }} 人触发预警，列表按严重程度显示前 {{ data.risk.length }} 人，可导出完整清单。</p>
        <div class="rwhy">
          <div class="rwh">预警原因构成<em>按当前列表统计</em></div>
          <div v-for="w in riskWhy" :key="w.k" class="rwrow">
            <span class="rk">{{ w.k }}</span>
            <div class="rbar"><i :style="{ width: w.p + '%' }" /></div>
            <span class="rv">{{ w.v }}</span>
          </div>
        </div>
      </section>

      <section class="card">
        <template v-if="data.compare">
          <header><h2>本班 vs 年级</h2><small>{{ data.compare.cls }}</small></header>
          <div class="cmp">
            <div class="chead"><span>指标</span><span>本班</span><span>年级</span><span>差值</span></div>
            <div class="crow">
              <span>综合均分</span><b>{{ fmt(data.compare.mine.total) }}</b>
              <span>{{ fmt(data.compare.grade.total) }}</span>
              <em :class="{ neg: data.compare.mine.total < data.compare.grade.total }">
                {{ delta(data.compare.mine.total, data.compare.grade.total) }}
              </em>
            </div>
            <div class="crow">
              <span>实操均分</span><b>{{ fmt(data.compare.mine.practice) }}</b>
              <span>{{ fmt(data.compare.grade.practice) }}</span>
              <em :class="{ neg: data.compare.mine.practice < data.compare.grade.practice }">
                {{ delta(data.compare.mine.practice, data.compare.grade.practice) }}
              </em>
            </div>
            <div class="crow">
              <span>及格率</span><b>{{ data.compare.mine.pass }}%</b>
              <span>{{ data.compare.grade.pass }}%</span>
              <em :class="{ neg: data.compare.mine.pass < data.compare.grade.pass }">
                {{ delta(data.compare.mine.pass, data.compare.grade.pass) }}pt
              </em>
            </div>
            <div class="crow">
              <span>出勤率</span><b>{{ data.compare.mine.rate }}%</b>
              <span>{{ data.compare.grade.rate }}%<em class="dim">（年级）</em></span>
              <em :class="{ neg: data.compare.mine.rate < data.compare.grade.rate }">
                {{ delta(data.compare.mine.rate, data.compare.grade.rate) }}pt
              </em>
            </div>
            <p class="cn">本班 {{ data.compare.mine.n }} 人，年级 {{ data.compare.grade.n }} 人</p>
            <p class="insight">{{ compareNote }}</p>
          </div>
        </template>
        <template v-else>
          <header><h2>班级横向对比</h2><small>综合均分排序</small></header>
          <div class="ctab">
            <div v-for="c in data.byClass" :key="c.cls" class="ctrow">
              <div class="cleft">
                <b>{{ c.cls }}</b>
                <span>{{ c.n }} 人 · 出勤 {{ c.rate }}%</span>
              </div>
              <div class="cbars">
                <div class="cbar">
                  <span class="cl">实操</span>
                  <div class="ct"><i :style="{ width: c.practice + '%' }" /></div>
                  <em>{{ fmt(c.practice) }}</em>
                </div>
                <div class="cbar">
                  <span class="cl">综合</span>
                  <div class="ct"><i class="tot" :style="{ width: (c.total / totalMax * 100) + '%' }" /></div>
                  <em>{{ fmt(c.total) }}</em>
                </div>
              </div>
            </div>
            <p class="cn">全年级 {{ data.scores.n }} 人 · 综合均分 {{ fmt(data.scores.avgTotal) }} · 及格率 {{ data.scores.passRate }}%</p>
          </div>
        </template>
      </section>
    </div>

    <section class="card mailcard">
      <header>
        <h2>成绩预警邮件</h2>
        <div class="mright">
          <small>每晚 {{ mail?.hour || '20' }}:00 自动发 · 同一原因 {{ mail?.dedupeDays || 7 }} 天内不重复</small>
          <button class="mbtn" @click="loadMail">刷新</button>
        </div>
      </header>
      <p v-if="mailErr" class="empty">{{ mailErr }}</p>
      <template v-else>
        <div class="mgrid">
          <div class="mstat">
            <span class="mk">邮箱覆盖</span>
            <b>{{ cover?.withEmail ?? '—' }}<em>/ {{ cover?.total ?? '—' }}</em></b>
            <span class="mn">缺 {{ cover?.missing ?? '—' }} 人</span>
          </div>
          <div class="mstat">
            <span class="mk">今日待发</span>
            <b>{{ mail?.queue ?? '—' }}<em>封</em></b>
            <span class="mn">近 7 天已发过 {{ mail?.skipped?.recent ?? 0 }} 人被跳过</span>
          </div>
          <div class="mstat">
            <span class="mk">预警总人数</span>
            <b>{{ (mail?.queue ?? 0) + (mail?.skipped?.recent ?? 0) + (mail?.skipped?.noEmail ?? 0) }}<em>人</em></b>
            <span class="mn">其中 {{ mail?.skipped?.noEmail ?? 0 }} 人没邮箱</span>
          </div>
          <div class="mstat">
            <span class="mk">发信通道</span>
            <b :class="mail?.ready ? 'ok' : 'no'">{{ mail?.ready ? '已就绪' : '未配置' }}</b>
            <span class="mn">{{ mail?.ready ? (mail?.smtpUser || 'QQ 邮箱') : 'notify.env 待填授权码' }}</span>
          </div>
        </div>

        <div v-if="mail?.items?.length" class="mlist">
          <div v-for="it in mail.items.slice(0, 8)" :key="it.sid" class="mrow">
            <div class="mwho">
              <b>{{ it.name }}</b>
              <span>{{ it.className }} · {{ maskMail(it.email) }}</span>
            </div>
            <div class="mtags">
              <em v-for="a in it.alerts" :key="a.code" :class="a.level">{{ a.label }}</em>
            </div>
            <span class="mtot">{{ fmt(it.total, 2) }}</span>
          </div>
          <p v-if="mail.items.length > 8" class="cn">还有 {{ mail.items.length - 8 }} 人待发，完整清单见接口 /notify/preview</p>
        </div>
        <p v-else class="empty">
          当前没有待发预警{{ mail?.ready ? '' : '；先把 notify.env 的邮箱授权码填上，再导入学生邮箱' }}
        </p>
      </template>
    </section>
  </template>
</template>

<style scoped>
.phead { margin-bottom: 18px; }
.phead h1 { margin: 0; font-size: 22px; letter-spacing: 0.3px; }
.phead p { margin: 4px 0 0; font-size: 12px; color: var(--ink3); }
.bar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
.chips { display: flex; gap: 6px; flex-wrap: wrap; }
.chips button { border: 1px solid #dde3ea; background: #fff; color: #4b5563; padding: 4px 10px; border-radius: 14px; font-size: 12px; cursor: pointer; }
.chips button.on { background: #1f6feb; border-color: #1f6feb; color: #fff; }
.acts { margin-left: auto; display: flex; gap: 6px; align-items: center; }
.ghost { border: 1px solid #dde3ea; background: #fff; color: #1f6feb; padding: 4px 10px; border-radius: 6px; font-size: 12px; cursor: pointer; }
.hint { color: #7b8794; font-size: 12px; }
.err { color: #c0392b; font-size: 12px; background: #fdf0ef; padding: 8px 10px; border-radius: 6px; }
.ok { color: #2f855a; font-size: 12px; }
.kpi { display: grid; grid-template-columns: repeat(6, 1fr); gap: 10px; margin-bottom: 12px; }
.kc { background: #fff; border: 1px solid #e6ebf1; border-radius: 10px; padding: 10px 12px; display: flex; flex-direction: column; gap: 2px; }
.kc b { font-size: 22px; color: #16202c; line-height: 1.1; }
.kc b.warn { color: #c0392b; }
.kc .u { font-size: 12px; margin-left: 2px; color: #7b8794; }
.kc span { font-size: 12px; color: #4b5563; }
.kc em { font-size: 11px; color: #97a1ad; font-style: normal; }
.grid2 { display: grid; grid-template-columns: 1.05fr 1fr; gap: 18px; margin-bottom: 18px; }
.tcard { margin-bottom: 18px; }.grid3 { display: grid; grid-template-columns: 1.15fr 1fr 0.95fr; gap: 18px; margin-bottom: 18px; }
.grid2.bottom { align-items: stretch; }
.grid2.bottom > .card { height: auto; min-height: 400px; }
.card { background: #fff; border: 1px solid #e6ebf1; border-radius: 10px; padding: 14px 16px 16px; display: flex; flex-direction: column; }
.card header { display: flex; align-items: baseline; justify-content: space-between; margin-bottom: 10px; }
.card h2 { font-size: 14px; margin: 0; color: #16202c; }
.card small { font-size: 11px; color: #97a1ad; }
.cols { display: flex; gap: 8px; align-items: flex-end; min-height: 150px; }
.col { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 3px; }
.col .v { font-style: normal; font-size: 10px; color: #4b5563; }
.colbar { width: 100%; max-width: 26px; height: 110px; background: #f2f5f9; border-radius: 4px; display: flex; align-items: flex-end; }
.fill { width: 100%; background: #2f9e63; border-radius: 4px; }
.fill.low { background: #d68910; }
.col span { font-size: 10px; color: #97a1ad; }
.bands { display: flex; flex-direction: column; gap: 6px; }
.brow, .prow, .trow, .crow { display: grid; align-items: center; gap: 8px; }
.brow { grid-template-columns: 52px 1fr 92px; }
.bk { font-size: 12px; color: #4b5563; }
.btrack { height: 12px; background: #f2f5f9; border-radius: 6px; overflow: hidden; }
.bfill { height: 100%; border-radius: 6px; min-width: 2px; }
.bv { font-size: 11px; color: #4b5563; text-align: right; }
.mini { display: grid; grid-template-columns: repeat(2, 1fr); gap: 4px 10px; margin-top: 10px; padding-top: 8px; border-top: 1px dashed #e6ebf1; }
.mini span { font-size: 11px; color: #7b8794; }
.mini b { color: #16202c; }
.parts, .types { display: flex; flex-direction: column; gap: 8px; }
.prow { grid-template-columns: 64px 1fr 78px; }
.pk, .tk { font-size: 12px; color: #4b5563; }
.ptrack, .ttrack { height: 10px; background: #f2f5f9; border-radius: 5px; overflow: hidden; }
.pfill { height: 100%; background: #1f6feb; border-radius: 5px; }
.pv { font-size: 12px; text-align: right; color: #16202c; }
.pv em { font-size: 10px; color: #97a1ad; font-style: normal; }
.trow { grid-template-columns: 74px 1fr 60px; }
.tfill { height: 100%; border-radius: 5px; }
.tv { font-size: 11px; text-align: right; color: #4b5563; }
.sub { margin-top: 12px; padding-top: 8px; border-top: 1px dashed #e6ebf1; }
.sub h3 { font-size: 12px; margin: 0 0 6px; color: #16202c; }
.todo { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.todo li { display: flex; justify-content: space-between; font-size: 12px; }
.todo span { color: #97a1ad; }
.tasks { display: flex; flex-direction: column; }
.tasks2 { display: grid; grid-template-columns: 1fr 1fr; gap: 0 30px; }
.foot { font-size: 11px; color: #97a1ad; margin: 6px 0 0; }
.foot2 { display: flex; gap: 16px; flex-wrap: wrap; margin-top: auto; padding-top: 10px; border-top: 1px dashed #e6ebf1; font-size: 11px; color: #7b8794; }
.foot2 b { color: #1f6feb; font-weight: 600; }
.thead, .trow2 { display: grid; grid-template-columns: 1.5fr 1fr 66px 66px; gap: 10px; align-items: center; padding: 9px 0; border-bottom: 1px solid #f2f5f9; }
.thead { font-size: 11px; color: #97a1ad; padding-top: 2px; }
.trow2:last-child { border-bottom: none; }
.thead { font-size: 11px; color: #97a1ad; }
.tname { font-size: 12px; color: #4b5563; }
.ttrack.sm { position: relative; height: 14px; }
.tfill.blue { background: #7aa5e8; }
.ttrack.sm i { position: absolute; left: 6px; top: 1px; font-style: normal; font-size: 10px; color: #16202c; }
.tavg { font-size: 12px; text-align: right; }
.tpass { font-size: 12px; text-align: right; color: #2f855a; }
.tpass.bad { color: #c0392b; }
.risk { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; flex: none; max-height: 246px; overflow: auto; }
.risk li { display: grid; grid-template-columns: 8px 58px 1fr auto; gap: 8px; align-items: center; font-size: 12px; padding: 6px 0; border-bottom: 1px solid #f2f5f9; flex: none; }
.risk .dot { width: 7px; height: 7px; border-radius: 50%; background: #d68910; }
.risk .r2 .dot { background: #c0392b; }
.risk .rt { color: #7b8794; font-size: 11px; white-space: nowrap; }
.tags { display: flex; gap: 4px; flex-wrap: wrap; min-width: 0; }
.tags em { font-style: normal; font-size: 10px; background: #fff3f2; color: #b03a2e; padding: 1px 6px; border-radius: 8px; }
.r1 .tags em { background: #fdf6e7; color: #9a6a12; }
.cmp { display: flex; flex-direction: column; gap: 4px; flex: 1; min-height: 0; }
.cmp .crow { flex: 1; }
.chead, .crow { display: grid; grid-template-columns: 1fr 72px 72px 64px; gap: 6px; font-size: 12px; align-items: center; }
.chead { color: #97a1ad; font-size: 11px; padding-bottom: 4px; border-bottom: 1px solid #f2f5f9; }
.crow { padding: 4px 0; border-bottom: 1px solid #f2f5f9; }
.crow span:first-child { color: #4b5563; }
.crow b { color: #16202c; }
.crow em { font-style: normal; color: #2f855a; }
.crow em.neg { color: #c0392b; }
.crow .dim { color: #97a1ad; font-size: 10px; margin-left: 2px; }
.cn { font-size: 11px; color: #97a1ad; margin: 6px 0 0; }
.ctab { display: flex; flex-direction: column; flex: 1; min-height: 0; }
.ctrow { display: grid; grid-template-columns: 148px 1fr; gap: 14px; align-items: center; padding: 10px 0; border-bottom: 1px dashed #eef1f5; flex: 1; }
.ctrow:last-of-type { border-bottom: none; }
.cleft { display: flex; flex-direction: column; gap: 2px; }
.cleft b { font-size: 12.5px; color: #16202c; }
.cleft span { font-size: 11px; color: #97a1ad; }
.cbars { display: flex; flex-direction: column; gap: 7px; }
.cbar { display: grid; grid-template-columns: 30px 1fr 34px; gap: 8px; align-items: center; font-size: 11px; }
.cbar .cl { color: #7b8794; }
.cbar .ct { height: 8px; background: #f2f5f9; border-radius: 4px; overflow: hidden; }
.cbar .ct i { display: block; height: 100%; background: linear-gradient(90deg, #9cc3f7, #1f6feb); border-radius: 4px; }
.cbar .ct i.tot { background: linear-gradient(90deg, #8ecfae, #2f855a); }
.cbar em { font-style: normal; text-align: right; color: #16202c; font-variant-numeric: tabular-nums; }
.empty, .none { font-size: 12px; color: #97a1ad; }
@media (max-width: 1100px) { .kpi { grid-template-columns: repeat(3, 1fr); } .grid2 { grid-template-columns: 1fr; } }
.insight { margin: 10px 0 0; padding: 9px 11px; background: #f7f9fc; border-left: 3px solid #1f6feb; border-radius: 6px; font-size: 11.5px; line-height: 1.65; color: #4b5563; }
.cmp .cn { margin-top: auto; }/* 预警原因构成：贴底补齐，避免预警人少时整卡留白 */
.rwhy { margin-top: auto; padding-top: 10px; border-top: 1px dashed #e6ebf1; flex: none; }
.rwh { display: flex; justify-content: space-between; align-items: baseline; font-size: 11px; color: #4b5563; margin-bottom: 5px; }
.rwh em { font-style: normal; font-size: 10.5px; color: #97a1ad; }
.rwrow { display: grid; grid-template-columns: 92px 1fr 26px; gap: 8px; align-items: center; padding: 3px 0; font-size: 11px; }
.rk { color: #7b8794; }
.rbar { height: 7px; background: #f2f5f9; border-radius: 4px; overflow: hidden; }
.rbar i { display: block; height: 100%; background: linear-gradient(90deg, #f2c48a, #d68910); border-radius: 4px; }
.rv { text-align: right; color: #16202c; font-variant-numeric: tabular-nums; }
.grid2.bottom > .card { height: auto; min-height: 400px; }

/* —— 手机 / 窄屏：单列堆叠，指标两列，间距同步收紧但留呼吸 —— */
@media (max-width: 900px) {
  .phead { margin-bottom: 12px; }
  .phead h1 { font-size: 20px; }
  .phead p { font-size: 11.5px; }
  .bar { gap: 8px; margin-bottom: 10px; }
  .chips button { padding: 5px 9px; font-size: 11.5px; }
  .acts { width: 100%; margin-left: 0; }
  .acts .ghost { flex: 1; text-align: center; }
  .kpi { grid-template-columns: repeat(2, 1fr); gap: 8px; margin-bottom: 12px; }
  .kc { padding: 9px 11px; }
  .kc b { font-size: 19px; }
  .grid2, .grid3 { grid-template-columns: 1fr; gap: 12px; margin-bottom: 12px; }
  .grid2.bottom > .card { min-height: 0; }
  .card { padding: 12px 13px 14px; }
  .card header { margin-bottom: 8px; }
  .card header small { display: none; }
  .tasks2 { grid-template-columns: 1fr; gap: 0; }
  .tasks2 .tasks + .tasks .thead { display: none; }
  .thead, .trow2 { grid-template-columns: 1.35fr 1fr 46px 46px; gap: 7px; padding: 8px 0; }
  .tname { font-size: 11.5px; }
  .risk { max-height: none; }
  .risk li { grid-template-columns: 7px 52px 1fr; row-gap: 4px; }
  .risk .rt { grid-column: 2 / -1; font-size: 11px; color: var(--ink3); }
  .chead, .crow { grid-template-columns: 1fr 58px 58px 52px; gap: 5px; font-size: 11.5px; }
  .ctrow { grid-template-columns: 96px 1fr; gap: 10px; }
  .insight { font-size: 11.5px; }
  /* 14 根柱在窄屏放不下：给每根最小宽度，横向滑动看全 */
  .cols { overflow-x: auto; min-height: 0; padding-bottom: 4px; gap: 6px; max-width: 100%; }
  .grid2 > .card, .grid3 > .card { min-width: 0; }
  .col { flex: 0 0 38px; }
  .foot2 { flex-direction: column; gap: 4px; }
  .todo li { gap: 10px; }
  .todo span { white-space: nowrap; }
}
/* ---------- 成绩预警邮件 ---------- */
.mailcard { margin-top: 0; }
.mright { display: flex; align-items: center; gap: 10px; }
.mbtn {
  height: 26px; padding: 0 10px; border-radius: 13px; cursor: pointer;
  border: 1px solid #e6ebf1; background: #fff; color: #5b6b7c; font-size: 11.5px;
}
.mbtn:hover { border-color: #2f6bff; color: #2f6bff; }
.mgrid {
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px;
  padding: 12px 0 4px; border-top: 1px dashed #e6ebf1; margin-top: 2px;
}
.mstat { display: flex; flex-direction: column; gap: 3px; }
.mk { font-size: 11px; color: #97a1ad; }
.mstat b { font-size: 19px; font-weight: 700; color: #16202c; line-height: 1.2; }
.mstat b em { font-size: 11px; font-weight: 400; color: #97a1ad; margin-left: 3px; font-style: normal; }
.mstat b.ok { color: #1f8a5b; font-size: 15px; }
.mstat b.no { color: #b7791f; font-size: 15px; }
.mn { font-size: 11px; color: #97a1ad; }

.mlist { margin-top: 8px; border-top: 1px dashed #e6ebf1; padding-top: 6px; }
.mrow { display: flex; align-items: center; gap: 12px; padding: 6px 0; border-bottom: 1px solid #f2f5f9; }
.mrow:last-child { border-bottom: 0; }
.mwho { display: flex; flex-direction: column; min-width: 168px; }
.mwho b { font-size: 12.5px; color: #16202c; }
.mwho span { font-size: 11px; color: #97a1ad; }
.mtags { display: flex; gap: 6px; flex: 1; flex-wrap: wrap; }
.mtags em {
  font-style: normal; font-size: 11px; padding: 2px 7px; border-radius: 8px;
  background: #fdf3e3; color: #a35b05;
}
.mtags em.fail { background: #fdecea; color: #b42318; }
.mtot { font-size: 12.5px; font-weight: 600; color: #16202c; font-variant-numeric: tabular-nums; }
</style>











