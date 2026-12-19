/**
 * 校友邦周志镜像抓取（含正文），落地成本地 JSON 供后端入 SQLite。
 *
 * 用法：
 *   node xyb_fetch.js --out=../data/xyb_fetch.json [--students=3] [--maxWeeks=40] [--sid=202412138]
 *
 * 风控策略（务必保留）：
 *   - 一个学生只打开一次抽屉，抽屉内切换周次，避免反复点列表
 *   - 每篇之间随机 1400-2600ms，每换一个学生额外 3000-5000ms
 *   - 每抓 20 篇暂停 45-70s
 *   - 连续 2 篇读不到内容 / 页面出现验证码字样，立即停止并回报
 *
 * 输出：{ok, students:[{sid,name,plan,mode,need,submit,pass,back,wait,weeks:[{week,title,status,body,metas,submitted,words}]}], stats:{...}}
 */
const fs = require("fs")
const path = require("path")
const crypto = require("crypto")
const puppeteer = require("puppeteer-core")

const ENTRY = "https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1"
const CDP = process.env.XYB_CDP || "http://127.0.0.1:9222"
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const rand = (a, b) => a + Math.floor(Math.random() * (b - a + 1))

function arg(name, def = "") {
  const hit = process.argv.find((a) => a.startsWith(`--${name}=`))
  return hit ? hit.slice(name.length + 3) : def
}
const OUT = arg("out", path.join(__dirname, "..", "data", "xyb_fetch.json"))
const MAX_STUDENTS = Number(arg("students", "50"))
const MAX_WEEKS = Number(arg("maxWeeks", "45"))
const ONLY_SID = arg("sid", "")
const PAUSE_EVERY = Number(arg("pauseEvery", "20"))
const START = Date.now()

function clean(s) {
  return (s || "").replace(/\s+/g, " ").trim()
}
function fpOf(s) {
  return crypto.createHash("md5").update(clean(s)).digest("hex").slice(0, 16)
}
function statusOf(text) {
  const t = clean(text)
  if (/批阅通过|已通过|审核通过/.test(t)) return "pass"
  if (/待批阅|待审批|未批阅|审核中/.test(t)) return "wait"
  if (/已退回|退回修改|退回/.test(t)) return "back"
  return "unknown"
}

;(async () => {
  const out = { ok: false, students: [], stats: { students: 0, weeks: 0, startedAt: new Date().toISOString() } }
  let browser
  try {
    browser = await puppeteer.connect({ browserURL: CDP, defaultViewport: null, protocolTimeout: 90000 })
    const page = (await browser.pages()).find((x) => x.url().includes("xybsyw.com"))
    if (!page) throw new Error("专用 Chrome 未打开校友邦")

    await page.bringToFront()
    await page.goto(ENTRY, { waitUntil: "domcontentloaded" })
    await sleep(800)
    await page.reload({ waitUntil: "domcontentloaded" })
    await sleep(rand(3200, 4200))

    // 登录态核验：未登录时页面同样显示“周日志批阅/待批阅(0篇)”，会抓出“0 篇”的假数据
    const logged = await page.evaluate(() => (document.body?.innerText || "").includes("指导老师"))
    if (!logged) {
      out.ok = false
      out.error = "校友邦未登录（登录态已失效），请先在工作台点“登录校友邦”完成一次登录"
      out.login = false
      console.log(JSON.stringify(out))
      process.exit(0)
    }
    await page.evaluate(() => {
      for (const b of document.querySelectorAll("button")) {
        if (/^(我知道了|知道了)$/.test((b.innerText || "").trim())) b.click()
      }
    })

    // 切到「全部状态」，一次拿全量名单
    await page.evaluate(() => {
      const el = [...document.querySelectorAll("li,span,div")].find(
        (e) => (e.innerText || "").trim().startsWith("全部状态") && e.children.length === 0 && e.getBoundingClientRect().width > 0
      )
      if (el) el.click()
    })
    await sleep(rand(2000, 2800))

    const readRows = () =>
      page.evaluate(() =>
        [...document.querySelectorAll("tbody tr")]
          .filter((tr) => tr.getBoundingClientRect().height > 10)
          .map((tr) => [...tr.querySelectorAll("td")].map((td) => (td.innerText || "").replace(/\s+/g, " ").trim()))
          .filter((c) => c.length >= 6)
      )

    const seen = new Set()
    const allStudents = []
    let weekCount = 0
    let sincePause = 0
    let pageNo = 1
    let pageGuard = 0

    // 表格按 10-12 行分页，必须逐页翻完再收尾，否则第 2 页之后的学生会漏进镜像
    for (;;) {
      const rows = await readRows()
      const students = []
      for (const c of rows) {
        const m = (c[0] || "").match(/(\S+?)\s*\/?\s*(\d{9,})/)
        if (!m) continue
        if (ONLY_SID && m[2] !== ONLY_SID) continue
        if (seen.has(m[2])) continue // 表格可能出现重复行（加载态/固定表头），按学号去重
        seen.add(m[2])
        const num = (s) => Number((s || "").replace(/[^\d]/g, "") || 0)
        const st = {
          sid: m[2], name: m[1], plan: c[1] || "", mode: c[2] || "",
          need: num(c[3]), submit: num(c[4]), pass: num(c[5]), back: num(c[6]), wait: num(c[7]),
          weeks: []
        }
        students.push(st)
        allStudents.push(st)
        if (allStudents.length >= MAX_STUDENTS) break
      }
      out.stats.planStudents = allStudents.length
      out.stats[`page${pageNo}Count`] = students.length

      for (const st of students) {
      // 拉开学生之间的节奏
      await sleep(rand(2400, 4000))
      const opened = await page.evaluate((id) => {
        for (const tr of document.querySelectorAll("tbody tr")) {
          const tx = (tr.querySelector("td") || {}).innerText || ""
          if (!tx.includes(id)) continue
          const b = [...tr.querySelectorAll("button")].find((x) => /查看周志|查看日志/.test((x.innerText || "").trim()))
          if (b) { b.click(); return true }
        }
        return false
      }, st.sid)
      if (!opened) { out.stats[`openFail_${st.sid}`] = 1; continue }
      await sleep(rand(2600, 3600))

      const head = await page.evaluate(() => {
        const pb = document.querySelector(".panel_box")
        return pb ? (pb.querySelector(".personal_info") || {}).innerText || "" : ""
      })
      if (!clean(head).includes(st.sid)) {
        out.stats[`skip_${st.sid}`] = 1
        await page.evaluate(() => { const c = document.querySelector(".close_panel"); if (c) c.click() })
        await sleep(rand(1200, 1800))
        continue
      }

      const nWeeks = await page.evaluate(() => document.querySelectorAll(".panel_box .list ul li").length)
      const total = Math.min(nWeeks, MAX_WEEKS)
      let emptyStreak = 0
      for (let i = 0; i < total; i++) {
        const clicked = await page.evaluate((idx) => {
          const lis = document.querySelectorAll(".panel_box .list ul li")
          if (!lis[idx]) return false
          const el = lis[idx]
          el.scrollIntoView({ block: "center" })
          el.click()
          return true
        }, i)
        if (!clicked) continue
        await sleep(rand(1300, 2100))

        const d = await page.evaluate(() => {
          const pb = document.querySelector(".panel_box")
          if (!pb) return null
          const lis = [...pb.querySelectorAll(".list ul li")]
          const active = lis.find((li) => li.className.includes("active"))
          const info = (pb.querySelector(".blogs_info") || {}).innerText || ""
          return {
            week: active ? (active.innerText || "").replace(/\s+/g, " ").trim() : "",
            info: info,
            body: ((pb.querySelector(".article_info") || {}).innerText || "").trim()
          }
        })
        if (!d || !d.body) {
          emptyStreak += 1
          if (emptyStreak >= 2) { out.stats.stoppedAt = st.sid; throw new Error("连续两篇读不到正文，疑似被限流，已停止") }
          continue
        }
        emptyStreak = 0
        const mT = d.info.match(/总字数[:：]\s*(\d+)/)
        const mS = d.info.match(/提交时间[:：]\s*([\d.]+)/)
        st.weeks.push({
          week: d.week || `第${i + 1}篇`,
          title: (d.info.split("\n")[0] || "").trim() || d.week,
          status: statusOf(d.info.split("\n").slice(0, 3).join(" ")),
          submitted: mS ? mS[1] : "",
          words: mT ? Number(mT[1]) : d.body.length,
          metas: clean(d.info),
          body: d.body,
          fp: fpOf(d.body)
        })
        weekCount += 1
        sincePause += 1

        if (sincePause >= PAUSE_EVERY) {
          sincePause = 0
          await sleep(rand(45000, 70000))
        } else {
          await sleep(rand(500, 1100))
        }
      }

      await page.evaluate(() => { const c = document.querySelector(".close_panel"); if (c) c.click() })
      await sleep(rand(900, 1500))

      // 风控自检：页面出现验证类字样就停
      const risky = await page.evaluate(() => /验证码|人机验证|访问频繁|操作过于频繁/.test(document.body.innerText || ""))
      if (risky) throw new Error("页面出现验证/频繁提示，已停止抓取")
      }

      // 翻页：还有下一页就继续，否则收尾
      if (allStudents.length >= MAX_STUDENTS) break
      pageGuard += 1
      if (pageGuard > 8) break
      const turned = await page.evaluate((cur) => {
        const box = document.querySelector(".el-pagination")
        if (!box) return false
        const lis = [...box.querySelectorAll("li.number")]
        const want = lis.find((li) => Number((li.innerText || "").trim()) === cur + 1)
        if (want) { want.click(); return true }
        const btn = box.querySelector("button.btn-next")
        if (btn && !btn.disabled && !String(btn.className).includes("disabled")) { btn.click(); return true }
        return false
      }, pageNo)
      if (!turned) break
      pageNo += 1
      await sleep(rand(1800, 2800))
      await page.evaluate(() => {
        for (const b of document.querySelectorAll("button")) {
          if (/^(我知道了|知道了)$/.test((b.innerText || "").trim())) b.click()
        }
      })
      await sleep(rand(600, 1000))
    }

    out.students = allStudents.filter((s) => s.weeks.length)
    out.stats.students = out.students.length
    out.stats.weeks = weekCount
    out.stats.seconds = Math.round((Date.now() - START) / 1000)
    out.stats.finishedAt = new Date().toISOString()
    out.ok = true
  } catch (e) {
    out.ok = false
    out.error = String(e && e.message ? e.message : e).slice(0, 300)
    out.students = (out.students || []).concat()
    out.stats.seconds = Math.round((Date.now() - START) / 1000)
  } finally {
    fs.mkdirSync(path.dirname(OUT), { recursive: true })
    // 出错时也把已抓到的学生写出去，后端可以增量入
    if (!out.students.length && out.ok === false && global.__partial) out.students = global.__partial
    fs.writeFileSync(OUT, JSON.stringify(out, null, 1), "utf-8")
    try { if (browser) await browser.disconnect() } catch {}
    console.log(JSON.stringify({
      ok: out.ok, error: out.error || "", out: OUT,
      students: out.stats.students || 0, weeks: out.stats.weeks || 0, seconds: out.stats.seconds || 0
    }))
    process.exit(0)
  }
})()