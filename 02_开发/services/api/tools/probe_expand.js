const puppeteer = require("puppeteer-core")
;(async () => {
  const b = await puppeteer.connect({ browserURL: "http://127.0.0.1:9222", defaultViewport: null })
  const p = (await b.pages()).find(x => x.url().includes("xybsyw"))
  const before = await p.evaluate(() => /学年/.test(document.body.innerText))
  const clicked = await p.evaluate(() => {
    const t = [...document.querySelectorAll("span,div,button")].find(e => /展开筛选|收起筛选/.test((e.innerText||"").trim()) && e.getBoundingClientRect().width>0)
    if (!t) return "none"
    t.click(); return t.innerText.trim()
  })
  await new Promise(r => setTimeout(r, 1500))
  const m = await p.evaluate(() => (document.body.innerText.match(/20\d\d-20\d\d学年\s*[·•]?\s*第[一二三四]学期/g) || []).slice(0,3))
  console.log("beforeHasTerm:", before, "clicked:", clicked, "matches:", JSON.stringify(m))
  await b.disconnect()
})().catch(e => { console.error("ERR", e.message); process.exit(1) })
