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
  const details = page.getByRole('region', { name: 'Decision details' })
  await expect(details.getByText('Minimum notice for standard refund')).toBeVisible()
  await expect(details.getByText('48 hours', { exact: true })).toBeVisible()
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
    await staff.getByLabel('Simulated resolution').selectOption('partial_refund')
    await staff.getByLabel('Amount (GBP)').fill('250.00')
    await staff.getByRole('button', { name: 'Create exception draft' }).click()
    await expect(staff.getByRole('alert')).toHaveText('Enter an amount within the verified booking total.')
    await staff.getByLabel('Amount (GBP)').fill('75.25')
    await staff.getByRole('button', { name: 'Create exception draft' }).click()
    await staff.getByRole('button', { name: 'Submit for approval' }).click()
    await expect(staff.getByRole('status')).toContainText('Awaiting approval')

    await signIn(supervisor, 'supervisor.york')
    await supervisor.getByRole('button', { name: 'Open DEMO-EXCEPTION' }).click()
    await expect(supervisor.getByText('The colleague requested an exception review.')).toBeVisible()
    await expect(supervisor.getByText('Partial refund · £75.25', { exact: true })).toBeVisible()
    await expect(supervisor.getByRole('combobox', { name: 'Simulated resolution' })).toHaveCount(0)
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

test('a legacy enquiry becomes one auditable manual case for the assigned property', async ({ browser }) => {
  test.setTimeout(60_000)
  const staffSession = await browser.newContext()
  const supervisorSession = await browser.newContext()
  const outsideSession = await browser.newContext()
  try {
    const staff = await staffSession.newPage()
    await signIn(staff, 'staff.york')
    await staff.getByLabel('Reservation reference').fill('DEMO-LEGACY')
    await staff.getByRole('button', { name: 'Check eligibility' }).click()
    const details = staff.getByRole('region', { name: 'Decision details' })
    await expect(details.getByText('The booked policy could not be verified for this enquiry.')).toBeVisible()
    await staff.getByRole('button', { name: 'Send to manual review' }).click()
    await expect(staff.getByRole('heading', { name: 'Manual case for DEMO-LEGACY' })).toBeVisible()
    await staff.getByRole('button', { name: 'Reservation enquiries' }).click()
    await staff.getByRole('button', { name: 'Send to manual review' }).click()
    await expect(staff.getByRole('button', { name: 'Open case for DEMO-LEGACY' })).toHaveCount(1)

    const outside = await outsideSession.newPage()
    await signIn(outside, 'staff.bath')
    await outside.getByRole('button', { name: 'Case centre' }).click()
    await expect(outside.getByText('No manual review cases.')).toBeVisible()
    await expect(outside.getByRole('button', { name: 'Open case for DEMO-LEGACY' })).toHaveCount(0)

    const supervisor = await supervisorSession.newPage()
    await signIn(supervisor, 'supervisor.york')
    await supervisor.getByRole('button', { name: 'Case centre' }).click()
    await supervisor.getByRole('button', { name: 'Open case for DEMO-LEGACY' }).click()
    await supervisor.getByRole('button', { name: 'Take case' }).click()
    await supervisor.getByRole('combobox', { name: 'Case action' }).selectOption('resolve')
    await supervisor.getByLabel('Case note').fill('The booked policy was checked manually.')
    await supervisor.getByRole('button', { name: 'Record case update' }).click()
    await expect(supervisor.getByRole('status')).toContainText('Resolved')
    await staff.getByRole('button', { name: 'Refresh case' }).click()
    await expect(staff.getByRole('status')).toContainText('Resolved')
    await expect(staff.getByText('The booked policy was checked manually.')).toBeVisible()
  } finally {
    await staffSession.close()
    await supervisorSession.close()
    await outsideSession.close()
  }
})

test('a policy administrator previews a different notice window before publication', async ({ page }) => {
  await signIn(page, 'policy.admin')
  await page.getByLabel('Policy title').fill('Shorter flexible notice')
  await page.getByLabel('Version label').fill('browser-24-hour-draft')
  await page.getByLabel('Refund notice (hours)').fill('24')
  const future = new Date(Date.now() + 2 * 24 * 60 * 60 * 1000).toISOString().slice(0, 16)
  await page.getByLabel('Effective from (UTC)', { exact: true }).fill(future)
  await page.getByLabel('Policy Markdown').fill([
    '## Standard refund [standard-refund]',
    'A confirmed flexible reservation qualifies for a standard refund at least 24 hours before check-in.',
    '## Supervisor review [exception-review]',
    'A supervisor may review a confirmed flexible reservation less than 24 hours before check-in.',
  ].join('\n\n'))
  await page.getByRole('button', { name: 'Create policy draft' }).click()
  await page.getByRole('button', { name: /Simulate Shorter flexible notice/ }).click()
  await page.getByLabel('Minutes before check-in').fill('2160')
  await page.getByRole('button', { name: 'Run simulation' }).click()
  await expect(page.getByText(/browser-24-hour-draft · Standard refund eligible/)).toBeVisible()
  await expect(page.getByText(/2026-v2 · Supervisor review required/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Publish Shorter flexible notice browser-24-hour-draft' })).toBeVisible()
})
