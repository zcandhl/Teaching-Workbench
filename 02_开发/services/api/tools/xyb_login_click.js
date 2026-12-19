const puppeteer = require("puppeteer-core")
const path = require("path")
;(async () => {
  const b = await puppeteer.connect({ browserURL: "http://127.0.0.1:9222", defaultViewport: null, protocolTimeout: 60000 })
  const pages = await b.pages()
  const p = pages.find((x) => x.url().includes("xybsyw.com") && x.type !== "iframe") || pages[0]
  console.log("before:", p.url())
  await p.goto("https://www.xybsyw.com/index.html#/dailyBlogsReview?blogType=1", { waitUntil: "domcontentloaded", timeout: 45000 })
  await new Promise((r) => setTimeout(r, 6000))
  const info = await p.evaluate(() => {
    const rows = document.querySelectorAll(".el-table__row").length
    return { rows, text: document.body.innerText.slice(0, 250) }
  })
  console.log("url:", p.url())
  console.log(JSON.stringify(info, null, 1))
  await p.screenshot({ path: path.join(__dirname, "xyb_state.png") })
  await b.disconnect()
})

().catch((e) => console.log("ERR", e.message))