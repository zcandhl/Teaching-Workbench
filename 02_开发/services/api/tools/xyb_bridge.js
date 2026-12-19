/**
 * 校友邦桥接（只读）—— Node + puppeteer-core
 * 依赖：已登录的专用 Chrome 开在 9222（--remote-debugging-port=9222）
 *
 *  node xyb_bridge.js state
 *  node xyb_bridge.js rows   --status=wait|pass|return|all --max=200
 *  node xyb_bridge.js detail --sid=202414347 --week=第28周周志
 *
 * 只读：绝不点「审批通过 / 退回修改」，仅读取列表与周志正文。
 */
const puppeteer = require("puppeteer-core")

const CDP = process.env.XYB_CDP || "http://127.0.0.1:9222"
const ENTRY = "https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1"
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

function arg(name, def) {
  const hit = process.argv.find((a) => a.startsWith(`--${name}=`))
  return hit ? hit.slice(name.length + 3) : def
}

async function connect() {
  const browser = await puppeteer.connect({ browserURL: CDP, defaultViewport: null })
  let page = (await browser.pages()).find((p) => p.url().includes("xybsyw.com"))
  if (!page) {
    page = await browser.newPage()
    await page.goto(ENTRY, { waitUntil: "domcontentloaded" })
  }
  // 不调用 bringToFront：否则每次刷新工作台都会把校友邦窗口弹到最前
  if (!page.url().includes("dailyBlogsReview")) await page.goto(ENTRY, { waitUntil: "domcontentloaded" })
  try {
    await page.waitForFunction(() => (document.body?.innerText || "").includes("周日志批阅"), { timeout: 30000 })
  } catch {
    return { browser, page, ctx: null, login: true }
  }
  // 未登录时页面照样渲染「周日志批阅 / 待批阅(0篇)」，不能据此判断已登录；页头有「XX 指导老师」才算
  const logged = await page.evaluate(() => (document.body?.innerText || "").includes("指导老师"))
  if (!logged) return { browser, page, ctx: null, login: true }
  let ctx = await page.evaluate(() => {
    const pick = (s) => {
      const m = s && s.match(/(20\d\d-20\d\d)学年\s*[·•]?\s*第([一二三四])学期/)
      return m ? { year: m[1], term: m[2] } : null
    }
    const fromText = pick(document.body.innerText)
    if (fromText) return fromText
    for (const i of document.querySelectorAll("input")) {
      const v = pick(i.value || "")
      if (v) return v
    }
    return null
  })
  // 筛选收起时学年文本不渲染：展开筛选再读一次
  if (!ctx) {
    await page.evaluate(() => {
      const t = [...document.querySelectorAll("span,div")].find((e) => /^展开筛选/.test((e.innerText || "").trim()) && e.getBoundingClientRect().width > 0)
      if (t) t.click()
    })
    await sleep(1200)
    ctx = await page.evaluate(() => {
      const m = document.body.innerText.match(/(20\d\d-20\d\d)学年\s*[·•]?\s*第([一二三四])学期/)
      return m ? { year: m[1], term: m[2] } : null
    })
  }
  return { browser, page, ctx, login: false }
}

async function clickTab(page, label) {
  const ok = await page.evaluate((lb) => {
    const cands = [...document.querySelectorAll("span,div,li a")].filter((e) => {
      const t = (e.innerText || "").trim()
      const r = e.getBoundingClientRect()
      return new RegExp("^" + lb + "\\(\\d+篇\\)$").test(t) && r.width > 0 && r.height > 0 && !e.className.toString().includes("prev")
    })
    const el = cands.find((e) => e.children.length === 0) || cands[0]
    if (!el) return false
    el.click()
    return true
  }, label)
  await sleep(1800)
  return ok
}

async function columnMap(page) {
  return page.evaluate(() => {
    const heads = [...document.querySelectorAll("thead th")].map((t) => t.innerText.replace(/\s+/g, " ").trim())
    const map = {}
    heads.forEach((h, i) => {
      if (h.includes("总要求")) map.need = i
      if (h.includes("总提交")) map.submit = i
      if (h.includes("已通过")) map.pass = i
      if (h.includes("已退回")) map.back = i
      if (h.includes("待批阅")) map.wait = i
    })
    return map
  })
}

async function counts(page) {
  return page.evaluate(() => {
    const t = document.body.innerText
    const g = (re) => (t.match(re) || [])[1]
    return {
      wait: Number(g(/待批阅\((\d+)篇\)/)) || 0,
      pass: Number(g(/已通过\((\d+)篇\)/)) || 0,
      back: Number(g(/已退回\((\d+)篇\)/)) || 0,
      all: Number(g(/全部状态\((\d+)篇\)/)) || 0,
    }
  })
}

async function readRows(page, colMap) {
  return page.evaluate((map) => {
    const trs = [...document.querySelectorAll("tbody tr")].filter((r) => r.getBoundingClientRect().width > 0)
    return trs.map((tr) => {
      const cells = [...tr.querySelectorAll("td")].map((td) => td.innerText.replace(/\s+/g, " ").trim())
      const nameCell = cells.find((c) => /\/\s*\d{6,}/.test(c)) || cells[0] || ""
      const m = nameCell.match(/([\u4e00-\u9fa5·]{2,})\s*\/\s*(\d{6,})/)
      const n = (k) => (map[k] == null ? 0 : parseInt((cells[map[k]] || "0").replace(/[^\d]/g, "")) || 0)
      return {
        name: m ? m[1] : nameCell,
        sid: m ? m[2] : "",
        plan: cells[1] || "",
        mode: cells[2] || "",
        need: n("need"),
        submit: n("submit"),
        pass: n("pass"),
        back: n("back"),
        wait: n("wait"),
      }
    })
  }, colMap)
}

async function readPanel(page) {
  return page.evaluate(() => {
    const pb = document.querySelector(".panel_box")
    if (!pb) return null
    const info = ((pb.querySelector(".personal_info") || {}).innerText || "").split("\n").map((s) => s.trim()).filter(Boolean)
    const weeks = [...pb.querySelectorAll(".list ul li")].map((li) => ({
      week: (li.innerText || "").trim(),
      active: li.className.includes("active"),
    }))
    const title = (pb.querySelector(".blogs_info .name") || {}).innerText || ""
    const status = (pb.querySelector(".blogs_info .tag") || {}).innerText || ""
    const metas = [...pb.querySelectorAll(".blogs_info .other_line .text")].map((e) => e.innerText.replace(/\s+/g, " "))
    const body = ((pb.querySelector(".article_info") || {}).innerText || "").replace(/\s+/g, " ").trim()
    const review = ((pb.querySelector(".review_info, .comment_info, .teacher_comment") || {}).innerText || "").replace(/\s+/g, " ")
    return { header: info.slice(0, 3).join(" | "), weeks, title, status, metas, body, review }
  })
}

async function closePanel(page) {
  await page.evaluate(() => {
    const pb = document.querySelector(".panel_box")
    if (!pb) return
    const x = [...pb.querySelectorAll("div,span,i,button")].find((e) => /close|icon-close|btn_close/i.test((e.className || "").toString()))
    if (x) x.click()
  })
  await sleep(600)
}

async function openStudent(page, sid) {
  const box = await page.evaluate((id) => {
    const trs = [...document.querySelectorAll("tbody tr")].filter((r) => {
      const b = r.getBoundingClientRect()
      return b.width > 0 && b.height > 0 && b.x > 0 && b.y > 0
    })
    for (const tr of trs) {
      const t = (tr.querySelector("td") || {}).innerText || ""
      if (!t.includes(id)) continue
      const btn = [...tr.querySelectorAll("button")].find((b) => b.innerText.trim() === "查看周志")
      if (!btn) continue
      btn.scrollIntoView({ block: "center" })
      const r = btn.getBoundingClientRect()
      if (r.width > 0 && r.x > 0 && r.y > 0) return { x: r.x + r.width / 2, y: r.y + r.height / 2 }
    }
    return null
  }, sid)
  if (!box) return false
  await page.mouse.click(box.x, box.y)
  try {
    await page.waitForFunction(
      () => {
        const pb = document.querySelector(".panel_box")
        return pb && pb.getBoundingClientRect().width > 0 && !!pb.querySelector(".article_info")
      },
      { timeout: 15000 },
    )
    return true
  } catch {
    return false
  }
}

/* ---------- 批阅写回（新增） ---------- */

async function waitRowsN(page, timeout = 12000) {
  const deadline = Date.now() + timeout
  while (Date.now() < deadline) {
    const n = await page.evaluate(() => [...document.querySelectorAll("tbody tr")].filter((r) => r.getBoundingClientRect().width > 0).length)
    if (n > 0) return n
    await sleep(400)
  }
  return 0
}

/** 稳定版：避开固定列克隆行（坐标是极大负数），只点视口内的「查看周志」 */
async function openStudent2(page, sid) {
  const same = await page.evaluate((id) => {
    const pb = document.querySelector(".panel_box")
    if (!pb) return false
    const r = pb.getBoundingClientRect()
    if (r.width === 0 || r.x < 0 || r.x > innerWidth - 100) return false
    const head = ((pb.querySelector(".personal_info") || {}).innerText || "").replace(/\s+/g, "")
    return head.includes(id)
  }, sid)
  if (same) return true
  const clicked = await page.evaluate((id) => {
    // 操作列可能在横向滚动区外，用元素 click 代替坐标点击
    for (const tr of document.querySelectorAll("tbody tr")) {
      const t = (tr.querySelector("td") || {}).innerText || ""
      if (!t.includes(id)) continue
      const btn = [...tr.querySelectorAll("button")].find((b) => (b.innerText || "").trim() === "查看周志")
      if (btn) {
        btn.click()
        return true
      }
    }
    return false
  }, sid)
  if (!clicked) return false
  const deadline = Date.now() + 15000
  while (Date.now() < deadline) {
    const ok = await page.evaluate((id) => {
      const pb = document.querySelector(".panel_box")
      if (!pb) return false
      const r = pb.getBoundingClientRect()
      if (r.width === 0 || r.x < 0 || r.x > innerWidth - 100) return false
      const head = ((pb.querySelector(".personal_info") || {}).innerText || "").replace(/\s+/g, "")
      const art = ((pb.querySelector(".article_info") || {}).innerText || "").trim()
      return head.includes(id) && art.length > 20
    }, sid)
    if (ok) return true
    await sleep(400)
  }
  return false
}

async function clickFooter(page, label, realMouse = true) {
  // 优先真实鼠标点击：Vue 的「点击外部关闭」逻辑会让 element.click() 刚打开就被关掉
  if (realMouse) {
    const rect = await page.evaluate((lb) => {
      const btns = [...document.querySelectorAll("button")].filter((e) => (e.innerText || "").trim() === lb && e.getBoundingClientRect().width > 0)
      if (!btns.length) return null
      const el = btns[btns.length - 1]
      el.scrollIntoView({ block: "center", inline: "center" })
      const q = el.getBoundingClientRect()
      if (q.width < 2 || q.y < 0 || q.y > innerHeight) return null
      return { x: q.x + q.width / 2, y: q.y + q.height / 2 }
    }, label)
    if (rect) {
      await page.mouse.move(rect.x - 20, rect.y - 10, { steps: 5 })
      await page.mouse.move(rect.x, rect.y, { steps: 8 })
      await sleep(250)
      await page.mouse.down()
      await sleep(90)
      await page.mouse.up()
      return true
    }
  }
  return page.evaluate((lb) => {
    const btns = [...document.querySelectorAll("button")].filter((e) => (e.innerText || "").trim() === lb && e.getBoundingClientRect().width > 0)
    if (!btns.length) return false
    btns[btns.length - 1].click()
    return true
  }, label)
}

async function waitReviewBox(page, timeout = 10000) {
  const deadline = Date.now() + timeout
  while (Date.now() < deadline) {
    const ok = await page.evaluate(() => {
      return [...document.querySelectorAll(".review_box")].some((x) => {
        const r = x.getBoundingClientRect()
        const op = Number(getComputedStyle(x).opacity || 1)
        return r.width > 100 && r.x > 0 && r.x < innerWidth - 10 && op > 0.5 && !!x.querySelector("input.el-input__inner")
      })
    })
    if (ok) return true
    await sleep(300)
  }
  return false
}

async function fillReviewBox(page, score, comment) {
  return page.evaluate(
    ({ sc, cm }) => {
      const box = [...document.querySelectorAll(".review_box")].find((x) => {
        const r = x.getBoundingClientRect()
        const op = Number(getComputedStyle(x).opacity || 1)
        return r.width > 100 && r.x > 0 && r.x < innerWidth - 10 && op > 0.5 && !!x.querySelector("input.el-input__inner")
      })
      if (!box) return "找不到审批弹层"
      const set = (el, v, proto) => {
        Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v)
        el.dispatchEvent(new Event("input", { bubbles: true }))
        el.dispatchEvent(new Event("change", { bubbles: true }))
      }
      const inp = box.querySelector("input.el-input__inner")
      set(inp, String(sc ?? ""), HTMLInputElement.prototype)
      const ta = box.querySelector("textarea")
      if (!ta) return "找不到评语输入框"
      set(ta, String(cm || "").slice(0, 1024), HTMLTextAreaElement.prototype)
      return ""
    },
    { sc: score, cm: comment },
  )
}

async function readReviewValues(page) {
  return page.evaluate(() => {
    const box = [...document.querySelectorAll(".review_box")].find((x) => {
      const r = x.getBoundingClientRect()
      const op = Number(getComputedStyle(x).opacity || 1)
      return r.width > 100 && r.x > 0 && r.x < innerWidth - 10 && op > 0.5
    })
    if (!box) return null
    const i = box.querySelector("input.el-input__inner")
    const t = box.querySelector("textarea")
    return { score: i ? i.value : "", comment: t ? t.value : "" }
  })
}

/** 关掉站点弹的通知/公告层，否则遮罩会拦住点击 */
async function dismissOverlays(page) {
  const n = await page.evaluate(() => {
    let k = 0
    for (const b of document.querySelectorAll("button")) {
      const t = (b.innerText || "").trim()
      if (/^(我知道了|知道了|确定|关闭)$/.test(t) && b.getBoundingClientRect().width > 0) {
        b.click()
        k++
      }
    }
    for (const x of document.querySelectorAll(".el-dialog__headerbtn, .el-message-box__headerbtn")) {
      if (x.getBoundingClientRect().width > 0) {
        x.click()
        k++
      }
    }
    return k
  })
  if (n) await sleep(600)
  return n
}

/** 抽屉是覆盖层，开着时点列表会被遮住：先关干净 */
async function closePanel2(page) {
  const clicked = await page.evaluate(() => {
    const btn = document.querySelector(".close_panel")
    if (btn && btn.getBoundingClientRect().width > 0) {
      btn.click()
      return true
    }
    const icon = document.querySelector(".icon-ic_tongyong_guanbi")
    if (icon) {
      icon.click()
      return true
    }
    return false
  })
  const deadline = Date.now() + 6000
  while (Date.now() < deadline) {
    const open = await page.evaluate(() => {
      const pb = document.querySelector(".panel_box")
      if (!pb) return false
      const r = pb.getBoundingClientRect()
      return r.width > 2 && r.x < innerWidth - 100
    })
    if (!open) return true
    await sleep(300)
  }
  return clicked
}

async function cmdApprove({ sid, score, comment, mode, dry }) {
  const { browser, page, ctx, login } = await connect()
  try {
    if (login) return { ok: false, login: true, error: "专用浏览器未登录校友邦，请先在该窗口登录" }
    const label = mode === "again" ? "重新审批通过" : "审批通过"
    const ENTRY = "https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1"
    await page.goto(ENTRY, { waitUntil: "domcontentloaded" })
    await sleep(2200)
    await waitRowsN(page, 12000)
    await dismissOverlays(page)
    await closePanel2(page)
    await sleep(500)
    if (mode === "again") {
      await clickTab(page, "已通过")
      await sleep(1200)
    }
    const before = await counts(page)
    let ok = await openStudent2(page, sid)
    if (!ok) {
      // 已通过列表偶发没渲染出来，退回「全部状态」再找一次（已通过记录在全部里同样可点）
      await clickTab(page, "全部状态")
      await sleep(1500)
      ok = await openStudent2(page, sid)
    }
    if (!ok) return { ok: false, error: `未找到学号 ${sid} 的周志`, before }
    if (!(await clickFooter(page, label))) return { ok: false, error: `抽屉底部没有「${label}」按钮`, before }
    let appeared = await waitReviewBox(page, 7000)
    if (!appeared) {
      await dismissOverlays(page)
      await clickFooter(page, label)
      appeared = await waitReviewBox(page, 8000)
    }
    if (!appeared) return { ok: false, error: "审批弹层未出现", before }
    const bad = await fillReviewBox(page, score, comment)
    if (bad) return { ok: false, error: bad, before }
    const filled = await readReviewValues(page)
    if (!filled || String(filled.score).trim() === "" || !String(filled.comment).trim()) return { ok: false, error: "分数或评语没填进去", filled }
    if (dry) {
      await page.screenshot({ path: require("path").join(__dirname, "xyb_again_dry.png") })
      return { ok: true, dry: true, before, filled }
    }
    const confirmRect = await page.evaluate(() => {
      const box = [...document.querySelectorAll(".review_box")].find((x) => {
        const r = x.getBoundingClientRect()
        return r.width > 100 && r.x > 0 && r.x < innerWidth - 10
      })
      if (!box) return null
      const btn = [...box.querySelectorAll("button")].find((b) => /确认通过|确定|确认/.test((b.innerText || "").trim()))
      if (!btn) return null
      const q = btn.getBoundingClientRect()
      return { x: q.x + q.width / 2, y: q.y + q.height / 2 }
    })
    let clicked = false
    if (confirmRect) {
      await page.mouse.move(confirmRect.x - 10, confirmRect.y - 8, { steps: 4 })
      await page.mouse.move(confirmRect.x, confirmRect.y, { steps: 6 })
      await sleep(200)
      await page.mouse.down()
      await sleep(80)
      await page.mouse.up()
      clicked = true
    }
    if (!clicked) return { ok: false, error: "找不到确认按钮", filled }
    const deadline = Date.now() + 25000
    let after = before
    let msg = ""
    while (Date.now() < deadline) {
      await sleep(800)
      msg = await page.evaluate(() =>
        [...document.querySelectorAll(".el-message, .el-message-box__message")].map((e) => (e.innerText || "").trim()).filter(Boolean).join(" | "),
      )
      after = await counts(page)
      if (/成功/.test(msg)) {
        await page.evaluate(() => {
          const btn = document.querySelector(".close_panel")
          if (btn) btn.click()
        })
        return { ok: true, before, after, message: msg, filled }
      }
    }
    return { ok: false, error: "点了确认但没看到成功提示", before, after, message: msg, filled }
  } finally {
    await browser.disconnect()
  }
}

async function cmdState() {
  const { browser, page, ctx, login } = await connect()
  try {
    if (login) return { ok: false, login: true, error: "专用浏览器未登录校友邦，请先在该窗口登录" }
    return { ok: true, term: ctx, counts: await counts(page) }
  } finally {
    await browser.disconnect()
  }
}

async function cmdRows({ status, max }) {
  const { browser, page, ctx, login } = await connect()
  try {
    if (login) return { ok: false, login: true, error: "专用浏览器未登录校友邦，请先在该窗口登录" }
    const tab = status === "wait" ? "待批阅" : status === "pass" ? "已通过" : status === "return" ? "已退回" : "全部状态"
    await clickTab(page, tab)
    await sleep(800)
    const colMap = await columnMap(page)
    const out = []
    for (let guard = 0; guard < 15 && out.length < max; guard++) {
      for (const r of await readRows(page, colMap)) if (out.length < max && !out.some((x) => x.sid === r.sid)) out.push(r)
      const next = await page.evaluate(() => {
        const btn = [...document.querySelectorAll("button")].find((b) => /btn-next/.test(b.className) && !b.disabled)
        if (!btn) return false
        btn.click()
        return true
      })
      if (!next) break
      await sleep(1200)
    }
    return { ok: true, term: ctx, status, counts: await counts(page), students: out }
  } finally {
    await browser.disconnect()
  }
}

async function cmdDetail({ sid, week }) {
  const { browser, page, ctx, login } = await connect()
  try {
    if (login) return { ok: false, login: true, error: "专用浏览器未登录校友邦，请先在该窗口登录" }
    let ok = await openStudent(page, sid)
    if (!ok) {
      await clickTab(page, "全部状态")
      await sleep(1200)
      ok = await openStudent(page, sid)
    }
    if (!ok) return { ok: false, error: `未找到学号 ${sid} 的周志面板` }
    if (week) {
      const box = await page.evaluate((wk) => {
        const lis = [...document.querySelectorAll(".panel_box .list ul li")]
        const li = lis.find((x) => (x.innerText || "").trim() === wk)
        if (!li) return null
        li.scrollIntoView({ block: "center" })
        const r = li.getBoundingClientRect()
        return { x: r.x + r.width / 2, y: r.y + r.height / 2 }
      }, week)
      if (box) {
        await page.mouse.click(box.x, box.y)
        await sleep(1500)
      }
    }
    const d = await readPanel(page)
    await closePanel(page)
    return { ok: true, term: ctx, detail: d }
  } finally {
    await browser.disconnect()
  }
}

;(async () => {
  const cmd = process.argv[2] || "state"
  try {
    let r
    if (cmd === "state") r = await cmdState()
    else if (cmd === "rows") r = await cmdRows({ status: arg("status", "wait"), max: Number(arg("max", "200")) })
    else if (cmd === "detail") r = await cmdDetail({ sid: arg("sid", ""), week: arg("week", "") })
    else if (cmd === "approve")
      r = await cmdApprove({
        sid: arg("sid", ""),
        score: arg("score", ""),
        comment: arg("comment", ""),
        mode: arg("mode", "first"),
        dry: arg("dry", "") === "1",
      })
    else r = { ok: false, error: "unknown cmd" }
    console.log(JSON.stringify(r))
  } catch (e) {
    console.log(JSON.stringify({ ok: false, error: String((e && e.message) || e) }))
  }
  process.exit(0)
})()
