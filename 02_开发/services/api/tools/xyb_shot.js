const puppeteer = require("puppeteer-core")
const path = require("path")
;(async () => {
  const b = await puppeteer.connect({ browserURL: "http://127.0.0.1:9222", defaultViewport: null, protocolTimeout: 60000 })
  const pages = await b.pages()
  console.log(JSON.stringify(pages.map((p) => p.url()), null, 1))
  const p = pages.find((x) => x.url().includes("xybsyw.com")) || pages[0]
  await p.bringToFront()
  await p.screenshot({ path: path.join(__dirname, "xyb_state.png") })
  await b.disconnect()
})().catch((e) => console.log("ERR", e.message))