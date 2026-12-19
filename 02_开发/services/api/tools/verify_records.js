/**
 * 核验已批周志：切到「已通过」，翻页找到学生，打开抽屉读「操作记录」
 * 用法：node verify_records.js 202412116 202410812
 */
const puppeteer = require("puppeteer-core")
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const ENTRY = "https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1"
const SIDS = process.argv.slice(2)

async function gotoPageN(p, n) {
  const ok = await p.evaluate((num) => {
    const pager = document.querySelector(".el-pager")
    if (!pager) return false
    const li = [...pager.querySelectorAll("li")].find((e) => (e.innerText || "").trim() === String(num))
    if (!li) return false
    li.click()
    return true
  }, n)
  if (ok) await sleep(2200)
  return ok
}

async function clickRow(p, sid) {
  return p.evaluate((id) => {
    for (const tr of document.querySelectorAll("tbody tr")) {
      const cells = [...tr.querySelectorAll("td")]
      if (!cells.length) continue
      if (!(cells[0].innerText || "").replace(/\s+/g, "").includes(id)) continue
      const btn = [...tr.querySelectorAll("button")].find((x) => /查看周志|查看日志/.test((x.innerText || "").trim()))
      if (btn) { btn.click(); return true }
    }
    return false
  }, sid)
}

async function panelText(p, sid) {
  for (let i = 0; i < 24; i++) {
    const hit = await p.evaluate((id) => {
      const ps = [...document.querySelectorAll(".panel_box")].filter((e) => {
        const q = e.getBoundingClientRect()
        return q.width > 300 && q.x > 100 && q.x + q.width <= innerWidth + 2
      })
      for (const e of ps) {
        const t = (e.innerText || "").replace(/\s+/g, " ")
        if (t.includes(id) && t.includes("操作记录")) {
          const head = ((e.querySelector(".personal_info") || {}).innerText || "").replace(/\s+/g, " ")
          const j = t.indexOf("操作记录")
          return { head: head.slice(0, 30), op: t.slice(j, j + 300) }
        }
      }
      return null
    }, sid)
    if (hit) return hit
    await sleep(500)
  }
  return null
}

;(async () => {
  const b = await puppeteer.connect({ browserURL: "http://127.0.0.1:9222", defaultViewport: null, protocolTimeout: 60000 })
  const p = (await b.pages()).find((x) => x.url().includes("xybsyw.com"))
  await p.bringToFront()
  for (const sid of SIDS) {
    await p.goto(ENTRY, { waitUntil: "domcontentloaded" })
    await sleep(700)
    await p.reload({ waitUntil: "domcontentloaded" })
    await sleep(4000)
    await p.evaluate(() => {
      for (const b of document.querySelectorAll("button")) if (/^(我知道了|知道了)$/.test((b.innerText || "").trim())) b.click()
    })
    const tabbed = await p.evaluate(() => {
      const el = [...document.querySelectorAll("li,span,div")].find((e) => /^已通过\(\d+篇\)$/.test((e.innerText || "").trim()) && e.children.length === 0)
      if (!el) return false
      el.click(); return true
    })
    if (!tabbed) { console.log(JSON.stringify({ sid, err: "tab not found" })); continue }
    await sleep(2300)
    let clicked = await clickRow(p, sid)
    for (let n = 2; !clicked && n <= 6; n++) {
      if (!(await gotoPageN(p, n))) break
      clicked = await clickRow(p, sid)
    }
    if (!clicked) { console.log(JSON.stringify({ sid, err: "row not found" })); continue }
    const hit = await panelText(p, sid)
    console.log(JSON.stringify({ sid, ok: !!hit, ...(hit || {}) }))
  }
  await b.disconnect()
})().catch((e) => { console.log("ERR", e.message) })