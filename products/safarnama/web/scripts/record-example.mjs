// Records an example trip (see src/examples.js): the real planner plans it on a LOCAL server, the trip page is opened
// with the dev-only recorder on, every part a visitor can open is opened, and what the page read is saved to
// src/examples/<slug>.json. Nothing in a snapshot is written by hand.
//
// Needs: the backend on http://localhost:8000 (no DATABASE_URL, so it writes to local SQLite, never production), the
// portfolio frontend in dev mode against it (`npx vite --mode localapi --port 5184` in frontend/), Google Chrome, and
// puppeteer-core (`npm i --no-save puppeteer-core`). Each example uses about 7k tokens of the free Groq tier.
//
//   node scripts/record-example.mjs rishikesh            (one example; slugs and prompts below)
//   node scripts/record-example.mjs all
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import puppeteer from 'puppeteer-core'

const EXAMPLES = {
  rishikesh: { origin: 'New Delhi', prompt: '3 days in Rishikesh from 15 January 2027 for 4 friends, total budget ₹40,000: river rafting, cafés and the Ganga aarti' },
  jaipur: { origin: 'Mumbai', prompt: '2 days in Jaipur from 22 January 2027, family of 4 with two kids aged 7 and 10, total budget ₹30,000: forts, a puppet show and street food' },
  kerala: { origin: 'Bengaluru', prompt: '5 days for a couple from 5 February 2027: 3 days in Munnar for the tea hills, then 2 days in Alleppey with a houseboat night, total budget ₹60,000' },
  tokyo: { origin: 'Kolkata', prompt: '5 days in Tokyo for a couple from 10 March 2027, total budget ₹2,50,000: temples, food halls, a day trip out of the city' },
}
const SITE = process.env.SITE || 'http://localhost:5184'
const OUT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'src', 'examples')
const CHROME = process.env.CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe'
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const waitFor = async (p, fn, s, arg) => {
  for (let i = 0; i < s; i++) {
    if (await p.evaluate(fn, arg).catch(() => false)) return true
    await sleep(1000)
  }
  return false
}
const clickText = (p, sel, re, within = 'body') =>
  p.evaluate((s, src, w) => {
    const el = [...(document.querySelector(w)?.querySelectorAll(s) ?? [])].find((b) => new RegExp(src, 'i').test((b.textContent || '').trim()) && !b.disabled)
    el?.scrollIntoView({ block: 'center' })
    el?.click()
    return !!el
  }, sel, re.source, within)

async function record(browser, slug) {
  const ex = EXAMPLES[slug]
  if (!ex) throw new Error(`Unknown example "${slug}"`)
  const p = await browser.newPage()
  await p.setViewport({ width: 1366, height: 900 })
  await p.evaluateOnNewDocument((origin) => {
    window.__snRecord = {}
    localStorage.setItem('safarnaama-origin', origin)
  }, ex.origin)

  console.log(`[${slug}] planning…`)
  await p.goto(`${SITE}/safarnaama`, { waitUntil: 'networkidle2', timeout: 90_000 })
  if (!(await clickText(p, 'button', /Describe it in your words/))) throw new Error('No free-text planner')
  await p.type('#trip-prompt', ex.prompt)
  await clickText(p, 'button', /Plan my trip/)
  if (!(await waitFor(p, () => /\/safarnaama\/[0-9a-f]{12}$/.test(location.pathname), 300))) throw new Error(`[${slug}] the plan didn't finish: ${await p.evaluate(() => document.body.innerText.slice(0, 400))}`)
  console.log(`[${slug}] planned ${p.url()}; writing the guide…`)
  if (!(await waitFor(p, () => /≈/.test(document.querySelector('#g-eat')?.innerText ?? ''), 240))) throw new Error(`[${slug}] no guide`)
  await sleep(20_000) // the server re-checks missing pins on the next read

  // A fresh load records exactly what a visitor's page reads (the guide now exists, so it's read, not made).
  await p.reload({ waitUntil: 'networkidle2', timeout: 120_000 })
  await waitFor(p, () => /≈/.test(document.querySelector('#g-eat')?.innerText ?? ''), 60)
  await sleep(6000)
  await p.evaluate(() => document.querySelector('#g-stay')?.scrollIntoView())
  await sleep(6000)
  // Everything nearby: open the fold, then each kind of place.
  await p.evaluate(() => document.querySelector('#g-nearby summary')?.click())
  await sleep(8000)
  const groups = await p.evaluate(() => [...document.querySelectorAll('#g-nearby button.chip')].map((b) => b.textContent.trim()).filter(Boolean).slice(0, 10))
  for (const g of groups) {
    await clickText(p, 'button.chip', new RegExp(`^${g.replace(/[.*+?^${}()|[\]\\&]/g, '\\$&')}$`), '#g-nearby')
    await sleep(7000)
  }
  // The trip pack reads the guide, saved places and nearby places for each destination.
  const cdp = await p.createCDPSession()
  const dl = fs.mkdtempSync(path.join(os.tmpdir(), 'sn-pack-'))
  await cdp.send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: dl })
  await clickText(p, 'button', /^Download/, '#g-pack')
  await sleep(25_000)

  const calls = await p.evaluate(() => window.__snRecord)
  const trip = calls['get:[]']
  if (!trip) throw new Error(`[${slug}] the trip wasn't recorded`)
  for (const k of Object.keys(calls)) if (/^(get|makeGuide|liveStays|update|addFromGuide):/.test(k)) delete calls[k]
  for (const [k, v] of Object.entries(calls)) if (k.startsWith('guide:') && v && typeof v === 'object') v.live = { enabled: false, sandbox: false, booking_site: false } // live prices would be stale
  const clean = { ...trip, id: `example-${slug}` }
  delete clean.share_key
  delete clean.role
  const snap = {
    meta: { slug, prompt: ex.prompt, origin: ex.origin, planned_on: new Date().toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) },
    trip: clean,
    calls,
  }
  fs.mkdirSync(OUT, { recursive: true })
  const file = path.join(OUT, `${slug}.json`)
  fs.writeFileSync(file, JSON.stringify(snap))
  console.log(`[${slug}] saved ${file} (${Math.round(fs.statSync(file).size / 1024)} KB; ${Object.keys(calls).length} answers: ${Object.keys(calls).map((k) => k.split(':')[0]).join(', ')})`)
  await p.close()
}

const which = process.argv[2] || 'all'
const browser = await puppeteer.launch({ executablePath: CHROME, headless: true, protocolTimeout: 900_000, userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'sn-rec-')) })
try {
  for (const slug of which === 'all' ? Object.keys(EXAMPLES) : [which]) await record(browser, slug)
} finally {
  await browser.close()
}
