/**
 * 课程管理弹窗（方案 A）：
 * 一门课 = 一个飞书 base。这里维护 学期 / 课程 / base 坐标 / 九个表 ID / 班级名单。
 * 保存后写后端 course 注册表，代码侧不再有写死的 base。
 */
<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, type CourseItem } from '@/adapters/api'
import { useWorkbench } from '@/stores/workbench'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ (e: 'close'): void }>()
const store = useWorkbench()

const TKEYS: Array<{ k: string; label: string; hint: string }> = [
  { k: 'stu', label: '学生表', hint: '学号 / 姓名 / 班级 / 总分' },
  { k: 'classroom', label: '课堂表现成绩表', hint: '加减分明细' },
  { k: 'practice', label: '实操成绩表', hint: '任务列 + 均分' },
  { k: 'att_sum', label: '出勤汇总表', hint: '出勤率 / 出勤得分' },
  { k: 'att_sess', label: '考勤场次表', hint: '每次签到一行' },
  { k: 'att_bad', label: '考勤异常表', hint: '缺勤 / 迟到 / 公假' },
  { k: 'proj', label: '实操项目表', hint: '任务清单与满分' },
  { k: 'progress', label: '实操任务计分进度表', hint: '任务完成进度' },
  { k: 'taskplan', label: '实操任务进度表', hint: '计划排期' }
]

const editing = ref<string | null>(null)
const advanced = ref(false)
const busy = ref(false)
const err = ref('')
const okText = ref('')

const blank = (): CourseItem => ({
  id: '', name: '', term_id: '2026-2027-1', term_name: '2026—2027 上',
  base_token: '', tables: {}, classes: [], enabled: true, sort: 9
})

const form = reactive<CourseItem>(blank())
const classText = ref('')

function fill(c: CourseItem) {
  editing.value = c.id
  err.value = ''
  okText.value = ''
  Object.assign(form, JSON.parse(JSON.stringify(c)))
  classText.value = (c.classes || []).join('、')
  advanced.value = false
}

watch(() => props.open, v => {
  if (v) {
    err.value = ''
    okText.value = ''
    editing.value = null
    if (store.courses.length) fill(store.courses[0])
    else Object.assign(form, blank())
  }
})

const sorted = computed(() => [...store.courses].sort((a, b) => (a.sort || 0) - (b.sort || 0)))

function newCourse() {
  Object.assign(form, blank())
  editing.value = null
  classText.value = ''
  advanced.value = true
  err.value = ''
}

function splitClasses(t: string): string[] {
  return t.split(/[、,，;；\s]+/).map(s => s.trim()).filter(Boolean)
}

async function save() {
  err.value = ''
  okText.value = ''
  if (!form.id.trim()) { err.value = '课程 ID 不能为空（建议如 sra-2026f）'; return }
  if (!form.name.trim()) { err.value = '课程名称不能为空'; return }
  if (!form.base_token.trim()) { err.value = 'base_token 不能为空（飞书多维表格链接里 /base/ 后面那串）'; return }
  busy.value = true
  try {
    const payload: CourseItem = {
      ...form,
      id: form.id.trim(),
      classes: splitClasses(classText.value),
      tables: { ...form.tables }
    }
    await api.saveCourse(payload)
    await store.loadCourses()
    okText.value = `已保存「${payload.name}」`
    if (payload.id === (store.courseId || '')) window.setTimeout(() => window.location.reload(), 600)
  } catch {
    err.value = '保存失败：后端不可用或数据格式有误'
  } finally {
    busy.value = false
  }
}

async function remove(c: CourseItem) {
  if (c.id === 'rs-2026f') { err.value = '默认课程不能删除，可改为停用'; return }
  busy.value = true
  try {
    await api.deleteCourse(c.id)
    await store.loadCourses()
    if (editing.value === c.id && store.courses[0]) fill(store.courses[0])
    okText.value = `已删除「${c.name}」`
  } catch {
    err.value = '删除失败'
  } finally {
    busy.value = false
  }
}

function useThis(c: CourseItem) {
  store.selectCourse(c.id)
}
</script>

<template>
  <div v-if="open" class="mask" @click.self="emit('close')">
    <div class="dlg">
      <div class="hd">
        <div>
          <strong>课程管理</strong>
          <span class="sub">一门课 = 一个飞书 base · 学期 / 课程 / 班级 在这里维护</span>
        </div>
        <button class="x" type="button" @click="emit('close')">✕</button>
      </div>

      <div class="bd">
        <div class="list">
          <div class="lhead">
            <span>课程</span><span>学期</span><span>base</span><span>班级</span><span></span>
          </div>
          <div v-for="c in sorted" :key="c.id" class="row" :class="{ on: editing === c.id, off: !c.enabled }">
            <span class="nm">{{ c.name }}<em>{{ c.id }}</em></span>
            <span class="tm">{{ c.term_name || '未设学期' }}</span>
            <span class="tk">{{ (c.base_token || '').slice(0, 6) }}…</span>
            <span class="cl">{{ (c.classes || []).length }} 个班</span>
            <span class="ops">
              <button v-if="c.id !== store.courseId" class="mini" @click="useThis(c)">切换</button>
              <button class="mini" @click="fill(c)">编辑</button>
              <button class="mini danger" @click="remove(c)">删</button>
            </span>
          </div>
          <button class="addbtn" type="button" @click="newCourse">＋ 新增课程</button>
        </div>

        <div class="form">
          <div class="fh">
            <strong>{{ editing ? '编辑课程' : '新增课程' }}</strong>
            <span v-if="okText" class="ok">{{ okText }}</span>
          </div>
          <div class="grid2">
            <label>课程 ID<input v-model="form.id" placeholder="sra-2026f" :disabled="!!editing" /></label>
            <label>课程名称<input v-model="form.name" placeholder="交换路由技术应用" /></label>
            <label>学期名称<input v-model="form.term_name" placeholder="2026—2027 上" /></label>
            <label>学期 ID<input v-model="form.term_id" placeholder="2026-2027-1" /></label>
            <label>排序<input v-model.number="form.sort" type="number" min="0" max="99" /></label>
            <label class="sw">启用
              <input v-model="form.enabled" type="checkbox" />
            </label>
          </div>
          <label class="wide">base_token
            <input v-model="form.base_token" placeholder="飞书链接 /base/ 后面那串" />
          </label>
          <label class="wide">班级（顿号或逗号分隔，同一个 base 的多个班都写上）
            <input v-model="classText" placeholder="计网25级02班、计网25级60班" />
          </label>

          <button class="advbtn" type="button" @click="advanced = !advanced">
            {{ advanced ? '收起' : '展开' }}九个表 ID（新 base 必须填）
          </button>
          <div v-if="advanced" class="tables">
            <label v-for="t in TKEYS" :key="t.k" :title="t.hint">
              {{ t.label }}
              <input v-model="form.tables[t.k]" placeholder="tbl…" />
            </label>
          </div>

          <div class="ft">
            <span v-if="err" class="err">{{ err }}</span>
            <span class="sp"></span>
            <button class="ghost" type="button" @click="emit('close')">关闭</button>
            <button class="primary" type="button" :disabled="busy" @click="save">
              {{ busy ? '保存中…' : '保存并生效' }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mask {
  position: fixed; inset: 0; z-index: 60; background: rgba(11, 30, 51, 0.34);
  display: flex; align-items: center; justify-content: center; padding: 24px;
}
.dlg {
  width: min(940px, 96vw); max-height: 88vh; background: #fff; border-radius: 16px;
  box-shadow: 0 24px 60px rgba(11, 30, 51, 0.24); display: flex; flex-direction: column; overflow: hidden;
}
.hd { display: flex; align-items: flex-start; gap: 10px; padding: 18px 22px 14px; border-bottom: 1px solid var(--line); }
.hd strong { font-size: 15px; }
.hd .sub { display: block; font-size: 11px; color: var(--ink3); margin-top: 3px; }
.x { margin-left: auto; border: 0; background: none; font-size: 16px; color: var(--ink3); cursor: pointer; }
.bd { display: flex; gap: 0; min-height: 0; overflow: auto; }
.list { flex: 0 0 42%; border-right: 1px solid var(--line); padding: 12px 14px 16px; }
.lhead, .row {
  display: grid; grid-template-columns: 1.5fr 1fr 0.9fr 0.7fr auto; gap: 8px; align-items: center;
  font-size: 11.5px; padding: 7px 8px;
}
.lhead { color: var(--ink4); font-size: 10.5px; letter-spacing: 1px; }
.row { border-radius: 9px; }
.row.on { background: var(--brand-soft); }
.row.off { opacity: 0.55; }
.row .nm strong, .row .nm { font-weight: 600; }
.row .nm em { display: block; font-style: normal; font-size: 10px; color: var(--ink3); }
.row .tm, .row .tk, .row .cl { color: var(--ink3); }
.row .ops { display: flex; gap: 4px; justify-content: flex-end; }
.mini {
  height: 24px; padding: 0 8px; border-radius: 12px; border: 1px solid var(--line);
  background: #fff; color: var(--ink2); font-size: 10.5px; cursor: pointer;
}
.mini:hover { border-color: var(--brand); color: var(--brand); }
.mini.danger:hover { border-color: #d9534f; color: #d9534f; }
.addbtn {
  margin-top: 10px; width: 100%; height: 32px; border-radius: 10px;
  border: 1px dashed var(--line); background: #fafbfc; color: var(--ink2); font-size: 12px; cursor: pointer;
}
.addbtn:hover { border-color: var(--brand); color: var(--brand); }

.form { flex: 1; min-width: 0; padding: 14px 18px 16px; }
.fh { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.fh strong { font-size: 13px; }
.fh .ok { font-size: 11px; color: #14a06b; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
label { display: flex; flex-direction: column; gap: 4px; font-size: 11px; color: var(--ink3); }
label.wide { margin-top: 10px; }
input[type='text'], input:not([type]), input[type='number'] {
  height: 32px; border: 1px solid var(--line); border-radius: 9px; padding: 0 10px;
  font-size: 12px; color: var(--ink); background: #fff;
}
input:focus { outline: none; border-color: var(--brand); }
input:disabled { background: #f5f7fa; color: var(--ink3); }
label.sw { flex-direction: row; align-items: center; gap: 8px; }
label.sw input { width: 16px; height: 16px; }
.advbtn {
  margin-top: 12px; border: 0; background: none; color: var(--brand); font-size: 11.5px; cursor: pointer; padding: 0;
}
.tables { margin-top: 8px; display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.ft { display: flex; align-items: center; gap: 8px; margin-top: 16px; }
.ft .sp { flex: 1; }
.err { color: #b42318; font-size: 11px; }
.ghost {
  height: 32px; padding: 0 14px; border-radius: 16px; border: 1px solid var(--line);
  background: #fff; color: var(--ink2); font-size: 12px; cursor: pointer;
}
.primary {
  height: 32px; padding: 0 16px; border-radius: 16px; border: 0;
  background: var(--brand); color: #fff; font-size: 12px; font-weight: 600; cursor: pointer;
}
.primary:disabled { opacity: 0.65; cursor: default; }
@media (max-width: 860px) {
  .bd { flex-direction: column; }
  .list { flex: none; border-right: 0; border-bottom: 1px solid var(--line); }
}
</style>
