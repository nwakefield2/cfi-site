// Builds a "notes handout" PDF for every lesson, like PowerPoint's notes pages:
// a small picture of each slide with its speaker notes beside it.
//
//   node tools/handouts.js <site-dir>
//
// Reads <site-dir>/lessons/**/*.html, writes <site-dir>/handouts/**/*.pdf, and adds a
// "handout" link to <site-dir>/data/lessons.json for each PDF that was made.
// GitHub runs this when publishing; a lesson whose PDF fails simply gets no button.

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const site = path.resolve(process.argv[2] || "_site");
const SITE_NAME = "cfi.2timothy2.org";
const AUTHOR = "Nathan Wakefield, CFI";

const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function findLessons(dir) {
  const out = [];
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...findLessons(p));
    else if (e.name.endsWith(".html")) out.push(p);
  }
  return out.sort();
}

async function captureSlides(browser, file) {
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 0.6 });
  try {
    await page.goto("file://" + file, { waitUntil: "load", timeout: 60000 });
    await page.evaluate(() => document.fonts && document.fonts.ready);
    // Print layout: every slide stacked, fully built, animations shown as their still image.
    await page.emulateMedia({ media: "print", reducedMotion: "reduce" });
    await page.evaluate(() => window.dispatchEvent(new Event("beforeprint")));
    await page.waitForTimeout(800);
    const title = await page.title();
    const slides = await page.$$(".deck-slide");
    const result = [];
    for (const s of slides) {
      const notes = (await s.getAttribute("data-speaker-notes")) || "";
      const label = (await s.getAttribute("data-label")) || "";
      const img = await s.screenshot({ type: "jpeg", quality: 82 });
      result.push({ img: img.toString("base64"), notes: notes.trim(), label });
    }
    return { title, slides: result };
  } finally {
    await page.close();
  }
}

function handoutHtml(title, slides) {
  const rows = slides.map((s, i) => `
    <section class="row">
      <div class="thumb"><img src="data:image/jpeg;base64,${s.img}" alt="Slide ${i + 1}"><div class="num">Slide ${i + 1}</div></div>
      <div class="notes">${s.notes ? esc(s.notes) : '<span class="none">No speaker notes for this slide.</span>'}</div>
    </section>`).join("");
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    @page { size: Letter; margin: 0.6in 0.55in 0.7in; }
    * { box-sizing: border-box; }
    body { margin: 0; font: 9.5pt/1.45 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; color: #1d2733; }
    header { border-bottom: 2px solid #0f2340; padding-bottom: 8px; margin-bottom: 14px; }
    header .eyebrow { font-size: 7.5pt; letter-spacing: .14em; text-transform: uppercase; color: #c97d14; font-weight: 700; }
    header h1 { margin: 2px 0 0; font-size: 17pt; color: #0f2340; }
    header .by { color: #5b6b7d; font-size: 8.5pt; }
    .row { display: grid; grid-template-columns: 3.25in 1fr; gap: 0.22in; padding: 10px 0; border-bottom: 1px solid #d9e2ec; break-inside: avoid; }
    .thumb img { width: 100%; display: block; border: 1px solid #c9d3df; border-radius: 3px; }
    .num { font-size: 7.5pt; color: #5b6b7d; margin-top: 3px; font-weight: 600; }
    .notes { white-space: pre-line; }
    .none { color: #8a97a6; font-style: italic; }
  </style></head><body>
    <header><div class="eyebrow">Lesson notes handout</div><h1>${esc(title)}</h1><div class="by">${esc(AUTHOR)} · ${SITE_NAME}</div></header>
    ${rows}
  </body></html>`;
}

(async () => {
  const lessonsDir = path.join(site, "lessons");
  const files = findLessons(lessonsDir).filter((f) => fs.readFileSync(f, "utf8").includes("deck-slide")); // not the syllabi
  const browser = await chromium.launch();
  const made = {};
  const one = async (file) => {
    const rel = path.relative(site, file).split(path.sep).join("/"); // lessons/…/x.html
    const out = path.join(site, "handouts", path.relative(lessonsDir, file)).replace(/\.html$/, ".pdf");
    try {
      const { title, slides } = await captureSlides(browser, file);
      if (!slides.length) throw new Error("no slides found");
      const page = await browser.newPage();
      await page.setContent(handoutHtml(title, slides), { waitUntil: "load" });
      fs.mkdirSync(path.dirname(out), { recursive: true });
      await page.pdf({
        path: out, format: "Letter", printBackground: true, preferCSSPageSize: true,
        displayHeaderFooter: true, headerTemplate: "<span></span>",
        footerTemplate: `<div style="width:100%;font-size:7pt;color:#8a97a6;padding:0 0.55in;display:flex;justify-content:space-between;font-family:Helvetica,Arial,sans-serif"><span>${esc(title)}</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>`,
      });
      await page.close();
      made[rel] = path.relative(site, out).split(path.sep).join("/");
      console.log(`handout: ${made[rel]} (${slides.length} slides, ${Math.round(fs.statSync(out).size / 1024)} KB)`);
    } catch (e) {
      console.log(`handout FAILED for ${rel}: ${e.message}`);
    }
  };
  // Four at a time: with 100+ lessons, one by one takes too long.
  const queue = [...files];
  await Promise.all([1, 2, 3, 4].map(async () => { while (queue.length) await one(queue.shift()); }));
  await browser.close();

  const dataFile = path.join(site, "data", "lessons.json");
  const data = JSON.parse(fs.readFileSync(dataFile, "utf8"));
  for (const c of data.categories) for (const l of c.lessons) if (made[l.href]) l.handout = made[l.href];
  fs.writeFileSync(dataFile, JSON.stringify(data, null, 2) + "\n");
  console.log(`${Object.keys(made).length} of ${files.length} handouts made`);
})();
