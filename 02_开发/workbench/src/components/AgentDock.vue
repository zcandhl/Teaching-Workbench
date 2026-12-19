<script setup lang="ts">
/**
 * 交给豆包 · 指令台
 * 工作台浏览器页面无法直接调用豆包会话，这里把「当前上下文 + 要做的事 + 可用的本地接口」
 * 打包成一段指令，复制后粘到豆包对话里，豆包就能直接调本机 8000 的接口执行。
 */
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkbench } from '@/stores/workbench'

const open = defineModel<boolean>('open', { default: false })
const store = useWorkbench()
const { meta, scoreClasses } = storeToRefs(store)

const picked = ref('overview')
const copied = ref('')

const cls = computed(() => scoreClasses.value[0] || '计网25级01班')
const today = computed(() => meta.value?.dateText || '今天')

const presets = computed(() => [
  {
    key: 'overview',
    title: '今日概览 + 待办判断',
    desc: '读课表与最近场次，给出今天该做什么、哪班缺人。',
    task: `请查 ${today.value} 的课表与最近考勤场次，告诉我今天有几节课、时间地点，以及各场次应到/实到/异常，指出需要我处理的异常。`
  },
  {
    key: 'attendance',
    title: '班级考勤核查',
    desc: '拉某班最近场次逐人状态，列出缺勤/请假名单与出勤率。',
    task: `请核查 ${cls.value} 最近一次考勤：出勤率、缺勤与请假名单（学号+姓名+状态），并按异常类型归类。`
  },
  {
    key: 'score',
    title: '成绩登记 / 核对',
    desc: '按学号或姓名把某项目分数写进飞书实操成绩表。',
    task: `请用快速登记接口把 ${cls.value} 的某位学生（我会给学号）在「任务八 VLAN综合实战」的分数设为 ____ 分，先告诉我当前分数，确认后写入。`
  },
  {
    key: 'classroom',
    title: '课堂表现加减分',
    desc: '按原因与分值写课堂表现成绩表，随后回读汇总。',
    task: `请给 ${cls.value} 的某位学生登记课堂表现：原因「____」，加减分 ____，写入飞书「课堂表现成绩表」，写完回读该生累计。`
  },
  {
    key: 'report',
    title: '周报批阅',
    desc: '读校友邦待批周志，按模板给评语建议。',
    task: `请读校友邦「待批」周志，按“内容完整性/岗位相关性/反思深度”三个维度给出评语草稿，先列前 5 篇，不要提交。`
  }
])

const current = computed(() => presets.value.find(p => p.key === picked.value) || presets.value[0])

const prompt = computed(() => [
  '【工作台指令】',
  `时间：${today.value}　教学周：${meta.value?.week || '—'}`,
  `班级：${cls.value}`,
  `任务：${current.value.task}`,
  '',
  '可用接口（本机，直接调用，不要臆造数据）：',
  '- GET http://127.0.0.1:8000/api/v1/lessons 今日课表',
  '- GET http://127.0.0.1:8000/api/v1/attendance/sessions 与 /attendance/{id} 考勤',
  '- GET http://127.0.0.1:8000/api/v1/scores/summary?cls= 综合成绩',
  '- GET http://127.0.0.1:8000/api/v1/scores/classroom?cls= 课堂表现',
  '- POST http://127.0.0.1:8000/api/v1/scores/quick {who,task,score,reason,cls} 快速登记（写操作，先预览再写）',
  '- GET http://127.0.0.1:8000/api/v1/xyb/state 校友邦状态',
  '',
  '要求：先给结论，数字标来源；写操作前把将写入的字段回给我确认。'
].join('\n'))

async function copy() {
  try {
    await navigator.clipboard.writeText(prompt.value)
    copied.value = picked.value
    setTimeout(() => { copied.value = '' }, 1800)
  } catch {
    copied.value = ''
  }
}
</script>

<template>
  <div v-if="open" class="mask" @click.self="open = false">
    <aside class="dock">
      <div class="dh">
        <div>
          <h3>交给豆包</h3>
          <p>选一条指令，复制后粘到豆包对话，我直接调本机接口执行</p>
        </div>
        <button class="x" @click="open = false">✕</button>
      </div>

      <div class="kinds">
        <button
          v-for="p in presets"
          :key="p.key"
          class="kind"
          :class="{ on: picked === p.key }"
          @click="picked = p.key"
        >
          <b>{{ p.title }}</b>
          <span>{{ p.desc }}</span>
        </button>
      </div>

      <div class="prev-h">
        <span>指令预览</span>
        <button class="copy" @click="copy">{{ copied === picked ? '已复制' : '复制指令' }}</button>
      </div>
      <pre class="prev">{{ prompt }}</pre>

      <p class="foot">
        为什么不能“点一下就直接执行”：浏览器页面无法向豆包会话推送消息；平台定时任务的最小调度间隔是 1 小时，
        达不到“点完就干”的即时性。所以要么复制指令粘到对话里我马上做，要么给工作台配一个模型 API
        （<code>WORKBENCH_LLM_KEY</code> + <code>WORKBENCH_LLM_MODEL</code>），页面里就能出现原生对话框即时执行。
        队列接口（<code>/api/v1/agent/tasks</code>）已就绪，接入模型后可直接改成“发送即执行”。
      </p>
    </aside>
  </div>
</template>

<style scoped>
.mask { position: fixed; inset: 0; background: rgba(15, 23, 42, .38); z-index: 60; display: flex; justify-content: flex-end; }
.dock { width: 520px; max-width: 92vw; height: 100%; background: #fff; box-shadow: -12px 0 32px rgba(15, 23, 42, .16); display: flex; flex-direction: column; padding: 18px 20px; box-sizing: border-box; overflow: auto; }
.dh { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.dh h3 { margin: 0; font-size: 17px; }
.dh p { margin: 5px 0 0; font-size: 11.5px; color: var(--ink3); }
.x { border: none; background: none; font-size: 16px; color: var(--ink3); cursor: pointer; }
.kinds { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 16px 0 14px; }
.kind { text-align: left; border: 1px solid var(--line2); background: #fff; border-radius: 10px; padding: 10px; cursor: pointer; display: flex; flex-direction: column; gap: 4px; }
.kind b { font-size: 12px; color: var(--ink); }
.kind span { font-size: 10.5px; color: var(--ink3); line-height: 1.45; }
.kind.on { border-color: var(--pri); background: #f3f7ff; }
.prev-h { display: flex; align-items: center; justify-content: space-between; font-size: 11.5px; color: var(--ink3); }
.copy { border: none; background: var(--pri); color: #fff; border-radius: 8px; padding: 5px 12px; font-size: 11.5px; cursor: pointer; }
.prev { flex: 1; min-height: 220px; margin: 8px 0 10px; padding: 12px; background: #f7f9fc; border: 1px solid var(--line2); border-radius: 10px; font-size: 11.5px; line-height: 1.7; white-space: pre-wrap; word-break: break-word; color: var(--ink2, #465); }
.foot { margin: 0; font-size: 10.5px; line-height: 1.6; color: var(--ink3); border-top: 1px dashed var(--line2); padding-top: 10px; }
.acts { display: flex; gap: 8px; }
.ghost { border: 1px solid var(--line2); background: #fff; color: var(--ink2, #465); border-radius: 8px; padding: 5px 12px; font-size: 11.5px; cursor: pointer; }
.state { border: 1px solid var(--line2); border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; background: #f7f9fc; }
.state.done { border-color: #bfe3ce; background: #f2fbf5; }
.state.failed { border-color: #f3cdc7; background: #fdf3f1; }
.state .line { display: flex; justify-content: space-between; align-items: center; font-size: 12px; }
.state .tid { font-size: 10.5px; color: var(--ink3); }
.state p { margin: 6px 0 0; font-size: 11.5px; line-height: 1.6; color: var(--ink2, #465); white-space: pre-wrap; }
.state .wait { color: var(--ink3); }
.err { color: var(--bad); font-size: 11px; margin: 8px 0 0; }
@media (max-width: 760px) {
  .kinds { grid-template-columns: 1fr; }
}
</style>

