const puppeteer = require("puppeteer-core")
const fs = require("fs")
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const SID = process.argv[2]
const SCORE = process.argv[3]
const CMTFILE = process.argv[4]
const comment = fs.readFileSync(CMTFILE, "utf8").trim()
const ENTRY = "https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1"

async function mouseClick(p, x, y) {
  await p.mouse.move(x - 18, y - 12, { steps: 5 })
  await p.mouse.move(x, y, { steps: 8 })
  await sleep(230)
  await p.mouse.down()
  await sleep(90)
  await p.mouse.up()
}
async function headOf(p) {
  return p.evaluate(() => ((document.querySelector(".panel_box .personal_info") || {}).innerText || "").replace(/\s+/g, " "))
}
async function openStudent(p, sid) {
  await p.goto(ENTRY, { waitUntil: "domcontentloaded" })
  await sleep(700)
  await p.reload({ waitUntil: "domcontentloaded" })
  await sleep(3500)
  await p.evaluate(() => {
    const el = [...document.querySelectorAll("li,span,div")].find((e) => /^已通过\(\d+篇\)$/.test((e.innerText || "").trim()) && e.children.length === 0)
    if (el) el.click()
  })
  await sleep(1800)
  const ok = await p.evaluate((id) => {
    for (const tr of document.querySelectorAll("tbody tr")) {
      const t = (tr.querySelector("td") || {}).innerText || ""
      if (!t.includes(id)) continue
      const btn = [...tr.querySelectorAll("button")].find((x) => (x.innerText || "").trim() === "查看周志")
      if (btn) { btn.click(); return true }
    }
    return false
  }, sid)
  await sleep(4200)
  const head = await headOf(p)
  return { ok, head, match: head.includes(sid) }
}
;(async () => {
  const b = await puppeteer.connect({ browserURL: "http://127.0.0.1:9222", defaultViewport: null, protocolTimeout: 60000 })
  const p = (await b.pages()).find((x) => x.url().includes("xybsyw.com"))
  await p.bringToFront()
  let opened = null
  for (let attempt = 1; attempt <= 3; attempt++) {
    opened = await openStudent(p, SID)
    console.log("attempt", attempt, JSON.stringify(opened))
    if (opened.match) break
  }
  if (!opened.match) { console.log("HEAD MISMATCH, abort"); await b.disconnect(); return }
  const rect = await p.evaluate(() => {
    const btns = [...document.querySelectorAll("button")].filter((e) => (e.innerText || "").trim() === "重新审批通过" && e.getBoundingClientRect().width > 0)
    if (!btns.length) return null
    const el = btns[btns.length - 1]
    el.scrollIntoView({ block: "center", inline: "center" })
    const q = el.getBoundingClientRect()
    return { x: q.x + q.width / 2, y: q.y + q.height / 2 }
  })
  if (!rect) { console.log("NO BUTTON"); await b.disconnect(); return }
  await mouseClick(p, rect.x, rect.y)
  let box = null
  for (let i = 0; i < 40; i++) {
    await sleep(200)
    const arr = await p.evaluate(() => [...document.querySelectorAll(".review_box")].map((x) => {
      const q = x.getBoundingClientRect()
      return { w: Math.round(q.width), h: Math.round(q.height), input: !!x.querySelector("input.el-input__inner") }
    }))
    box = arr.find((z) => z.w > 100 && z.input)
    if (box) break
  }
  if (!box) { console.log("NO BOX"); await b.disconnect(); return }
  console.log("box", JSON.stringify(box))
  const bad = await p.evaluate(({ sc, cm }) => {
    const box = [...document.querySelectorAll(".review_box")].find((x) => x.getBoundingClientRect().width > 100 && x.querySelector("input.el-input__inner"))
    if (!box) return "no box"
    const set = (el, v, proto) => {
      Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v)
      el.dispatchEvent(new Event("input", { bubbles: true }))
      el.dispatchEvent(new Event("change", { bubbles: true }))
    }
    set(box.querySelector("input.el-input__inner"), String(sc), HTMLInputElement.prototype)
    set(box.querySelector("textarea"), String(cm).slice(0, 1024), HTMLTextAreaElement.prototype)
    return ""
  }, { sc: SCORE, cm: comment })
  console.log("fill", bad || "ok")
  await sleep(600)
  const cRect = await p.evaluate(() => {
    const box = [...document.querySelectorAll(".review_box")].find((x) => x.getBoundingClientRect().width > 100 && x.querySelector("input.el-input__inner"))
    if (!box) return null
    const btn = [...box.querySelectorAll("button")].find((bb) => /确认通过|确定|确认/.test((bb.innerText || "").trim()))
    if (!btn) return null
    const q = btn.getBoundingClientRect()
    return { x: q.x + q.width / 2, y: q.y + q.height / 2 }
  })
  if (cRect) await mouseClick(p, cRect.x, cRect.y)
  for (let i = 0; i < 20; i++) {
    await sleep(700)
    const msg = await p.evaluate(() => [...document.querySelectorAll(".el-message")].map((e) => (e.innerText || "").trim()).filter(Boolean).join(" | "))
    if (msg) { console.log("msg", msg); break }
  }
  await b.disconnect()
})()