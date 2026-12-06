import { expect, test, type Page } from '@playwright/test'

async function signIn(page: Page, username: string) {
  await page.goto('/')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('front desk sees the decision and opens the booked policy version', async ({ page }) => {
  await signIn(page, 'staff.york')
  await expect(page.locator('html')).toHaveAttribute('lang', 'en-GB')
  await page.getByLabel('Reservation reference').fill('DEMO-FLEX')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
  await expect(page.getByRole('heading', { name: 'Eligible for a standard refund' })).toBeVisible()
  await page.getByRole('link', { name: /Standard refunds.*2026-v1/ }).click()
  await expect(page.getByText(/qualifies for a standard refund at least 48 hours/)).toBeVisible()
})

test('staff from another property cannot see the reservation', async ({ page }) => {
  await signIn(page, 'staff.bath')
  await page.getByLabel('Reservation reference').fill('DEMO-FLEX')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
  await expect(page.getByRole('alert')).toHaveText('This record is unavailable to you.')
})

test('a different supervisor approves the frozen draft and the worker creates a ticket', async ({ browser }) => {
  test.setTimeout(60_000)
  const staffSession = await browser.newContext()
  const supervisorSession = await browser.newContext()
  try {
    const staff = await staffSession.newPage()
    const supervisor = await supervisorSession.newPage()
    await signIn(staff, 'staff.york')
    await staff.getByLabel('Reservation reference').fill('DEMO-EXCEPTION')
    await staff.getByRole('button', { name: 'Check eligibility' }).click()
    await staff.getByLabel('Reason for the exception').fill('The colleague requested an exception review.')
    await staff.getByRole('button', { name: 'Create exception draft' }).click()
    await staff.getByRole('button', { name: 'Submit for approval' }).click()
    await expect(staff.getByRole('status')).toContainText('Awaiting approval')

    await signIn(supervisor, 'supervisor.york')
    await supervisor.getByRole('button', { name: 'Open DEMO-EXCEPTION' }).click()
    await expect(supervisor.getByText('The colleague requested an exception review.')).toBeVisible()
    await supervisor.getByRole('combobox', { name: 'Decision', exact: true }).selectOption('approve')
    await supervisor.getByLabel('Reason for the decision').fill('I reviewed the exact request and booked policy.')
    await supervisor.getByRole('button', { name: 'Record decision' }).click()
    await expect(staff.getByRole('status')).toContainText(/Ticket created.*TKT-[A-F0-9]{24}/, { timeout: 15_000 })
    await expect(supervisor.getByRole('status')).toContainText('Ticket created', { timeout: 15_000 })
  } finally {
    await staffSession.close()
    await supervisorSession.close()
  }
})
