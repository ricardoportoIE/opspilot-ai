import { execFileSync } from 'node:child_process'
import { copyFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium, expect } from '@playwright/test'

const root = fileURLToPath(new URL('../..', import.meta.url))
const docs = path.join(root, 'docs')
const baseURL = process.env.OPSPILOT_BASE_URL ?? 'http://127.0.0.1:5177'
const composeProject = process.env.OPSPILOT_DEMO_COMPOSE_PROJECT
const compose = composeProject ? ['compose', '-p', composeProject] : ['compose']
await mkdir(docs, { recursive: true })

const browser = await chromium.launch()
const context = await browser.newContext({
  baseURL,
  viewport: { width: 1280, height: 900 },
  recordVideo: { dir: path.join(root, 'frontend', 'test-results', 'demo'), size: { width: 1280, height: 900 } },
})
const page = await context.newPage()
page.setDefaultTimeout(15_000)

async function signIn(username) {
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible()
}

async function signOut() {
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
}

async function enquire() {
  await page.getByLabel('Reservation reference').fill('DEMO-EXCEPTION')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
}

try {
  await page.goto('/')
  await signIn('staff.bath')
  await enquire()
  await expect(page.getByRole('alert')).toHaveText('This record is unavailable to you.', { timeout: 15_000 })
  await page.waitForTimeout(1400)
  await signOut()

  await signIn('staff.york')
  await enquire()
  await page.getByRole('link', { name: /Supervisor review.*2026-v1/ }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.waitForTimeout(2000)
  await page.keyboard.press('Escape')
  await page.getByLabel('Reason for the exception').fill('Please review an exception following a change to the guest’s travel plans.')
  const created = page.waitForResponse(response => response.url().endsWith('/api/v1/exception-requests')
    && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Create exception draft' }).click()
  const { id } = await (await created).json()
  await page.getByRole('button', { name: 'Submit for approval' }).click()
  await expect(page.getByRole('status')).toContainText('Awaiting approval')
  await page.waitForTimeout(1200)
  await signOut()

  await signIn('supervisor.york')
  await page.getByRole('button', { name: 'Open DEMO-EXCEPTION' }).click()
  await page.getByRole('combobox', { name: 'Decision', exact: true }).selectOption('approve')
  await page.getByLabel('Reason for the decision').fill('Approved after checking the frozen revision and booked policy.')
  await page.getByRole('button', { name: 'Record decision' }).click()
  const status = page.getByRole('status')
  await expect(status).toContainText('Ticket created', { timeout: 20_000 })
  const ticket = (await status.innerText()).match(/TKT-[A-F0-9]{24}/)?.[0]
  if (!ticket) throw new Error('The ticket reference was not displayed.')
  await page.waitForTimeout(1500)

  const replay = execFileSync('docker', [...compose, 'exec', '-T', 'api', 'python', '-m',
    'opspilot.demo', 'replay', '--request-id', id], { cwd: root, encoding: 'utf8' })
  if (!replay.includes(ticket)) throw new Error('The replay did not return the existing ticket.')
  await page.getByRole('button', { name: 'Refresh status' }).click()
  await page.getByText('Request history', { exact: true }).click()
  await expect(page.getByText(/execution replay/i)).toBeVisible()
  await expect(status).toContainText(ticket)
  await page.getByRole('heading', { name: /Exception request for DEMO-EXCEPTION/ }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: path.join(docs, 'workspace.png'), fullPage: true })
  await page.waitForTimeout(2300)
} finally {
  const videoPath = await page.video()?.path()
  try {
    await context.close()
    if (videoPath) await copyFile(videoPath, path.join(docs, 'opspilot-demo.webm'))
  } finally {
    await browser.close()
  }
}
