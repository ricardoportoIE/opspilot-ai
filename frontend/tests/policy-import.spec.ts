import { expect, test } from '@playwright/test'

function policyPdf() {
  const text = 'A confirmed flexible reservation qualifies for a standard refund at least 48 hours before check-in.'
  const stream = `BT /F1 9 Tf 20 500 Td (${text}) Tj ET\n`
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 640 600] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    `<< /Length ${stream.length} >>\nstream\n${stream}endstream`,
  ]
  let document = '%PDF-1.4\n'
  const offsets = objects.map((object, index) => {
    const offset = document.length
    document += `${index + 1} 0 obj\n${object}\nendobj\n`
    return offset
  })
  const index = document.length
  document += `xref\n0 6\n0000000000 65535 f \n`
  document += offsets.map(offset => `${String(offset).padStart(10, '0')} 00000 n \n`).join('')
  document += `trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${index}\n%%EOF\n`
  return Buffer.from(document, 'ascii')
}

test('policy administrator imports a PDF and reviews section changes before publication', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Username').fill('policy.admin')
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByLabel('Policy document').setInputFiles({
    name: 'refund-policy.pdf', mimeType: 'application/pdf', buffer: policyPdf(),
  })
  await page.getByRole('button', { name: 'Extract document text' }).click()
  await expect(page.getByLabel('Policy Markdown')).toHaveValue(/## Page 1 \[standard-refund\]/)
  await page.getByLabel('Policy title').fill('PDF refund policy')
  await page.getByLabel('Version label').fill('pdf-browser-draft')
  await page.getByLabel('Effective from (UTC)', { exact: true })
    .fill(new Date(Date.now() + 3 * 24 * 60 * 60 * 1000).toISOString().slice(0, 16))
  await page.getByRole('button', { name: 'Create policy draft' }).click()
  await page.getByRole('button', { name: /Compare PDF refund policy/ }).click()
  await expect(page.getByRole('heading', { name: 'Section changes for pdf-browser-draft' })).toBeVisible()
  await expect(page.getByText('standard-refund', { exact: true })).toBeVisible()
})
