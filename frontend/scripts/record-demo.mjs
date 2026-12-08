import { execFileSync } from 'node:child_process'
import { copyFile, mkdir, mkdtemp } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium, expect } from '@playwright/test'

const root = fileURLToPath(new URL('../..', import.meta.url))
const docs = path.join(root, 'docs')
const recordings = path.join(root, 'frontend', 'test-results', 'demo')
const baseURL = process.env.OPSPILOT_BASE_URL ?? 'http://127.0.0.1:5177'
const composeProject = process.env.OPSPILOT_DEMO_COMPOSE_PROJECT
const compose = composeProject ? ['compose', '-p', composeProject] : ['compose']
const viewport = { width: 1440, height: 1000 }

await mkdir(recordings, { recursive: true })
const output = await mkdtemp(path.join(recordings, 'capture-'))
const preview = path.join(output, 'workspace.png')

const browser = await chromium.launch({ slowMo: 110 })
const context = await browser.newContext({
  baseURL,
  bypassCSP: true,
  viewport,
  locale: 'en-GB',
  timezoneId: 'Europe/London',
  recordVideo: { dir: output, size: viewport },
})
const page = await context.newPage()
page.setDefaultTimeout(15_000)

const heading = name => page.getByRole('heading', { name, exact: true })
const button = name => page.getByRole('button', { name, exact: true })
const card = name => page.locator('section.card').filter({ has: heading(name) })
const hold = milliseconds => page.waitForTimeout(milliseconds)

async function caption(title, description) {
  await page.evaluate(({ title, description }) => {
    let panel = document.querySelector('#demo-caption')
    if (!panel) {
      panel = document.createElement('aside')
      panel.id = 'demo-caption'
      panel.setAttribute('aria-hidden', 'true')
      document.body.append(panel)
    }
    const label = document.createElement('strong')
    label.textContent = title
    const summary = document.createElement('span')
    summary.textContent = description
    panel.replaceChildren(label, summary)
  }, { title, description })
}

async function show(locator, milliseconds = 3200) {
  await expect(locator).toBeVisible()
  await locator.evaluate(element => element.scrollIntoView({ block: 'center' }))
  await hold(milliseconds)
}

async function signIn(username) {
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill('opspilot-demo')
  await button('Sign in').click()
  await expect(button('Sign out')).toBeVisible()
}

async function changeUser(username) {
  await button('Sign out').click()
  await expect(heading('Sign in')).toBeVisible()
  await signIn(username)
}

async function enquire(reference, outcome) {
  await page.getByLabel('Reservation reference').fill(reference)
  await button('Check eligibility').click()
  await expect(heading(outcome)).toBeVisible()
}

try {
  await page.goto('/')
  await page.addStyleTag({ content: `
    body { padding-bottom: 90px; }
    #demo-caption {
      position: fixed;
      inset: auto 0 0;
      z-index: 20;
      display: grid;
      justify-content: center;
      gap: 5px;
      padding: 14px 30px 16px;
      border-top: 1px solid #633a6e;
      background: #26142f;
      color: #fff8f2;
      text-align: center;
      pointer-events: none;
    }
    #demo-caption strong { color: #ffc187; font-size: 19px; line-height: 1.25; }
    #demo-caption span { font-size: 15px; line-height: 1.4; }
  ` })
  await caption('OpsPilot AI', 'Refund enquiries and supervisor workflows for a fictional UK hotel group')
  await hold(2800)

  await signIn('staff.york')
  await caption('Decision details', 'See the reservation facts and the policy in force at booking.')
  await enquire('DEMO-FLEX', 'Eligible for a standard refund')
  const details = page.getByRole('region', { name: 'Decision details' })
  await expect(details.getByText('48 hours', { exact: true })).toBeVisible()
  await show(card('Eligible for a standard refund'))
  await page.getByRole('link', { name: /Standard refunds.*2026-v1/ }).click()
  const citation = page.getByRole('dialog')
  await expect(citation).toContainText('at least 48 hours before check-in')
  await hold(3200)
  await page.keyboard.press('Escape')

  await caption('Case centre', 'Refer an enquiry for manual review when its booked policy cannot be verified.')
  await enquire('DEMO-LEGACY', 'Manual review required')
  await show(details, 2000)
  await button('Send to manual review').click()
  await show(card('Manual case for DEMO-LEGACY'))

  await button('Reservation enquiries').click()
  await caption('Simulated resolutions', 'Propose a partial refund and submit it for an independent decision.')
  await enquire('DEMO-EXCEPTION', 'Supervisor review available')
  await page.getByLabel('Reason for the exception').fill('The guest requested a partial refund after changing their travel plans.')
  await page.getByLabel('Simulated resolution').selectOption('partial_refund')
  await page.getByLabel('Amount (GBP)').fill('75.25')
  await show(card('Request a supervisor review'), 2400)
  await button('Create exception draft').click()
  const request = card('Exception request for DEMO-EXCEPTION')
  await expect(request.getByText('Partial refund · £75.25', { exact: true })).toBeVisible()
  await button('Submit for approval').click()
  await expect(request.getByRole('status')).toContainText('Awaiting approval')

  await changeUser('supervisor.york')
  await caption('Supervisor approval', 'The submitted amount is frozen. Approval creates one synthetic ticket.')
  await button('Open DEMO-EXCEPTION').click()
  await expect(request.getByText('Partial refund · £75.25', { exact: true })).toBeVisible()
  await show(request, 2300)
  await request.getByRole('combobox', { name: 'Decision', exact: true }).selectOption('approve')
  await request.getByLabel('Reason for the decision').fill('Verified the booked policy and the submitted amount.')
  await button('Record decision').click()
  const status = request.getByRole('status')
  await expect(status).toContainText(/Ticket created.*TKT-[A-F0-9]{24}/, { timeout: 20_000 })
  const ticket = await status.locator('code').innerText()
  const requestId = await request.locator('.request-id code').innerText()
  await show(request)
  const replay = execFileSync('docker', [...compose, 'exec', '-T', 'api', 'python', '-m',
    'opspilot.demo', 'replay', '--request-id', requestId], { cwd: root, encoding: 'utf8' })
  if (!replay.includes(ticket)) throw new Error('Replay returned a different ticket reference.')
  await caption('Ticket replay', 'Repeating execution returns the existing ticket reference.')
  await button('Refresh status').click()
  await request.getByText('Request history', { exact: true }).click()
  await show(request.getByText(/execution replay/i), 2600)

  await caption('Operations dashboard', 'See open cases, overdue cases and decision times for the assigned property.')
  await button('Operations dashboard').click()
  const metrics = page.getByRole('table', { name: 'Property metrics for the last 7 days' })
  const york = metrics.getByRole('row').filter({ has: page.getByRole('rowheader', { name: 'YORK' }) })
  await expect(york.getByRole('cell')).toHaveText(['1', '0', '1', /.+/])
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: preview, animations: 'disabled', style: '#demo-caption { visibility: hidden; }' })
  await hold(3900)
  await page.getByRole('combobox', { name: 'Decision period', exact: true }).selectOption('30')
  await show(page.getByRole('table', { name: 'Property metrics for the last 30 days' }), 2400)

  await button('Open case centre').click()
  await caption('Case resolution', 'A supervisor takes ownership and records the outcome in the case history.')
  await button('Open case for DEMO-LEGACY').click()
  await button('Take case').click()
  await page.getByRole('combobox', { name: 'Case action' }).selectOption('resolve')
  await page.getByLabel('Case note').fill('Reviewed the reservation and recorded the outcome for the front desk.')
  await button('Record case update').click()
  const manualCase = card('Manual case for DEMO-LEGACY')
  await expect(manualCase.getByRole('status')).toContainText('Resolved')
  await show(manualCase)

  await button('Reservation enquiries').click()
  await caption('Reservation synchronisation', 'The simulated PMS returns an earlier arrival date.')
  await enquire('DEMO-PMS', 'Eligible for a standard refund')
  await expect(details.getByText('Never synchronised')).toBeVisible()
  await show(card('Eligible for a standard refund'))
  await button('Refresh from PMS').click()
  await expect(heading('Supervisor review available')).toBeVisible()
  await expect(details.getByLabel('Last synchronised')).toHaveAttribute('datetime', /^20/)
  await caption('Reservation synchronisation', 'The earlier arrival changes eligibility. The workspace shows the last successful refresh.')
  await show(card('Supervisor review available'), 4400)

  await changeUser('policy.admin')
  await caption('Policy simulator', 'Preview a 24-hour notice period against the current 48-hour policy.')
  const policyTitle = 'Flexible refunds with 24 hours’ notice'
  const future = new Date(Date.now() + 2 * 24 * 60 * 60 * 1000).toISOString().slice(0, 16)
  await page.getByLabel('Policy title').fill(policyTitle)
  await page.getByLabel('Version label').fill('demo-24-hour-draft')
  await page.getByLabel('Refund notice (hours)').fill('24')
  await page.getByLabel('Effective from (UTC)', { exact: true }).fill(future)
  await page.getByLabel('Policy Markdown').fill([
    '## Standard refund [standard-refund]',
    'A confirmed flexible reservation qualifies for a standard refund at least 24 hours before check-in.',
    '## Supervisor review [exception-review]',
    'A supervisor may review a confirmed flexible reservation less than 24 hours before check-in.',
  ].join('\n\n'))
  await button('Create policy draft').click()
  await button('Simulate ' + policyTitle + ' demo-24-hour-draft').click()
  await page.getByLabel('Minutes before check-in').fill('2160')
  await button('Run simulation').click()
  await expect(page.getByText(/demo-24-hour-draft · Standard refund eligible/)).toBeVisible()
  await expect(page.getByText(/2026-v2 · Supervisor review required/)).toBeVisible()
  await caption('Policy simulator', 'With 36 hours until check-in, the draft qualifies for a standard refund. The current policy requires review.')
  await show(card('Simulate ' + policyTitle), 5500)
} finally {
  try {
    await context.close()
  } finally {
    await browser.close()
  }
}

const recording = await page.video().path()
await copyFile(recording, path.join(docs, 'opspilot-demo.webm'))
await copyFile(preview, path.join(docs, 'workspace.png'))
console.log(`Recorded the demo and updated the README preview from ${output}`)
