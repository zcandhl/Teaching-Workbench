const puppeteer = require("puppeteer-core")
;(async () => {
  const b = await puppeteer.connect({ browserURL: "http://127.0.0.1:9222", defaultViewport: null })
  const p = (await b.pages()).find(x => x.url().includes("xybsyw"))
  const t = await p.evaluate(() => document.body.innerText.replace(/\s+/g, " "))
  console.log(t.slice(0, 700))
  await b.disconnect()
})().catch(e => { console.error("ERR", e.message); process.exit(1) })
