<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '@/adapters/api'
import type { StudentAccountRow } from '@/adapters/api'
import { useWorkbench } from '@/stores/workbench'
const store = useWorkbench()

const accounts = ref<StudentAccountRow[]>([])
const stats = ref({ total: 0, none: 0, init: 0, changed: 0 })
const cls = ref('')
const kw = ref('')
const loading = ref(false)
const busy = ref('')
const note = ref('')
const err = ref('')

const classes = computed(() => Array.from(new Set(accounts.value.filter(a => !a.isTest).map(a => a.className))).sort())
const rows = computed(() => {
  const k = kw.value.trim().toLowerCase()
  return accounts.value.filter(a => {
    if (a.isTest) return !cls.value
    if (cls.value && a.className !== cls.value) return false
    if (!k) return true
    return a.sid.toLowerCase().includes(k) || a.name.toLowerCase().includes(k)
  })
})
const limit = ref(40)
const visible = computed(() => rows.value.slice(0, limit.value))
const rest = computed(() => Math.max(0, rows.value.length - limit.value))
watch(kw, () => { limit.value = 40 })

const stateText = (s: StudentAccountRow['state']) =>
  s === 'none' ? '未开通' : s === 'init' ? '初始密码' : '已改密'
const stateTone = (s: StudentAccountRow['state']) =>
  s === 'none' ? 'off' : s === 'init' ? 'init' : 'on'

async function load() {
  loading.value = true
  err.value = ''
  try {
    const r = await api.studentAccounts(cls.value)
    accounts.value = r.accounts
    stats.value = r.stats
  } catch {
    err.value = '账号台账读取失败，请确认后端已启动'
  } finally {
    loading.value = false
  }
}

async function initAll() {
  const scope = cls.value || '全部班级'
  if (!window.confirm(`为「${scope}」中还没账号的学生开通初始密码 scsh1234？\n已改过密码的学生不会被覆盖。`)) return
  busy.value = 'init'
  note.value = ''
  try {
    const r = await api.studentAccountsInit(cls.value)
    note.value = r.created
      ? `已开通 ${r.created} 个账号，初始密码 ${r.initPwd}，学生首次登录须改密`
      : '没有需要开通的账号，全部学生都已初始化'
    await load()
  } catch {
    err.value = '批量开通失败，请稍后重试'
  } finally {
    busy.value = ''
  }
}

async function reset(row: StudentAccountRow) {
  if (!window.confirm(`把「${row.name}（${row.sid}）」的密码重置为 scsh1234？\n该学生下次登录会被要求重新设置密码。`)) return
  busy.value = row.sid
  note.value = ''
  try {
    const r = await api.studentAccountReset(row.sid)
    if (!r.ok) { err.value = r.error || '重置失败'; return }
    note.value = `已将 ${row.name}（${row.sid}）重置为初始密码 scsh1234`
    await load()
  } catch {
    err.value = '重置失败，请稍后重试'
  } finally {
    busy.value = ''
  }
}

function pickClass(c: string) {
  cls.value = c
  limit.value = 40
  void load()
}

onMounted(load)
watch(() => store.courseVersion, () => { cls.value = ''; void load() })
</script>

<template>
  <section class="acct">
    <header class="head">
      <div>
        <p class="eyebrow">学生端 · 账号管理</p>
        <h1>学生账号与密码</h1>
        <p class="sub">账号就是学号，初始密码统一 <b>scsh1234</b>；学生第一次登录必须改成自己的密码。忘记密码时，在这里一键重置。</p>
      </div>
      <button class="primary" :disabled="busy === 'init' || loading" @click="initAll">
        {{ busy === 'init' ? '开通中…' : (cls ? `为 ${cls} 批量开通` : '为全部班级批量开通') }}
      </button>
    </header>

    <div class="kpis">
      <div class="kpi"><p class="k">在册学生</p><p class="v">{{ stats.total }}</p><p class="d">人</p></div>
      <div class="kpi"><p class="k">未开通</p><p class="v off">{{ stats.none }}</p><p class="d">还没建账号，无法登录</p></div>
      <div class="kpi"><p class="k">初始密码</p><p class="v init">{{ stats.init }}</p><p class="d">已开通但还没改密</p></div>
      <div class="kpi"><p class="k">已改密</p><p class="v on">{{ stats.changed }}</p><p class="d">学生已设置自己的密码</p></div>
    </div>

    <div class="toolbar">
      <div class="chips">
        <button class="chip" :class="{ on: !cls }" @click="pickClass('')">全部</button>
        <button v-for="c in classes" :key="c" class="chip" :class="{ on: cls === c }" @click="pickClass(c)">{{ c }}</button>
      </div>
      <input v-model="kw" class="search" placeholder="搜学号 / 姓名" />
    </div>

    <p v-if="note" class="note ok">{{ note }}</p>
    <p v-if="err" class="note bad">{{ err }}</p>

    <div class="tablewrap">
      <table>
        <thead>
          <tr><th>学号</th><th>姓名</th><th>班级</th><th>账号状态</th><th class="r">操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="r in visible" :key="r.sid" :class="{ test: r.isTest }">
            <td class="sid">{{ r.sid }}</td>
            <td>{{ r.name }}<span v-if="r.isTest" class="badge">测试</span></td>
            <td class="cls">{{ r.className }}</td>
            <td><span class="pill" :class="stateTone(r.state)">{{ stateText(r.state) }}</span></td>
            <td class="r">
              <button class="link" :disabled="busy === r.sid" @click="reset(r)">
                {{ busy === r.sid ? '重置中…' : '重置密码' }}
              </button>
            </td>
          </tr>
          <tr v-if="!rows.length"><td colspan="5" class="empty">{{ loading ? '读取中…' : '没有匹配的学生' }}</td></tr>
        </tbody>
      </table>
    </div>

    <div v-if="rest" class="more">
      <button class="morebtn" @click="limit += 40">再显示 40 条（剩余 {{ rest }}）</button>
      <span class="count">共 {{ rows.length }} 条，已显示 {{ visible.length }} 条</span>
    </div>

    <footer class="foot">
      <p>重置后密码变回 <b>scsh1234</b>，学生下次登录会再次强制改密；教师端看不到学生当前密码（数据库只存加密后的摘要）。</p>
      <p>学生入口：<a href="/student.html" target="_blank" rel="noopener">/student.html</a> · 调试账号 <b>TEST001</b> / <b>scsh1234</b></p>
    </footer>
  </section>
</template>

<style scoped>
.acct { padding: 26px 30px 40px; }
.head { display: flex; align-items: flex-start; justify-content: space-between; gap: 24px; }
.eyebrow { margin: 0 0 8px; font-size: 12px; letter-spacing: 1px; color: var(--brand, #2F6DE0); font-weight: 700; }
.head h1 { margin: 0; font-size: 26px; font-weight: 900; letter-spacing: -0.5px; color: var(--ink, #0F2C4C); }
.sub { margin: 10px 0 0; max-width: 660px; font-size: 13px; line-height: 1.7; color: var(--ink-3, #6B7A90); }
.sub b, .foot b { color: var(--ink-2, #35455C); letter-spacing: 0.5px; }
.primary {
  flex: none;
  height: 40px;
  padding: 0 18px;
  border: 0;
  border-radius: 10px;
  background: linear-gradient(135deg, #2F6DE0, #1F54BC);
  color: #fff;
  font-size: 13px;
  font-weight: 700;
  box-shadow: 0 8px 18px rgba(47, 109, 224, 0.22);
}
.primary:disabled { opacity: 0.6; }

.kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin: 22px 0 18px; }
.kpi { padding: 16px 18px 14px; background: #fff; border: 1px solid var(--line, #E6ECF4); border-radius: 14px; box-shadow: 0 6px 18px rgba(15, 44, 76, 0.04); }
.kpi .k { margin: 0; font-size: 12px; color: var(--ink-3, #6B7A90); }
.kpi .v { margin: 6px 0 0; font-size: 28px; font-weight: 900; line-height: 1; color: var(--ink, #0F2C4C); font-variant-numeric: tabular-nums; }
.kpi .v.off { color: #C0392B; }
.kpi .v.init { color: #C77700; }
.kpi .v.on { color: #1F8A5B; }
.kpi .d { margin: 6px 0 0; font-size: 11.5px; color: #97A3B4; }

.toolbar { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 12px; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip { height: 30px; padding: 0 12px; border: 1px solid var(--line, #E6ECF4); border-radius: 999px; background: #fff; color: var(--ink-3, #6B7A90); font-size: 12.5px; }
.chip.on { border-color: #2F6DE0; background: rgba(47, 109, 224, 0.08); color: #2F6DE0; font-weight: 700; }
.search { width: 220px; height: 34px; padding: 0 12px; border: 1px solid var(--line, #E6ECF4); border-radius: 9px; background: #fff; font-size: 13px; outline: none; }
.search:focus { border-color: #2F6DE0; }

.note { margin: 0 0 10px; padding: 9px 12px; border-radius: 9px; font-size: 12.5px; }
.note.ok { background: #EDF8F1; color: #1F8A5B; }
.note.bad { background: #FDEEEC; color: #C0392B; }

.tablewrap { background: #fff; border: 1px solid var(--line, #E6ECF4); border-radius: 14px; overflow: hidden; box-shadow: 0 8px 22px rgba(15, 44, 76, 0.05); }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 11px 16px; text-align: left; font-size: 13px; border-top: 1px solid #F1F4F9; }
th { border-top: 0; background: #FAFBFD; color: var(--ink-3, #6B7A90); font-weight: 600; font-size: 12px; letter-spacing: 0.5px; }
td { color: var(--ink, #0F2C4C); }
td.sid { font-variant-numeric: tabular-nums; letter-spacing: 0.4px; }
td.cls { color: var(--ink-3, #6B7A90); }
tr.test { background: #FFFDF6; }
.badge { margin-left: 6px; padding: 1px 6px; border-radius: 5px; background: #FFF1CC; color: #9A6A00; font-size: 10.5px; }
.pill { display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700; }
.pill.off { background: #FDEEEC; color: #C0392B; }
.pill.init { background: #FFF5E2; color: #B87200; }
.pill.on { background: #EDF8F1; color: #1F8A5B; }
.link { border: 0; background: transparent; color: #2F6DE0; font-size: 12.5px; padding: 2px 0; }
.link:disabled { color: #97A3B4; }
.r { text-align: right; }
.empty { padding: 26px; text-align: center; color: #97A3B4; font-size: 13px; }

.more { display: flex; align-items: center; gap: 14px; padding: 14px 4px 0; }
.morebtn { height: 32px; padding: 0 16px; border: 1px solid var(--line, #E6ECF4); border-radius: 999px; background: #fff; color: #2F6DE0; font-size: 12.5px; }
.count { font-size: 12px; color: #97A3B4; }

.foot { margin-top: 16px; }
.foot p { margin: 0 0 6px; font-size: 12px; color: #97A3B4; line-height: 1.7; }
.foot a { color: #2F6DE0; }

@media (max-width: 980px) {
  .acct { padding: 18px 16px 30px; }
  .head { flex-direction: column; }
  .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .toolbar { flex-direction: column; align-items: stretch; }
  .search { width: 100%; }
  th, td { padding: 9px 10px; }
  td.cls { display: none; }
  th:nth-child(3) { display: none; }
}
</style>
