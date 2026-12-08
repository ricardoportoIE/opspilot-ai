import { expect, test, type Locator } from '@playwright/test'

function labelContrast(button: Locator) {
  return button.evaluate(element => {
    function luminance(colour: string) {
      const [red, green, blue] = Array.from(colour.matchAll(/\d+/g), channel => {
        const value = Number(channel[0]) / 255
        return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
      })
      return 0.2126 * red + 0.7152 * green + 0.0722 * blue
    }

    const style = getComputedStyle(element)
    const background = style.backgroundColor === 'rgba(0, 0, 0, 0)'
      ? getComputedStyle(element.closest('.card')!).backgroundColor
      : style.backgroundColor
    const values = [luminance(style.color), luminance(background)]
    return (Math.max(...values) + 0.05) / (Math.min(...values) + 0.05)
  })
}

test('supervisor filters operations metrics to the assigned property and opens the case centre', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Username').fill('supervisor.york')
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('button', { name: 'Operations dashboard' }).click()
  await expect(page.getByRole('table', { name: 'Property metrics for the last 7 days' })).toBeVisible()
  const metrics = page.getByRole('table', { name: 'Property metrics for the last 7 days' })
  await expect(metrics.getByRole('rowheader', { name: 'YORK' })).toBeVisible()
  await expect(metrics.getByRole('rowheader', { name: 'BATH' })).toHaveCount(0)
  const activity = page.getByRole('table', { name: 'Assessment activity for the last 7 days' })
  await expect(activity.getByRole('rowheader', { name: 'YORK' })).toBeVisible()
  await expect(activity.getByRole('rowheader', { name: 'BATH' })).toHaveCount(0)
  await page.getByRole('combobox', { name: 'Property', exact: true }).selectOption('YORK')
  await page.getByRole('combobox', { name: 'Decision period', exact: true }).selectOption('30')
  await expect(page.getByRole('table', { name: 'Property metrics for the last 30 days' })).toBeVisible()
  const caseCentre = page.getByRole('button', { name: 'Open case centre' })
  await expect.poll(() => labelContrast(caseCentre)).toBeGreaterThanOrEqual(4.5)
  await caseCentre.hover()
  await caseCentre.evaluate(async element => {
    await Promise.all(element.getAnimations().map(animation => animation.finished))
  })
  expect(await labelContrast(caseCentre)).toBeGreaterThanOrEqual(4.5)
  await caseCentre.click()
  await expect(page.getByRole('heading', { name: 'Case centre' })).toBeVisible()
})
