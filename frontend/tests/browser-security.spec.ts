import { expect, test } from '@playwright/test'

test('workspace uses restricted response headers and a browser-only session', async ({ page }) => {
  const navigation = await page.goto('/')
  const headers = navigation?.headers()
  expect(headers?.['content-security-policy']).toContain("frame-ancestors 'none'")
  expect(headers?.['content-security-policy']).toContain("script-src 'self'")
  expect(headers?.['x-content-type-options']).toBe('nosniff')
  expect(headers?.['referrer-policy']).toBe('no-referrer')
  await page.getByLabel('Username').fill('staff.york')
  await page.getByLabel('Password').fill('opspilot-demo')
  const login = page.waitForResponse(response => response.url().endsWith('/sessions?browser=true'))
  await page.getByRole('button', { name: 'Sign in' }).click()
  expect(await (await login).json()).not.toHaveProperty('token')
  await expect(page.getByRole('heading', { name: 'Reservation enquiry' })).toBeVisible()
  const sessionCookie = (await page.context().cookies()).find(cookie => cookie.name.endsWith('opspilot_session'))
  expect(sessionCookie?.httpOnly).toBe(true)
  expect(sessionCookie?.sameSite).toBe('Strict')
  expect(await page.evaluate(() => ({
    accessibleCookie: document.cookie.includes('opspilot_session'),
    storedSession: sessionStorage.getItem('opspilot-session'),
  }))).toEqual({ accessibleCookie: false, storedSession: null })
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Reservation enquiry' })).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  expect((await page.request.get('/api/v1/me')).status()).toBe(401)
})
