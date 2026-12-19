<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, TEACHER_TOKEN_KEY } from '@/adapters/api'

const router = useRouter()
const stage = ref<'login' | 'change'>('login')
const username = ref('teacher')
const pwd = ref('')
const pwdNew = ref('')
const pwdNew2 = ref('')
const showPwd = ref(false)
const loading = ref(false)
const err = ref('')
const who = ref('')

async function login() {
  const u = username.value.trim()
  if (!u || !pwd.value) { err.value = '请输入账号和密码'; return }
  loading.value = true
  err.value = ''
  try {
    const r = await api.teacherLogin(u, pwd.value)
    if (!r.ok) { err.value = r.error || '登录失败'; return }
    localStorage.setItem(TEACHER_TOKEN_KEY, r.token!)
    who.value = `${r.name || u}`
    localStorage.setItem('wb_teacher_name', who.value)
    if (r.mustChange) {
      localStorage.setItem('wb_teacher_must_change', '1')
      pwdNew.value = ''
      pwdNew2.value = ''
      stage.value = 'change'
      return
    }
    localStorage.removeItem('wb_teacher_must_change')
    router.replace('/today')
  } catch {
    err.value = '网络异常，请确认后端已启动'
  } finally {
    loading.value = false
  }
}

async function changePwd() {
  const np = pwdNew.value.trim()
  if (np.length < 6) { err.value = '新密码至少 6 位'; return }
  if (np === 'scsh1234') { err.value = '新密码不能继续使用初始密码'; return }
  if (np !== pwdNew2.value.trim()) { err.value = '两次输入不一致'; return }
  loading.value = true
  err.value = ''
  try {
    const r = await api.teacherChangePwd(np)
    if (!r.ok) { err.value = r.error || '修改失败'; return }
    localStorage.setItem(TEACHER_TOKEN_KEY, r.token!)
    localStorage.removeItem('wb_teacher_must_change')
    router.replace('/today')
  } catch {
    err.value = '网络异常，请稍后重试'
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  const must = localStorage.getItem('wb_teacher_must_change') === '1'
  const tk = localStorage.getItem(TEACHER_TOKEN_KEY)
  if (tk && must) {
    who.value = localStorage.getItem('wb_teacher_name') ?? '教师账号'
    stage.value = 'change'
  }
})
</script>

<template>
  <div class="gate">
    <div class="panel">
      <aside class="brandside">
        <div class="logo">教</div>
        <p class="kicker">TEACHING DESK</p>
        <h2>把课堂数据<br />留在自己手里</h2>
        <p class="desc">考勤、过程性成绩、课时与学情预警，一套本地化的教师工作台。</p>
        <ul class="facts">
          <li><b>141</b> 名学生在册</li>
          <li><b>4</b> 个班级统一口径</li>
          <li><b>本地库</b> 毫秒级读取</li>
        </ul>
        <p class="ver">教师端 · 身份校验</p>
      </aside>

      <section class="formside">
        <template v-if="stage === 'login'">
          <p class="eyebrow">教师登录</p>
          <h1>欢迎回来</h1>
          <p class="sub">请输入教师账号。学生请使用手机端学生入口。</p>
          <label for="u">账号</label>
          <input id="u" v-model="username" autocomplete="username" placeholder="teacher" @keyup.enter="login" />
          <label class="mt" for="p">密码</label>
          <div class="pwdbox">
            <input id="p" v-model="pwd" :type="showPwd ? 'text' : 'password'" autocomplete="current-password"
                   placeholder="初始密码 scsh1234" @keyup.enter="login" />
            <button class="eye" type="button" @click="showPwd = !showPwd">{{ showPwd ? '隐藏' : '显示' }}</button>
          </div>
          <button class="primary" :disabled="loading" @click="login">{{ loading ? '登录中…' : '进入工作台' }}</button>
          <p class="hint">首次登录：<b>teacher</b> / <b>scsh1234</b>，登录后必须设置自己的密码。</p>
          <p v-if="err" class="err">{{ err }}</p>
        </template>

        <template v-else>
          <p class="eyebrow">首次登录 · 设置新密码</p>
          <h1>设置教师密码</h1>
          <p class="sub">{{ who }}，初始密码是公开的，请设置一个只有你自己知道的密码。</p>
          <label for="np">新密码</label>
          <div class="pwdbox">
            <input id="np" v-model="pwdNew" :type="showPwd ? 'text' : 'password'" autocomplete="new-password"
                   placeholder="至少 6 位，不能是 scsh1234" @keyup.enter="changePwd" />
            <button class="eye" type="button" @click="showPwd = !showPwd">{{ showPwd ? '隐藏' : '显示' }}</button>
          </div>
          <label class="mt" for="np2">确认新密码</label>
          <input id="np2" v-model="pwdNew2" :type="showPwd ? 'text' : 'password'" autocomplete="new-password"
                 placeholder="再输入一次" @keyup.enter="changePwd" />
          <button class="primary" :disabled="loading" @click="changePwd">{{ loading ? '保存中…' : '保存并进入' }}</button>
          <p v-if="err" class="err">{{ err }}</p>
        </template>
      </section>
    </div>
    <p class="foot">学生入口 <a href="/student.html" target="_blank" rel="noopener">/student.html</a> · 教师接口已开启身份校验</p>
  </div>
</template>

<style scoped>
.gate { min-height: 100vh; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 32px 20px; background: radial-gradient(90% 70% at 15% 0%, #EEF4FF 0%, #F7F9FC 45%, #F2F5FA 100%); }
.panel { display: grid; grid-template-columns: 400px minmax(0, 430px); width: min(880px, 100%); border-radius: 22px; overflow: hidden; background: #fff; box-shadow: 0 24px 60px rgba(15, 44, 76, 0.14); }
.brandside { padding: 40px 36px 32px; background: radial-gradient(120% 90% at 80% 0%, #1C4E8E 0%, #0F2C4C 62%, #0A2138 100%); color: #fff; display: flex; flex-direction: column; }
.logo { width: 38px; height: 38px; border-radius: 11px; background: rgba(255,255,255,0.14); border: 1px solid rgba(255,255,255,0.22); display: flex; align-items: center; justify-content: center; font-weight: 900; font-size: 18px; }
.kicker { margin: 16px 0 0; font-size: 10.5px; letter-spacing: 2px; color: rgba(255,255,255,0.55); }
.brandside h2 { margin: 12px 0 0; font-size: 26px; line-height: 1.4; font-weight: 800; letter-spacing: 0.5px; }
.desc { margin: 14px 0 0; font-size: 12.5px; line-height: 1.8; color: rgba(255,255,255,0.66); }
.facts { margin: 26px 0 0; padding: 0; list-style: none; }
.facts li { padding: 7px 0; font-size: 12px; color: rgba(255,255,255,0.6); border-top: 1px solid rgba(255,255,255,0.1); }
.facts b { color: #fff; font-weight: 700; margin-right: 4px; }
.ver { margin: auto 0 0; padding-top: 30px; font-size: 10.5px; letter-spacing: 1.5px; color: rgba(255,255,255,0.35); }

.formside { padding: 44px 42px 38px; }
.eyebrow { margin: 0 0 8px; font-size: 11.5px; letter-spacing: 1.2px; color: #2F6DE0; font-weight: 700; }
.formside h1 { margin: 0; font-size: 26px; font-weight: 900; color: #0F2C4C; letter-spacing: -0.5px; }
.sub { margin: 10px 0 22px; font-size: 12.5px; line-height: 1.7; color: #6B7A90; }
label { display: block; margin-bottom: 7px; font-size: 12.5px; color: #6B7A90; }
label.mt { margin-top: 14px; }
input { width: 100%; height: 46px; padding: 0 14px; border: 1px solid #E2E8F1; border-radius: 11px; background: #F7F9FC; font-size: 15px; color: #0F2C4C; outline: none; box-sizing: border-box; }
input:focus { border-color: #2F6DE0; background: #fff; }
.pwdbox { position: relative; }
.pwdbox input { padding-right: 58px; }
.eye { position: absolute; top: 0; right: 4px; height: 46px; padding: 0 10px; border: 0; background: transparent; color: #2F6DE0; font-size: 12px; }
.primary { width: 100%; height: 46px; margin-top: 20px; border: 0; border-radius: 11px; background: linear-gradient(135deg, #2F6DE0, #1F54BC); color: #fff; font-size: 14.5px; font-weight: 700; letter-spacing: 1px; box-shadow: 0 10px 22px rgba(47,109,224,0.26); }
.primary:disabled { opacity: 0.6; }
.hint { margin: 14px 0 0; font-size: 11.5px; line-height: 1.7; color: #97A3B4; }
.hint b { color: #5B6B82; }
.err { margin: 10px 0 0; font-size: 12.5px; color: #C0392B; }
.foot { margin: 16px 0 0; font-size: 11.5px; color: #97A3B4; }
.foot a { color: #2F6DE0; }

@media (max-width: 760px) {
  .panel { grid-template-columns: 1fr; width: 100%; }
  .brandside { padding: 26px 24px 22px; }
  .brandside h2 { font-size: 22px; }
  .facts, .desc { display: none; }
  .formside { padding: 28px 24px 30px; }
}
</style>
