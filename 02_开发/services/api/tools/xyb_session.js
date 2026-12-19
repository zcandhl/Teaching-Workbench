/**
 * 校友邦登录态持久化 —— Node + puppeteer-core（CDP 9222 专用 Chrome）
 *
 * 为什么需要它：校友邦的登录态落在 JSESSIONID 上，而它是 session cookie，
 * Chrome 一退出就被清掉，于是每次都要重新登录。本脚本把 cookie（含 session cookie）
 * 导出成快照，下次开浏览器后先回灌，再校验是否真的登录成功。
 *
 * 用法：
 *   node xyb_session.js check                     # 只看登录态
 *   node xyb_session.js dump                      # 导出快照
 *   node xyb_session.js restore                   # 回灌快照并校验
 *   node xyb_session.js guard                     # 未登录则先回灌；仍失败则 login=false
 *   node xyb_session.js open                      # 起专用 Chrome（9222）并打开批阅页
 *
 * 输出：最后一行 JSON
 */
const fs = require("fs")
const path = require("path")
const { spawn } = require("child_process")
const puppeteer = require("puppeteer-core")

const CDP = process.env.XYB_CDP || "http://127.0.0.1:9222"
const ENTRY = "https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1"
const DATA = path.resolve(__dirname, "..", "..", "..", "data")
const SNAP = path.join(DATA, "xyb_cookies.json")
// session cookie 回灌时给一个“名义有效期”（浏览器只认 expires，不认 session）
const SESSION_TTL_DAYS = 30
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

const out = (o) => console.log(JSON.stringify(o))

function readSnap() {
  try {
    return JSON.parse(fs.readFileSync(SNAP, "utf8"))
  } catch {
    return null
  }
}

async function connect() {
  return puppeteer.connect({ browserURL: CDP, defaultViewport: null })
}

async function pickPage(browser, nav) {
  let page = (await browser.pages()).find((p) => (p.url() || "").includes("xybsyw.com"))
  if (!page) {
    page = await browser.newPage()
    await page.goto(ENTRY, { waitUntil: "domcontentloaded" })
  }
  if (nav && !page.url().includes("dailyBlogsReview")) {
    await page.goto(ENTRY, { waitUntil: "domcontentloaded" })
  }
  return page
}

// 登录判定：只有在页头看到“XXX 指导老师”才算登录。
// 注意：未登录时页面照样渲染“周日志批阅 / 待批阅(0篇)”，不能据此判断已登录。
async function loginState(page) {
  const info = await page.evaluate(() => {
    const t = document.body?.innerText || ""
    const m = t.match(/([\u4e00-\u9fa5]{2,4})\s*\n?\s*指导老师/)
    return {
      url: location.href,
      hasPwd: !!document.querySelector("input[type=password]"),
      hasReview: t.includes("日志批阅") || t.includes("周日志批阅"),
      hasTeacher: t.includes("指导老师"),
      guest: /登录|扫码登录|账号登录/.test(t.slice(0, 200)),
      user: m ? m[1] : "",
    }
  })
  info.login = info.hasTeacher && !info.hasPwd
  delete info.guest
  return info
}

// 轻量心跳：打一个登录信息接口判断会话是否活着（顺带刷新 JSESSIONID 活跃时间）。
// 注意：接口会校验页面令牌，返回 604「已优化升级，请刷新」时说明会话还在、只是令牌过期，
// 这时刷新一次页面再判登录态即可。
async function ping(page) {
  const r = await page.evaluate(async () => {
    try {
      const res = await fetch("/login/teacherLoginerInfo.action", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8" },
        body: "",
      })
      const j = await res.json()
      const d = j.data || {}
      return { status: res.status, code: String(j.code ?? ""), msg: j.msg || "", user: d.teacherName || d.name || d.loginName || "" }
    } catch (e) {
      return { status: 0, code: "", msg: String(e).slice(0, 120), user: "" }
    }
  })
  r.login = r.status === 200 && r.msg !== "未登录" && ["200", "0"].includes(r.code)
  if (!r.login && /604|刷新/.test(r.msg)) {
    await page.reload({ waitUntil: "domcontentloaded" }).catch(() => {})
    await sleep(2500)
    const st = await loginState(page)
    return { ...r, afterRefresh: true, login: !!st.login, user: st.user || r.user, state: st }
  }
  return r
}

async function cookiesOf(page) {  const client = await page.target().createCDPSession()
  const { cookies } = await client.send("Network.getAllCookies")
  await client.detach().catch(() => {})
  return cookies.filter((c) => (c.domain || "").includes("xybsyw"))
}

async function dump(page) {
  const list = await cookiesOf(page)
  if (!list.length) return { ok: false, error: "没读到校友邦 cookie（可能未登录）" }
  const now = Math.floor(Date.now() / 1000)
  const pack = {
    savedAt: new Date().toISOString(),
    source: "xyb_session.js",
    cookies: list.map((c) => ({
      name: c.name,
      value: c.value,
      domain: c.domain,
      path: c.path,
      secure: !!c.secure,
      httpOnly: !!c.httpOnly,
      session: !!c.session,
      sameSite: c.sameSite,
      expires: c.session ? now + SESSION_TTL_DAYS * 86400 : c.expires,
    })),
  }
  fs.mkdirSync(DATA, { recursive: true })
  fs.writeFileSync(SNAP, JSON.stringify(pack, null, 2), "utf8")
  return {
    ok: true,
    savedAt: pack.savedAt,
    count: pack.cookies.length,
    sessionCookies: pack.cookies.filter((c) => c.session).map((c) => c.name),
  }
}

async function restore(page, snap) {
  const client = await page.target().createCDPSession()
  let ok = 0
  const failed = []
  for (const c of snap.cookies || []) {
    const host = (c.domain || "").replace(/^\./, "")
    const url = `https://${host}${c.path || "/"}`
    try {
      const r = await client.send("Network.setCookie", {
        name: c.name,
        value: c.value,
        domain: c.domain,
        path: c.path || "/",
        secure: !!c.secure,
        httpOnly: !!c.httpOnly,
        sameSite: c.sameSite,
        expires: c.expires,
        url,
      })
      r.success ? ok++ : failed.push(c.name)
    } catch (e) {
      failed.push(c.name)
    }
  }
  await client.detach().catch(() => {})
  await page.goto(ENTRY, { waitUntil: "domcontentloaded" })
  // 前端是 SPA，等路由渲染
  for (let i = 0; i < 20; i++) {
    await sleep(1000)
    const st = await loginState(page)
    if (st.login) return { restored: ok, failed, state: st }
    if (st.hasPwd) break
  }
  return { restored: ok, failed, state: await loginState(page) }
}

function launch() {
  const profile = path.join(DATA, "xyb_profile")
  const exe = [
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  ].find((p) => fs.existsSync(p))
  if (!exe) return Promise.resolve({ ok: false, error: "找不到 chrome.exe" })
  spawn(exe, [`--remote-debugging-port=9222`, `--user-data-dir=${profile}`, "--no-first-run",
    "--no-default-browser-check", ENTRY], { detached: true, stdio: "ignore" }).unref()
  return (async () => {
    for (let i = 0; i < 30; i++) {
      await sleep(1000)
      try {
        await connect()
        return { ok: true, launched: true }
      } catch {}
    }
    return { ok: false, error: "Chrome 启动了但 9222 一直不通" }
  })()
}

async function withBrowser(fn) {
  let browser
  try {
    browser = await connect()
  } catch {
    const l = await launch()
    if (!l.ok) return { ok: false, cdp: false, error: l.error }
    browser = await connect()
  }
  try {
    const page = await pickPage(browser, true)
    const res = await fn(page)
    return { cdp: true, ...res }
  } finally {
    await browser.disconnect().catch(() => {})
  }
}

(async () => {
  const cmd = process.argv[2] || "check"
  try {
    if (cmd === "open") {
      const r = await launch()
      out(r.ok ? { ok: true, cdp: true, url: ENTRY } : r)
      return
    }
    if (cmd === "status") {
      const s = readSnap()
      out({ ok: true, snapshot: s ? { savedAt: s.savedAt, count: (s.cookies || []).length } : null })
      return
    }
    const res = await withBrowser(async (page) => {
      const before = await loginState(page)
      if (cmd === "check") return { ok: true, login: before.login, state: before }
      if (cmd === "ping") {
        const p = await ping(page)
        const ok = p.login
        return { ok, login: ok, user: p.user, code: p.code, msg: p.msg, state: before }
      }
      if (cmd === "dump") {
        if (!before.login) return { ok: false, login: false, error: "当前未登录，无法导出有效快照" }
        return { ok: true, login: true, ...(await dump(page)) }
      }
      if (cmd === "restore" || cmd === "guard") {
        if (before.login) {
          // 已登录，顺手把快照刷新到最新（滚动有效期）
          const d = await dump(page)
          return { ok: true, login: true, already: true, ...d, state: before }
        }
        const snap = readSnap()
        if (!snap || !(snap.cookies || []).length) {
          return { ok: false, login: false, error: "没有可用快照，需要手动登录一次" }
        }
        const r = await restore(page, snap)
        const logged = !!r.state.login
        if (logged) await dump(page)
        return {
          ok: logged,
          login: logged,
          restored: r.restored,
          failed: r.failed,
          snapshotAt: snap.savedAt,
          error: logged ? "" : "快照已过期（服务端会话失效），需要手动登录一次",
          state: r.state,
        }
      }
      return { ok: false, error: "未知命令：" + cmd }
    })
    out(res)
  } catch (e) {
    out({ ok: false, error: String(e && e.message ? e.message : e).slice(0, 200) })
  }
})()
