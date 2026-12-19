/**
 * 列出校友邦「待批阅」周志并附带正文（供 AI 生成评语）
 * 用法：node xyb_pending.js [--max=10]
 * 输出：单行 JSON {ok, counts, term, items:[{sid,name,title,status,metas,weeks,body}]}
 */
const puppeteer = require("puppeteer-core")
const ENTRY = "https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1"
const CDP = process.env.XYB_CDP || "http://127.0.0.1:9222"
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

function arg(name, def = "") {
  const hit = process.argv.find((a) => a.startsWith(`--${name}=`))
  return hit ? hit.slice(name.length + 3) : def
}
const MAX = Number(arg("max", "10"))

;(async () => {
  const browser = await puppeteer.connect({ browserURL: CDP, defaultViewport: null, protocolTimeout: 60000 })
  const page = (await browser.pages()).find((x) => x.url().includes("xybsyw.com"))
  if (!page) {
    console.log(JSON.stringify({ ok: false, error: "专用 Chrome 未打开校友邦" }))
    await browser.disconnect()
    return
  }
  await page.bringToFront()
  await page.goto(ENTRY, { waitUntil: "domcontentloaded" })
  await sleep(800)
  await page.reload({ waitUntil: "domcontentloaded" })
  await sleep(3800)
  await page.evaluate(() => {
    for (const b of document.querySelectorAll("button")) {
      if (/^(我知道了|知道了)$/.test((b.innerText || "").trim())) b.click()
    }
  })
  // 切到待批阅
  const tabbed = await page.evaluate(() => {
    const el = [...document.querySelectorAll("li,span,div")].find(
      (e) => (e.innerText || "").trim().startsWith("待批阅") && e.children.length === 0 && e.getBoundingClientRect().width > 0
    )
    if (!el) return false
    el.click()
    return true
  })
  await sleep(2200)

  const snapshot = await page.evaluate(() => {
    const tabs = [...document.querySelectorAll("li,span,div")]
      .filter((e) => e.children.length === 0 && /^(待批阅|已通过|已退回|全部状态)\(\d+篇\)$/.test((e.innerText || "").replace(/\s+/g, "")))
      .map((e) => (e.innerText || "").replace(/\s+/g, ""))
    const rows = [...document.querySelectorAll("tbody tr")]
      .filter((tr) => tr.getBoundingClientRect().height > 10)
      .map((tr) => [...tr.querySelectorAll("td")].map((td) => (td.innerText || "").replace(/\s+/g, " ").trim()))
      .filter((cells) => cells.length >= 3)
    return { tabs, rows }
  })

  // 每行第一个单元格通常是「姓名 /学号」
  const targets = []
  for (const cells of snapshot.rows) {
    const m = (cells[0] || "").match(/(\S+?)\s*\/?\s*(\d{9,})/)
    if (!m) continue
    const sid = m[2]
    if (targets.some((t) => t.sid === sid)) continue
    targets.push({ sid, name: m[1] })
    if (targets.length >= MAX) break
  }

  const items = []
  for (const t of targets) {
    const opened = await page.evaluate((id) => {
      for (const tr of document.querySelectorAll("tbody tr")) {
        const tx = (tr.querySelector("td") || {}).innerText || ""
        if (!tx.includes(id)) continue
        const b = [...tr.querySelectorAll("button")].find((x) => /查看周志|查看日志/.test((x.innerText || "").trim()))
        if (b) { b.click(); return true }
      }
      return false
    }, t.sid)
    if (!opened) continue
    await sleep(3800)
    const detail = await page.evaluate(() => {
      const pb = document.querySelector(".panel_box")
      if (!pb) return null
      const q = (s) => (pb.querySelector(s) || {}).innerText || ""
      const weeks = [...pb.querySelectorAll(".list ul li")].map((li) => (li.innerText || '').trim()).filter(Boolean)
      return {
        head: q(".personal_info").replace(/\s+/g, " ").trim(),
        title: (q(".blogs_info .name") || "").trim(),
        metas: (q(".blogs_info") || "").replace(/\s+/g, " ").trim(),
        body: (q(".article_info") || "").trim(),
        weeks,
      }
    })
    if (detail && detail.head.includes(t.sid)) {
      const name = (detail.head.match(/^(.+?)\s*\d{6,}/) || [])[1] || t.name
      items.push({ sid: t.sid, name, ...detail })
    }
    // 关抽屉
    await page.evaluate(() => {
      const c = document.querySelector(".close_panel")
      if (c) c.click()
    })
    await sleep(1200)
  }

  console.log(JSON.stringify({ ok: true, tabs: snapshot.tabs, count: items.length, items }))
  await browser.disconnect()
})().catch((e) => {
  console.log(JSON.stringify({ ok: false, error: String(e && e.message ? e.message : e).slice(0, 200) }))
  process.exit(0)
})