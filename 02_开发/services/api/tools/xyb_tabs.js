const puppeteer = require("puppeteer-core")
;(async () => {
  const b = await puppeteer.connect({ browserURL: "http://127.0.0.1:9222", defaultViewport: null, protocolTimeout: 30000 })
  const pages = await b.pages()
  const p = pages.find((x) => x.url().includes("xybsyw.com") && x.type !== "iframe") || pages[0]
  const tabs = await p.evaluate(() => {
    const out = []
    document.querySelectorAll("div,span,li,a").forEach((e) => {
      const t = (e.textContent || "").replace(/\s+/g, "")
      if (/^待批阅\(\d+篇\)$/.test(t) || /^已通过\(\d+篇\)$/.test(t) || /^已退回\(\d+篇\)$/.test(t) || /^全部状态\(\d+篇\)$/.test(t)) {
        if (e.children.length === 0) out.push(t)
      }
    })
    return [...new Set(out)]
  })
  console.log(JSON.stringify({ url: p.url(), tabs }))
  await b.disconnect()
})().catch((e) => console.log("ERR", e.message))