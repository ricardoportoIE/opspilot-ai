import { expect, test } from '@playwright/test'

test('corporate sign-in is offered when configured and exchanges the callback once', async ({ page }) => {
  let exchanges = 0
  await page.route('**/api/v1/sso/config', route => route.fulfill({ json: { corporate: true, demo_password: false } }))
  await page.route('**/api/v1/sso/exchange', async route => {
    exchanges++
    const origin = new URL(route.request().url()).origin
    const response = await page.request.post(`${origin}/api/v1/sessions?browser=true`, {
      headers: { Origin: origin },
      data: { username: 'supervisor.york', password: 'opspilot-demo' },
    })
    expect(response.ok()).toBe(true)
    return route.fulfill({ json: await response.json() })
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
