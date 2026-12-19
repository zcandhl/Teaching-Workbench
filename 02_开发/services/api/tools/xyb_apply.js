/**
 * 校友邦周志批阅写回（安全版）
 * 用法：node xyb_apply.js --sid=202412126 --score=88 --comment-file=path.txt [--dry=1]
 * 输出：最后一行 JSON {ok, sid, name, mode, score, verified, record}
 *
 * 安全约束：
 *  1. 打开抽屉后必须校验「抽屉姓名+学号」包含目标学号，不符则刷新重试，3 次仍不符直接中止；
 *  2. 每次批阅前强制 reload，清掉上一位学生残留抽屉；
 *  3. 底部按钮按实际文案自动判定 first(审批通过) / again(重新审批通过)；
 *  4. 点击一律用真实鼠标事件（element.click 会被站点「点外部关闭」吞掉）；
 *  5. 提交后回读「操作记录」，评语前缀不一致即报失败。
 *
 * 2026-12-12 修复：页面里存在预渲染的离屏 panel_box 副本，按「最后一个按钮」取坐标会点到
 * 视口外（实测 x=2481 > 视口 1920），表现为「评分框未出现」。改为只在视口内的
 * .panel_box 里取元素，且等坐标稳定后再用真实鼠标点击。
 */
const puppeteer = require("puppeteer-core")
const fs = require("fs")

const ENTRY = "https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1"
const CDP = process.env.XYB_CDP || "http://127.0.0.1:9222"
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

function arg(name, def = "") {
  const hit = process.argv.find((a) => a.startsWith(`--${name}=`))
  return hit ? hit.slice(name.length + 3) : def
}

const SID = arg("sid")
const SCORE = Number(arg("score", "85"))
const CMT_FILE = arg("comment-file")
const DRY = arg("dry", "") === "1"

if (!SID || !CMT_FILE) {
  console.log(JSON.stringify({ ok: false, error: "缺少 --sid 或 --comment-file" }))
  process.exit(0)
}

const comment = fs.readFileSync(CMT_FILE, "utf8").replace(/^\uFEFF/, "").trim()

async function mouseClick(p, x, y) {
  await p.mouse.move(x - 18, y - 12, { steps: 5 })
  await p.mouse.move(x, y, { steps: 8 })
  await sleep(230)
  await p.mouse.down()
  await sleep(90)
  await p.mouse.up()
}

// 视口内的抽屉（离屏预渲染副本一律排除）
const VIS = `[...document.querySelectorAll(".panel_box")].filter((p) => {
    const q = p.getBoundingClientRect()
    return q.width > 300 && q.x > -50 && q.x + q.width <= innerWidth + 2
  }).pop()`

async function headOf(p) {
  return p.evaluate(() => {
    const panel = [...document.querySelectorAll(".panel_box")].find((e) => {
      const q = e.getBoundingClientRect()
      return q.x + q.width <= innerWidth + 2 && q.x > 100
    })
    if (!panel) return ""
    const el = panel.querySelector(".personal_info")
    return el ? (el.innerText || "").replace(/\s+/g, " ") : ""
  })
}

// 抽屉是否真的滑进视口（关闭状态 x=innerWidth，抽屉宽 1024）
async function drawerOpen(p) {
  return p.evaluate(() => {
    const panel = [...document.querySelectorAll(".panel_box")].pop()
    if (!panel) return 0
    const q = panel.getBoundingClientRect()
    return q.x + q.width <= innerWidth + 2 && q.x > 100 ? Math.round(q.x) : 0
  })
}

async function waitDrawer(p, ms = 9000) {
  const end = Date.now() + ms
  while (Date.now() < end) {
    const x = await drawerOpen(p)
    if (x) return x
    await sleep(400)
  }
  return 0
}

async function openStudent(p, sid) {
  await p.goto(ENTRY, { waitUntil: "domcontentloaded" })
  await sleep(700)
  await p.reload({ waitUntil: "domcontentloaded" })
  await sleep(3500)
  // 关掉站点公告层
  await p.evaluate(() => {
    for (const b of document.querySelectorAll("button")) {
      if (/^(我知道了|知道了)$/.test((b.innerText || "").trim())) b.click()
    }
  })
  // 先试「待批阅」，再试「已通过」，最后「全部状态」
  for (const tab of ["待批阅", "已通过", "全部状态"]) {
    const clicked = await p.evaluate((t) => {
      const el = [...document.querySelectorAll("li,span,div")].find(
        (e) => (e.innerText || "").trim().startsWith(t) && e.children.length === 0 && e.getBoundingClientRect().width > 0
      )
      if (!el) return false
      el.click()
      return true
    }, tab)
    if (!clicked) continue
    await sleep(1800)
    // 行内「查看周志」用脚本点击（真实鼠标点会被滚动/遮挡吞掉），抽屉滑出后再核对姓名
    for (let attempt = 1; attempt <= 3; attempt++) {
      const ok = await p.evaluate((id) => {
        for (const tr of document.querySelectorAll("tbody tr")) {
          const t = (tr.querySelector("td") || {}).innerText || ""
          if (!t.includes(id)) continue
          const b = [...tr.querySelectorAll("button")].find((x) => /查看周志|查看日志/.test((x.innerText || "").trim()))
          if (b) { b.click(); return true }
        }
        return false
      }, sid)
      if (!ok) break
      const openX = await waitDrawer(p, attempt === 1 ? 10000 : 6000)
      if (!openX) continue
      await sleep(1200)
      const head = await headOf(p)
      if (head.includes(sid)) return { ok: true, head, tab }
    }
  }
  return { ok: false, head: await headOf(p) }
}

function prefix(s, n = 12) {
  return (s || "").replace(/\s+/g, "").slice(0, n)
}

;(async () => {
  const browser = await puppeteer.connect({ browserURL: CDP, defaultViewport: null, protocolTimeout: 60000 })
  const page = (await browser.pages()).find((x) => x.url().includes("xybsyw.com"))
  if (!page) {
    console.log(JSON.stringify({ ok: false, error: "专用 Chrome 里没有校友邦页面" }))
    await browser.disconnect()
    return
  }
  await page.bringToFront()

  let opened = null
  for (let i = 1; i <= 3; i++) {
    opened = await openStudent(page, SID)
    if (opened.ok) break
    console.log(`[warn] 第 ${i} 次打开抽屉姓名不匹配：${opened.head.slice(0, 30)}`)
  }
  if (!opened.ok) {
    console.log(JSON.stringify({ ok: false, error: "抽屉姓名与学号不一致，已中止", head: opened.head }))
    await browser.disconnect()
    return
  }
  const name = (opened.head.match(/^(.+?)\s*\d{6,}/) || [])[1] || ""

  // 页面上有成对的离屏副本，只认「落在视口内」的元素，等坐标稳定再点
  async function measureBtn(label) {
    return page.evaluate((lb) => {
      const ok = (e) => {
        const q = e.getBoundingClientRect()
        return q.width > 0 && q.height > 0 && q.x >= 0 && q.y >= 0 && q.x + q.width <= innerWidth + 2 && q.y + q.height <= innerHeight + 2
      }
      const btns = [...document.querySelectorAll("button")].filter((e) => (e.innerText || "").trim() === lb && ok(e))
      if (!btns.length) return null
      btns.sort((a, b) => b.getBoundingClientRect().top - a.getBoundingClientRect().top)
      const q = btns[0].getBoundingClientRect()
      return { x: q.x + q.width / 2, y: q.y + q.height / 2, vw: innerWidth, vh: innerHeight }
    }, label)
  }

  let btn = null
  for (const label of ["审批通过", "重新审批通过"]) {
    const r = await measureBtn(label)
    if (r) { btn = { label, ...r }; break }
  }
  if (!btn) {
    console.log(JSON.stringify({ ok: false, sid: SID, name, error: "底部没有审批按钮" }))
    await browser.disconnect()
    return
  }
  const mode = btn.label === "重新审批通过" ? "again" : "first"

  async function findBox(steps = 20) {
    for (let i = 0; i < steps; i++) {
      await sleep(200)
      const hit = await page.evaluate(() => {
        const ok = (e) => {
          const q = e.getBoundingClientRect()
          return q.width > 100 && q.height > 80 && q.x >= 0 && q.y >= 0 && q.x + q.width <= innerWidth + 2 && q.y + q.height <= innerHeight + 2
        }
        const x = [...document.querySelectorAll(".review_box")].find((b) => ok(b) && !!b.querySelector("input.el-input__inner"))
        return x ? { w: Math.round(x.getBoundingClientRect().width) } : null
      })
      if (hit) return hit
    }
    return null
  }

  let box = null
  for (let round = 1; round <= 4; round++) {
    const b = await measureBtn(btn.label)
    if (!b) break
    if (b.x > b.vw - 4 || b.y > b.vh - 4 || b.x < 4) {
      await sleep(600)
      continue
    }
    await mouseClick(page, b.x, b.y)
    box = await findBox(round === 1 ? 25 : 15)
    if (box) break
    await sleep(600)
  }
  if (!box) {
    console.log(JSON.stringify({ ok: false, sid: SID, name, mode, error: "评分框未出现" }))
    await browser.disconnect()
    return
  }

  const bad = await page.evaluate(
    ({ sc, cm }) => {
      const ok = (e) => {
        const q = e.getBoundingClientRect()
        return q.width > 100 && q.height > 80 && q.x >= 0 && q.y >= 0 && q.x + q.width <= innerWidth + 2 && q.y + q.height <= innerHeight + 2
      }
      const box = [...document.querySelectorAll(".review_box")].find((x) => ok(x) && !!x.querySelector("input.el-input__inner"))
      if (!box) return "no box"
      const set = (el, v, proto) => {
        Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v)
        el.dispatchEvent(new Event("input", { bubbles: true }))
        el.dispatchEvent(new Event("change", { bubbles: true }))
      }
      set(box.querySelector("input.el-input__inner"), String(sc), HTMLInputElement.prototype)
      set(box.querySelector("textarea"), String(cm).slice(0, 1024), HTMLTextAreaElement.prototype)
      return ""
    },
    { sc: SCORE, cm: comment }
  )
  if (bad) {
    console.log(JSON.stringify({ ok: false, sid: SID, name, mode, error: bad }))
    await browser.disconnect()
    return
  }

  if (DRY) {
    await page.screenshot({ path: require("path").join(__dirname, `xyb_dry_${SID}.png`) })
    console.log(JSON.stringify({ ok: true, dry: true, sid: SID, name, mode, score: SCORE }))
    await browser.disconnect()
    return
  }

  await sleep(600)
  const cRect = await page.evaluate(() => {
    const ok = (e) => {
      const q = e.getBoundingClientRect()
      return q.width > 100 && q.height > 80 && q.x >= 0 && q.y >= 0 && q.x + q.width <= innerWidth + 2 && q.y + q.height <= innerHeight + 2
    }
    const box = [...document.querySelectorAll(".review_box")].find((x) => ok(x) && !!x.querySelector("input.el-input__inner"))
    if (!box) return null
    const b = [...box.querySelectorAll("button")].find((bb) => /确认通过|确定|确认/.test((bb.innerText || "").trim()))
    if (!b) return null
    const q = b.getBoundingClientRect()
    return { x: q.x + q.width / 2, y: q.y + q.height / 2 }
  })
  if (cRect) await mouseClick(page, cRect.x, cRect.y)

  let msg = ""
  for (let i = 0; i < 20; i++) {
    await sleep(700)
    msg = await page.evaluate(() =>
      [...document.querySelectorAll(".el-message")].map((e) => (e.innerText || "").trim()).filter(Boolean).join(" | ")
    )
    if (msg) break
  }

  // 回读核验：重开抽屉读「操作记录」
  await sleep(1200)
  const back = await openStudent(page, SID)
  let record = ""
  if (back.ok) {
    record = await page.evaluate(() => {
      const pi = [...document.querySelectorAll(".personal_info")].find((e) => {
        const q = e.getBoundingClientRect()
        return q.width > 100 && q.x >= 0 && q.x + q.width <= innerWidth + 2
      })
      if (!pi) return ""
      let n = pi
      for (let i = 0; i < 12 && n; i++) {
        if ((n.innerText || "").includes("操作记录")) break
        n = n.parentElement
      }
      const txt = ((n || pi).innerText || "").replace(/\s+/g, " ")
      const i = txt.indexOf("操作记录")
      return i >= 0 ? txt.slice(i, i + 320) : ""
    })
  }
  const verified = !!record && record.replace(/\s+/g, "").includes(prefix(comment, 12))
  console.log(
    JSON.stringify({
      ok: verified,
      sid: SID,
      name,
      mode,
      score: SCORE,
      message: msg,
      verified,
      record: record.slice(0, 240),
    })
  )
  await browser.disconnect()
})().catch((e) => {
  console.log(JSON.stringify({ ok: false, sid: SID, error: String(e && e.message ? e.message : e).slice(0, 200) }))
  process.exit(0)
})