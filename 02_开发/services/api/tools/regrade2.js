/**
 * 重新批阅（带结果核验）：node regrade2.js <jsonFile>
 */
const puppeteer = require("puppeteer-core")
const fs = require("fs")
const path = require("path")
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const ENTRY = "https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1"

const panelInfo = (p) =>
  p.evaluate(() => {
    const boxes = [...document.querySelectorAll(".panel_box")].filter((x) => {
      const r = x.getBoundingClientRect()
      return r.width > 100 && r.x < innerWidth - 100
    })
    const b = boxes[boxes.length - 1]
    if (!b) return { open: false, head: "", text: "" }
    return {
      open: true,
      head: ((b.querySelector(".personal_info") || {}).innerText || "").replace(/\s+/g, " ").slice(0, 26),
      text: (b.innerText || "").replace(/\s+/g, " "),
    }
  })

async function closeDrawer(p) {
  for (let i = 0; i < 3; i++) {
    if (!(await panelInfo(p)).open) return true
    await p.evaluate(() => {
      const b = document.querySelector(".close_panel")
      if (b) b.click()
      else {
        const i2 = document.querySelector(".icon-ic_tongyong_guanbi")
        if (i2) i2.click()
      }
    })
    await sleep(1200)
  }
  return !(await panelInfo(p)).open
}

const clickTab = (p, name) =>
  p.evaluate((n) => {
    const re = new RegExp("^" + n + "\\(\\d+篇\\)$")
    const el = [...document.querySelectorAll("li,span,div")].find((e) => re.test((e.innerText || "").trim()) && e.children.length === 0)
    if (!el) return false
    el.click()
    return true
  }, name)

async function openStudent(p, sid) {
  const n = await p.evaluate((id) => {
    for (const tr of document.querySelectorAll("tbody tr")) {
      const t = (tr.querySelector("td") || {}).innerText || ""
      if (!t.includes(id)) continue
      const btn = [...tr.querySelectorAll("button")].find((x) => (x.innerText || "").trim() === "查看周志")
      if (btn) {
        btn.click()
        return 1
      }
    }
    return 0
  }, sid)
  if (!n) return false
  const deadline = Date.now() + 15000
  while (Date.now() < deadline) {
    const st = await panelInfo(p)
    if (st.open && st.head.includes(sid)) return true
    await sleep(400)
  }
  return false
}

const hasPopover = (p) =>
  p.evaluate(() =>
    [...document.querySelectorAll(".review_box")].some((x) => {
      const r = x.getBoundingClientRect()
      const op = Number(getComputedStyle(x).opacity || 1)
      return r.width > 100 && r.x > 0 && r.x < innerWidth && op > 0.5 && !!x.querySelector("input.el-input__inner")
    }),
  )

const fillBox = (p, score, comment) =>
  p.evaluate(
    ({ sc, cm }) => {
      const bx = [...document.querySelectorAll(".review_box")].find((x) => {
        const r = x.getBoundingClientRect()
        return r.width > 100 && r.x > 0 && r.x < innerWidth && !!x.querySelector("input.el-input__inner")
      })
      if (!bx) return "no box"
      const set = (el, v, proto) => {
        Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v)
        el.dispatchEvent(new Event("input", { bubbles: true }))
        el.dispatchEvent(new Event("change", { bubbles: true }))
      }
      set(bx.querySelector("input.el-input__inner"), String(sc), HTMLInputElement.prototype)
      set(bx.querySelector("textarea"), String(cm).slice(0, 1024), HTMLTextAreaElement.prototype)
      return ""
    },
    { sc: score, cm: comment },
  )

async function main() {
  const list = JSON.parse(fs.readFileSync(process.argv[2], "utf8"))
  const b = await puppeteer.connect({ browserURL: "http://127.0.0.1:9222", defaultViewport: null, protocolTimeout: 60000 })
  const p = (await b.pages()).find((x) => x.url().includes("xybsyw.com"))
  await p.goto(ENTRY, { waitUntil: "domcontentloaded" })
  await sleep(2500)
  await p.evaluate(() => {
    for (const btn of document.querySelectorAll("button")) if (/^(我知道了|知道了)$/.test((btn.innerText || "").trim())) btn.click()
  })
  const out = []
  for (const it of list) {
    const rec = { sid: it.sid, ok: false }
    try {
      await closeDrawer(p)
      await clickTab(p, "已通过")
      await sleep(1500)
      if (!(await openStudent(p, it.sid))) {
        rec.err = "抽屉打不开/学号不符"
        rec.head = (await panelInfo(p)).head
        out.push(rec)
        console.log(JSON.stringify(rec))
        continue
      }
      // 最多点 3 次「重新审批通过」，直到弹出评分框
      let popped = false
      for (let k = 0; k < 3 && !popped; k++) {
        const c = await p.evaluate(() => {
          const btns = [...document.querySelectorAll("button")].filter((x) => (x.innerText || "").trim() === "重新审批通过" && x.getBoundingClientRect().width > 0)
          if (!btns.length) return false
          btns[btns.length - 1].click()
          return true
        })
        if (!c) {
          rec.err = "没有重新审批通过按钮"
          break
        }
        for (let i = 0; i < 8; i++) {
          await sleep(400)
          if (await hasPopover(p)) {
            popped = true
            break
          }
        }
      }
      if (!popped) {
        rec.err = "未弹出评分框"
      } else {
        const f = await fillBox(p, it.score, it.comment)
        if (f) rec.err = f
        else {
          const okConfirm = await p.evaluate(() => {
            const bx = [...document.querySelectorAll(".review_box")].find((x) => {
              const r = x.getBoundingClientRect()
              return r.width > 100 && r.x > 0 && r.x < innerWidth
            })
            if (!bx) return false
            const btn = [...bx.querySelectorAll("button")].find((x) => /确认/.test((x.innerText || "").trim()))
            if (!btn) return false
            btn.click()
            return true
          })
          let msg = ""
          for (let i = 0; i < 25; i++) {
            await sleep(600)
            msg = await p.evaluate(() => [...document.querySelectorAll(".el-message")].map((e) => (e.innerText || "").trim()).join("|"))
            if (/成功/.test(msg)) break
          }
          rec.msg = msg
          rec.submitted = /成功/.test(msg)
        }
      }
      // 核验：重开该生，看操作记录里是否是最新评语
      await sleep(1200)
      await closeDrawer(p)
      await clickTab(p, "已通过")
      await sleep(1500)
      if (await openStudent(p, it.sid)) {
        const st = await panelInfo(p)
        const idx = st.text.indexOf("操作记录")
        const seg = idx >= 0 ? st.text.slice(idx, idx + 260) : ""
        rec.verified = seg.includes(it.comment.slice(0, 10))
        rec.record = seg.slice(0, 120)
        rec.ok = !!rec.verified
      } else {
        rec.err = (rec.err || "") + " 核验时抽屉打不开"
      }
    } catch (e) {
      rec.err = String((e && e.message) || e)
    }
    console.log(JSON.stringify(rec))
    out.push(rec)
    await sleep(600)
  }
  console.log("SUMMARY " + JSON.stringify(out.map((x) => ({ sid: x.sid, ok: x.ok, err: x.err, verified: x.verified }))))
  await b.disconnect()
}

main().catch((e) => {
  console.log("FATAL " + String(e))
  process.exit(0)
})