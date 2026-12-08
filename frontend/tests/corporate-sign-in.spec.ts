import { expect, test } from '@playwright/test'

test('corporate sign-in is offered when configured and exchanges the callback once', async ({ page }) => {
  const session = await page.request.post('/api/v1/sessions', {
    data: { username: 'supervisor.york', password: 'opspilot-demo' },
  })
  expect(session.ok()).toBe(true)
  let exchanges = 0
  await page.route('**/api/v1/sso/config', route => route.fulfill({ json: { corporate: true, demo_password: false } }))
  const credentials = await session.json()
  await page.route('**/api/v1/sso/exchange', route => {
    exchanges++
    return route.fulfill({ json: credentials })
  })
  await page.goto('/')
  await expect(page.getByRole('link', { name: 'Sign in with your corporate account' }))
    .toHaveAttribute('href', '/api/v1/sso/start')
  await expect(page.getByLabel('Password')).toHaveCount(0)
  await page.goto('/?sso=1')
  await expect(page.getByRole('heading', { name: 'Approval queue' })).toBeVisible()
  expect(exchanges).toBe(1)
  expect(new URL(page.url()).searchParams.has('sso')).toBe(false)
})
