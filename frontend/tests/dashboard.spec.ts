import { expect, test } from '@playwright/test'

test('supervisor filters operations metrics to the assigned property and opens the case centre', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Username').fill('supervisor.york')
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('button', { name: 'Operations dashboard' }).click()
  await expect(page.getByRole('table', { name: 'Property metrics for the last 7 days' })).toBeVisible()
  await expect(page.getByRole('rowheader', { name: 'YORK' })).toBeVisible()
  await expect(page.getByRole('rowheader', { name: 'BATH' })).toHaveCount(0)
  await page.getByRole('combobox', { name: 'Property', exact: true }).selectOption('YORK')
  await page.getByRole('combobox', { name: 'Decision period', exact: true }).selectOption('30')
  await expect(page.getByRole('table', { name: 'Property metrics for the last 30 days' })).toBeVisible()
  await page.getByRole('button', { name: 'Open case centre' }).click()
  await expect(page.getByRole('heading', { name: 'Case centre' })).toBeVisible()
})
