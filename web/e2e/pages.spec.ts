// The registry, settings, audit and onboarding pages, and the light theme.
import { expect, test } from '@playwright/test'

test('the registry says what ran here, and a registered agent carries only the name of its credential', async ({ page }) => {
  await page.goto('/?view=agents')
  await expect(page.getByRole('heading', { name: 'Agents and judges' })).toBeVisible()
  await expect(page.getByRole('row', { name: /^oracle/ })).toContainText('graded trials here')
  await expect(page.getByRole('row', { name: /^sim-judge/ })).toContainText('simulated')
  await expect(page.getByRole('row', { name: /^anthropic-judge/ })).toContainText('unverified')

  await page.getByRole('button', { name: 'Register a model agent' }).click()
  await page.getByLabel('Name', { exact: true }).fill('codex-pilot')
  await page.getByLabel('Harbor agent', { exact: true }).fill('codex')
  await page.getByLabel('Model', { exact: true }).fill('some-model')
  await page.getByLabel('Provider', { exact: true }).fill('openai')
  await page.getByLabel('Credential variable').fill('OPENAI_API_KEY')
  await page.getByLabel('Your name').fill('browser')
  await page.getByRole('button', { name: 'Register', exact: true }).click()

  const registered = page.getByRole('row', { name: /^codex-pilot/ })
  await expect(registered).toContainText('unverified')
  await expect(registered).toContainText('never run here')
  await expect(registered).toContainText('OPENAI_API_KEY')
  await expect(registered).toContainText('not pinned') // no version was given, and the row says so
})

test('a consent is granted and revoked on the settings page, and both are in the audit log', async ({ page }) => {
  await page.goto('/?view=settings')
  await expect(page.getByText('Paid calls are not approved')).toBeVisible()
  await expect(page.getByText('Nothing is allowed')).toBeVisible()

  await page.getByLabel('Your name').fill('browser')
  await page.getByLabel('Provider').fill('anthropic')
  await page.getByLabel('Class of data').selectOption('evidence')
  await page.getByRole('button', { name: 'Allow' }).click()
  const consent = page.getByRole('row', { name: /^anthropic evidence/ })
  await expect(consent).toContainText('in force')

  await page.getByRole('button', { name: 'Revoke evidence to anthropic' }).click()
  await expect(consent).toContainText('revoked by browser')

  await page.goto('/?view=audit')
  await expect(page.getByRole('row', { name: /consent\.revoked/ })).toContainText('browser')
  await expect(page.getByRole('row', { name: /consent\.granted/ })).toContainText('anthropic')
  await page.getByLabel('Action').selectOption('agent.registered')
  await expect(page.getByRole('row', { name: /agent:codex-pilot/ })).toContainText('OPENAI_API_KEY')
})

test('onboarding reads what is recorded, and the light theme is remembered', async ({ page }) => {
  await page.goto('/?view=onboarding')
  await expect(page.getByRole('heading', { name: 'Run an experiment' })).toContainText('done')
  await expect(page.getByRole('heading', { name: 'Record the built-in agents' })).toContainText('done')

  await expect(page.locator('html')).not.toHaveAttribute('data-theme', 'light')
  await page.getByRole('button', { name: 'light theme' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  const paper = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.getByRole('button', { name: 'dark theme' }).click()
  await expect(page.locator('html')).not.toHaveAttribute('data-theme', 'light')
  const graphite = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
  expect(paper).not.toBe(graphite)
})
