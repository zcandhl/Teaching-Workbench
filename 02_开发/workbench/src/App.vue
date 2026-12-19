<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { MOBILE_ALLOWED, NAV_ITEMS, scopeOf } from '@/router/nav'
import NavIcon from '@/components/NavIcon.vue'
import AgentDock from '@/components/AgentDock.vue'
import CourseManager from '@/components/CourseManager.vue'
import { useIsMobile } from '@/composables/useIsMobile'
import { useWorkbench } from '@/stores/workbench'
import { api } from '@/adapters/api'

const route = useRoute()
const isMobile = useIsMobile()
const store = useWorkbench()
const dockOpen = ref(false)
/* 课程管理弹窗 + 顶栏三级下拉（学期 / 课程 / 班级） */
const courseOpen = ref(false)
/* 当前页作用域：课程页才显示课程下拉，周报/专业/今日按各自维度展示 */
const scope = computed(() => scopeOf(route.path))
const scopeText = computed(() => {
  if (scope.value === 'internship') return '计算机网络技术 · 岗位实习'
  if (scope.value === 'profession') return route.path === '/prep' ? '备课资源 · 教师维度' : '计算机网络技术专业'
  if (scope.value === 'term') return '全学期 · 含全部课程'
  return ''
})

function onCourse(e: Event) {
  store.selectCourse((e.target as HTMLSelectElement).value)
}

/* 顶栏全局同步：一次把考勤场次、成绩三块从飞书刷进本地库 */
const syncAt = ref('')
const syncMs = ref(0)
const syncOk = ref<boolean | null>(null)
const syncNote = ref('')
const syncBusy = ref(false)
const syncText = computed(() => (syncAt.value ? `数据同步于 ${syncAt.value}` : '数据待同步'))

async function loadSync() {
  try {
    const r = await api.syncStatus()
    syncAt.value = r.atText
    syncMs.value = r.ms
    syncOk.value = r.ok
    syncNote.value = r.note || ''
  } catch {
    /* 状态读不到不影响页面数据 */
  }
}

async function syncAll() {
  if (syncBusy.value) return
  syncBusy.value = true
  try {
    const r = await api.syncRun()
    syncAt.value = r.atText
    syncMs.value = r.ms
    syncOk.value = r.ok
    syncNote.value = r.note || ''
    window.location.reload()          // 数据源已换新，整页重载一次最稳（本地库读毫秒级）
  } catch {
    syncOk.value = false
    syncNote.value = '同步失败：接口不可用'
  } finally {
    syncBusy.value = false
  }
}

let ready = false
const groups = computed(() => Array.from(new Set(NAV_ITEMS.map(i => i.group))))
const isActive = (path: string) => route.path === path
const isLogin = computed(() => route.path === '/login')

function bootstrap() {
  if (ready || isLogin.value || !localStorage.getItem('wb_teacher_token')) return
  ready = true
  void store.load()
  void loadSync()
  window.setInterval(() => void loadSync(), 60_000)
}

onMounted(bootstrap)
watch(isLogin, () => bootstrap())

function logout() {
  localStorage.removeItem('wb_teacher_token')
  localStorage.removeItem('wb_teacher_must_change')
  localStorage.removeItem('wb_teacher_name')
  location.hash = '#/login'
}

const mobileTabs = NAV_ITEMS.filter(i => MOBILE_ALLOWED.includes(i.path)).map(i => ({
  ...i,
  short: i.label
    .replace('今日驾驶舱', '今日')
    .replace('课堂考勤', '考勤')
    .replace('过程性成绩', '成绩')
    .replace('数据分析', '分析')
    .replace('课时核算', '课时')
    .replace('岗位实习周报', '周报')
    .replace('专业建设', '建设')
    .replace('备课资源', '备课')
}))
</script>

<template>
  <div class="app">
    <router-view v-if="isLogin" />
    <header v-if="!isLogin" class="topbar">
      <div class="brandmark"></div>
      <div class="brand">教师工作台<span>TEACHING DESK</span></div>

      <!-- 顶栏上下文按页面作用域收口：
           课程页 → 学期 / 课程 / 班级；今日 → 全学期；周报 → 专业；建设备课 → 专业/教师 -->
      <div class="ctx">
        <span class="term" :title="store.currentCourse?.term_id || ''">{{ store.termName }}</span>
        <span class="sepline"></span>

        <template v-if="scope === 'course'">
          <select class="sel" :value="store.courseId" title="切换课程（对应一个飞书 base）" @change="onCourse">
            <option v-if="!store.courses.length" value="">课程加载中…</option>
            <option v-for="c in store.courses" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select>
          <button v-if="!isMobile" class="manage" type="button" @click="courseOpen = true">课程管理</button>
        </template>

        <span v-else class="badge" :class="scope">{{ scopeText }}</span>
      </div>
      <div class="src" :class="store.dataSource" :title="store.dataNote">
        <i></i>{{ store.dataSource === 'chaoxing' ? '实时' : store.dataSource === 'lark' ? '飞书' : store.dataSource === 'db' ? '本地库' : store.dataSource === 'snapshot' ? '缓存' : '模拟' }}
      </div>
      <div v-if="store.dataAt" class="dataat" :title="`数据取回时间 ${store.dataAt}`">
        数据 {{ store.dataAt }}
      </div>
      <div class="sp"></div>
      <div class="synczone">
        <span class="syncat" :class="{ bad: syncOk === false }" :title="syncNote">{{ syncText }}</span>
        <button class="syncbtn" :disabled="syncBusy" @click="syncAll">
          {{ syncBusy ? '同步中…' : '同步数据' }}
        </button>
      </div>
      <a class="stulink" href="/student.html" target="_blank" rel="noopener" title="学生手机端入口（只读本人成绩）">学生端 ↗</a>
      <button class="quit" type="button" title="退出教师账号" @click="logout">退出</button>
      <div v-if="!isMobile" class="searcher">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="11" cy="11" r="7" /><path d="M20 20l-4-4" />
        </svg>
        搜索班级 / 学生 / 材料
        <kbd>⌘K</kbd>
      </div>
      <button class="dockbtn" title="把当前页面打包成指令，交给豆包执行" @click="dockOpen = true">
        <span class="dot"></span>交给豆包
      </button>
    </header>

    <AgentDock v-if="!isLogin" v-model:open="dockOpen" />
    <CourseManager v-if="!isLogin" :open="courseOpen" @close="courseOpen = false" />

    <div v-if="!isLogin" class="shell">
      <nav v-if="!isMobile" class="nav">
        <template v-for="g in groups" :key="g">
          <div class="navline">{{ g }}</div>
          <router-link
            v-for="item in NAV_ITEMS.filter(i => i.group === g)"
            :key="item.path"
            :to="item.path"
            class="navitem"
            :class="{ on: isActive(item.path) }"
          >
            <span class="ico"><NavIcon :name="item.icon" /></span>{{ item.label }}
            <span v-if="item.badge" class="cnt">{{ item.badge }}</span>
          </router-link>
        </template>
      </nav>

      <main class="main">
        <router-view v-slot="{ Component }">
          <transition name="fade" mode="out-in">
            <component :is="Component" />
          </transition>
        </router-view>
      </main>
    </div>

    <nav v-if="!isLogin && isMobile" class="mnav">
      <router-link
        v-for="t in mobileTabs"
        :key="t.path"
        :to="t.path"
        :class="{ on: isActive(t.path) }"
      >
        <NavIcon :name="t.icon" />
        {{ t.short }}
      </router-link>
    </nav>
  </div>
</template>

<style scoped>
.app { min-height: 100vh; }

.brandmark {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  flex: 0 0 28px;
  background: linear-gradient(140deg, #12365c, #0b1e33);
  position: relative;
  box-shadow: 0 2px 6px rgba(11, 30, 51, 0.25);
}
.brandmark::before {
  content: '';
  position: absolute;
  inset: 7px 6px;
  border-left: 2px solid #7fb2ff;
  border-bottom: 2px solid #7fb2ff;
  border-radius: 0 0 0 4px;
}
.brandmark::after {
  content: '';
  position: absolute;
  top: 7px;
  left: 13px;
  width: 2px;
  height: 7px;
  background: #7fb2ff;
  border-radius: 2px;
}

.topbar {
  height: 58px;
  background: #fff;
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 0 22px;
  position: sticky;
  top: 0;
  z-index: 40;
}
.brand { font-size: 14.5px; font-weight: 700; letter-spacing: 0.4px; }
.brand span {
  display: block;
  font-size: 10.5px;
  font-weight: 400;
  color: var(--ink3);
  letter-spacing: 1.2px;
  line-height: 1.2;
}
.sp { flex: 1; }
/* 顶栏三级下拉：学期 / 课程 / 班级 */
.ctx { display: flex; align-items: center; gap: 8px; margin-left: 10px; min-width: 0; }
.term { font-size: 11px; color: var(--ink3); white-space: nowrap; }
.sepline { width: 1px; height: 16px; background: var(--line); }
.sel {
  height: 30px; max-width: 190px; padding: 0 26px 0 10px; border-radius: 16px;
  border: 1px solid var(--line); background: #fff; color: var(--ink); font-size: 12px;
  cursor: pointer; appearance: none;
  background-image: linear-gradient(45deg, transparent 50%, var(--ink3) 50%),
    linear-gradient(135deg, var(--ink3) 50%, transparent 50%);
  background-position: calc(100% - 14px) 13px, calc(100% - 9px) 13px;
  background-size: 5px 5px, 5px 5px;
  background-repeat: no-repeat;
}
.sel:hover, .sel:focus { border-color: var(--brand); outline: none; }
.sel.sm { max-width: 132px; }
.manage {
  height: 30px; padding: 0 11px; border-radius: 16px; cursor: pointer;
  border: 1px solid var(--line); background: #fff; color: var(--ink2); font-size: 11.5px;
  white-space: nowrap;
}
.manage:hover { border-color: var(--brand); color: var(--brand); }
/* 非课程页的作用域徽标：明确说明这一页不跟课程走 */
.badge {
  height: 24px; display: inline-flex; align-items: center; padding: 0 10px; border-radius: 12px;
  font-size: 11px; white-space: nowrap; border: 1px solid var(--line);
  background: #fafbfc; color: var(--ink2);
}
.badge.internship { border-color: #cfe6da; background: #f2faf5; color: #14a06b; }
.badge.profession { border-color: #d6e3ff; background: #f3f7ff; color: #1f6feb; }
.badge.term { border-color: #e6e2d0; background: #fbf9f2; color: #8a7326; }
.src {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 10.5px;
  color: var(--ink3);
  border: 1px solid var(--line);
  border-radius: 20px;
  padding: 2px 8px;
  background: #fafbfc;
  cursor: default;
}
.src i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--ink4);
}
.src.chaoxing i { background: #18a058; }
.src.db i { background: #2f6bff; }
.src.snapshot i { background: #e0a800; }
/* 数据取回时间：一眼看出这批数据是几点抓的 */
.dataat {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 10.5px;
  color: var(--ink3);
  border: 1px solid var(--line);
  border-radius: 20px;
  padding: 2px 8px;
  background: #fafbfc;
  font-variant-numeric: tabular-nums;
  cursor: default;
  white-space: nowrap;
}
/* 顶栏全局同步：一次刷新考勤场次与成绩三块 */
.synczone { display: flex; align-items: center; gap: 8px; margin-left: 12px; }
.syncat { font-size: 11px; color: var(--ink3); white-space: nowrap; }
.syncat.bad { color: #b42318; }
.syncbtn {
  height: 30px; padding: 0 12px; border-radius: 16px; cursor: pointer;
  border: 1px solid var(--line); background: #fff; color: var(--ink2);
  font-size: 11.5px; font-weight: 500;
}
.syncbtn:hover:not(:disabled) { border-color: #2f6bff; color: #2f6bff; }
.syncbtn:disabled { opacity: 0.65; cursor: default; }
/* 学生端入口：跳到独立 H5（/student.html），不影响教师端 */
.stulink {
  margin-left: 8px;
  height: 30px; line-height: 28px; padding: 0 11px; border-radius: 16px;
  border: 1px solid var(--line); background: #fff; color: var(--ink2);
  font-size: 11.5px; text-decoration: none; white-space: nowrap;
}
.stulink:hover { border-color: #14a06b; color: #14a06b; }
.quit {
  margin-left: 6px;
  height: 30px; padding: 0 10px; border-radius: 16px;
  border: 1px solid var(--line); background: #fff; color: #8a97a8;
  font-size: 11.5px; white-space: nowrap;
}
.quit:hover { border-color: #d9534f; color: #d9534f; }
/* 「交给豆包」入口：把当前上下文打包成可执行指令 */
.dockbtn {
  display: flex; align-items: center; gap: 6px; margin-left: 10px;
  height: 34px; padding: 0 14px; border-radius: 20px; cursor: pointer;
  border: 1px solid #d6e3ff; background: #f3f7ff; color: #1f6feb;
  font-size: 12px; font-weight: 600;
}
.dockbtn:hover { background: #e8f0ff; }
.dockbtn .dot { width: 7px; height: 7px; border-radius: 50%; background: #1f6feb; }
.searcher {  width: 290px;
  height: 34px;
  border: 1px solid var(--line);
  border-radius: 20px;
  display: flex;
  align-items: center;
  padding: 0 12px;
  gap: 8px;
  color: var(--ink3);
  font-size: 12px;
  background: #fafbfc;
}
.searcher kbd {
  margin-left: auto;
  font-size: 10.5px;
  border: 1px solid var(--line);
  border-radius: 4px;
  padding: 0 4px;
  background: #fff;
}
.who { display: flex; align-items: center; gap: 9px; }
.who .av {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: linear-gradient(140deg, #2c7be5, #0b4fc4);
  color: #fff;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
}
.who .nm { font-size: 12.5px; line-height: 1.25; }
.who .nm em { display: block; font-style: normal; font-size: 10.5px; color: var(--ink3); }

.shell { display: flex; align-items: flex-start; }

.nav {
  width: 206px;
  flex: 0 0 206px;
  background: #fff;
  border-right: 1px solid var(--line);
  padding: 16px 10px 24px;
  position: sticky;
  top: 58px;
  height: calc(100vh - 58px);
  overflow: auto;
}
.navline {
  font-size: 10px;
  color: var(--ink4);
  letter-spacing: 2.4px;
  padding: 6px 12px 8px;
}
.navitem {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 12px;
  border-radius: 10px;
  color: var(--ink2);
  font-size: 13px;
  margin-bottom: 2px;
  position: relative;
  transition: background 0.14s;
}
.navitem:hover { background: #f7f9fb; }
.navitem.on { background: var(--brand-soft); color: var(--brand-deep); font-weight: 700; }
.navitem.on::before {
  content: '';
  position: absolute;
  left: -10px;
  top: 9px;
  bottom: 9px;
  width: 3px;
  background: var(--brand);
  border-radius: 0 3px 3px 0;
}
.ico { opacity: 0.72; }
.navitem.on .ico { opacity: 1; }
.cnt {
  margin-left: auto;
  font-size: 10.5px;
  background: var(--bad);
  color: #fff;
  border-radius: 20px;
  padding: 0 6px;
  line-height: 16px;
  height: 16px;
  font-weight: 500;
}

.main {
  flex: 1;
  min-width: 0;
  padding: 24px 26px 64px;
  max-width: 1420px;
}
@media (max-width: 760px) {
  .main { padding: 14px 14px calc(64px + env(safe-area-inset-bottom)); }
  .topbar { padding: 0 14px; height: 52px; }
}

.fade-enter-active, .fade-leave-active { transition: opacity 0.16s ease, transform 0.16s ease; }
.fade-enter-from { opacity: 0; transform: translateY(5px); }
.fade-leave-to { opacity: 0; }

.mnav {
  position: fixed;
  bottom: 0;
  left: 0;
  right: 0;
  height: calc(56px + env(safe-area-inset-bottom));
  background: #fff;
  border-top: 1px solid var(--line);
  display: flex;
  z-index: 50;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}
.mnav a {
  flex: 1 0 auto;
  min-width: 52px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  font-size: 10px;
  color: var(--ink3);
  white-space: nowrap;
}
.mnav a.on { color: var(--brand); font-weight: 700; }
</style>
