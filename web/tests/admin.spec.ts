import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { expect, test, type Page } from '@playwright/test'

const artifactDir = resolve(process.cwd(), '../qa-artifacts')
const username = process.env.TELEMETRY_ADMIN_USERNAME || 'admin'
const password = process.env.TELEMETRY_ADMIN_PASSWORD
const unique = () => 'Interface verification ' + Date.now().toString(36)

async function screen(page: Page, name: string) {
  await mkdir(artifactDir, { recursive: true })
  await page.screenshot({
    path: resolve(artifactDir, name + '.png'), animations: 'disabled',
    mask: [page.locator('.secret-display code')], maskColor: '#526377',
  })
}
async function credentials(page: Page, secret: string) {
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(secret)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('administer projects and rotate keys using the actual Nginx and API deployment', async ({ page, context }) => {
  test.skip(!password, 'Set the administrator password for the running Compose stack')
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const browserErrors: string[] = []
  page.on('pageerror', (error) => browserErrors.push(error.message))
  await page.goto('/projects')
  await expect(page).toHaveURL(/\/login$/)
  await screen(page, '01-login')
  await credentials(page, 'invalid-test-password')
  await expect(page.getByRole('alert')).toHaveText('The username or password is incorrect.')

  let releaseProjects: () => void = () => {}
  const projectsDeferred = new Promise<void>((resolve) => { releaseProjects = resolve })
  await page.route('**/api/admin/projects', async (route) => {
    if (route.request().method() === 'GET') await projectsDeferred
    await route.continue()
  })
  await credentials(page, password!)
  await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible()
  await expect(page.getByLabel('Loading results')).toBeVisible()
  await screen(page, '02-loading')
  const loaded = page.waitForResponse((response) => response.url().endsWith('/api/admin/projects') && response.ok())
  releaseProjects()
  await loaded
  await page.unroute('**/api/admin/projects')
  if (process.env.TELEMETRY_E2E_EMPTY === '1') {
    await expect(page.getByText('No projects yet')).toBeVisible()
    await screen(page, '03-empty-projects')
  } else {
    await expect(page.getByLabel('Projects table')).toBeVisible()
  }

  const name = unique()
  const create = page.getByRole('button', { name: 'Create project', exact: true }).first()
  await create.focus()
  await page.keyboard.press('Enter')
  const createDialog = page.getByRole('dialog', { name: 'Create project' })
  await expect(createDialog.getByLabel('Project name')).toBeFocused()
  await createDialog.getByLabel('Project name').fill(name)
  let releaseCreate: () => void = () => {}
  const createDeferred = new Promise<void>((resolve) => { releaseCreate = resolve })
  await page.route('**/api/admin/projects', async (route) => {
    if (route.request().method() === 'POST') await createDeferred
    await route.continue()
  })
  await createDialog.getByRole('button', { name: 'Create project' }).click()
  await expect(createDialog.getByRole('button', { name: 'Creating…' })).toBeDisabled()
  releaseCreate()
  await expect(page.getByRole('heading', { name })).toBeVisible()
  await page.unroute('**/api/admin/projects')
  await expect(page.getByText('No ingestion keys')).toBeVisible()
  await screen(page, '04-project-details')
  const projectUrl = page.url()

  await page.getByRole('button', { name: 'Rename project' }).click()
  const rename = page.getByRole('dialog', { name: 'Rename project' })
  const updated = name + ' updated'
  await rename.getByLabel('Project name').fill(updated)
  await rename.getByRole('button', { name: 'Save name' }).click()
  await expect(page.getByRole('heading', { name: updated })).toBeVisible()

  await page.getByRole('button', { name: 'Generate key' }).click()
  const generate = page.getByRole('dialog', { name: 'Generate ingestion key' })
  await generate.getByLabel('Key label').fill('Automation runner')
  await generate.getByRole('button', { name: 'Generate key' }).click()
  const issued = page.getByRole('dialog', { name: 'Ingestion key created' })
  await expect(issued).toBeVisible()
  const key = await issued.locator('code').textContent()
  expect(key).toMatch(/^tlm_[A-Za-z0-9_-]{43}$/)
  await screen(page, '05-key-generation')
  await page.keyboard.press('Escape')
  await expect(issued).toBeVisible()
  await issued.getByRole('button', { name: 'Copy key' }).click()
  await expect(page.getByText('Key copied')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(key)
  await issued.getByRole('button', { name: 'Done' }).click()
  await expect(page.getByText(key!)).toHaveCount(0)

  const eventId = crypto.randomUUID()
  const ingestUrl = process.env.TELEMETRY_INGESTION_URL || 'http://localhost:8081/v1/events'
  const telemetry = { events: [{ event_id: eventId, event_name: 'unexpected.signal.new', timestamp: new Date().toISOString(),
    properties: { independent_sample: 71.25, annotation: ['observed', { custom: true }] } }] }
  const submit = () => page.request.post(ingestUrl, { headers: { Authorization: 'Bearer ' + key }, data: telemetry })
  // Retain fixture identity for separate Grafana and MCP checks. The secret stays in memory.
  expect((await submit()).status()).toBe(202)
  expect((await submit()).status()).toBe(202)
  await test.info().attach('event-identifiers', {
    contentType: 'application/json', body: JSON.stringify({ projectId: projectUrl.split('/').at(-1), eventId }),
  })

  await page.getByRole('button', { name: 'Revoke Automation runner' }).click()
  const revoke = page.getByRole('alertdialog', { name: 'Revoke ingestion key' })
  await expect(revoke.getByRole('button', { name: 'Cancel' })).toBeFocused()
  await screen(page, '06-key-revocation')
  await revoke.getByRole('button', { name: 'Revoke key' }).click()
  await expect(page.getByRole('cell', { name: 'Revoked' })).toBeVisible()
  expect((await submit()).status()).toBe(401)

  await page.getByRole('button', { name: 'Disable project' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Disable project' }).click()
  await expect(page.getByRole('button', { name: 'Enable project' })).toBeEnabled()
  await page.getByRole('button', { name: 'Enable project' }).click()
  await expect(page.getByRole('button', { name: 'Disable project' })).toBeEnabled()
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Projects' }).click()
  await expect(page.getByRole('link', { name: updated, exact: true })).toBeVisible()
  await screen(page, '07-populated-projects-light')
  await page.getByRole('searchbox').fill('missing query')
  await expect(page.getByText('No matching projects')).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await expect(page.getByRole('link', { name: updated, exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Switch to dark theme' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await screen(page, '08-populated-projects-dark')
  await page.getByRole('button', { name: 'Switch to light theme' }).click()

  await page.getByRole('link', { name: 'System health' }).click()
  await expect(page.getByRole('cell', { name: 'ClickHouse Telemetry storage and ingestion readiness' })).toBeVisible()
  await screen(page, '09-system-health')

  await page.getByRole('link', { name: 'Connections' }).click()
  await expect(page.getByRole('heading', { name: 'HTTP ingestion' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Copy ingestion endpoint' })).toBeVisible()
  await screen(page, '10-connections')

  await page.route('**/api/admin/projects', (route) => route.abort('failed'))
  await page.goto('/projects')
  await expect(page.getByText('Could not reach the API.', { exact: false })).toBeVisible()
  await screen(page, '11-network-error')
  await page.unroute('**/api/admin/projects')
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByRole('link', { name: updated, exact: true })).toBeVisible()

  await page.setViewportSize({ width: 390, height: 840 })
  await page.goto(projectUrl)
  await expect(page.getByRole('heading', { name: updated })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await screen(page, '12-narrow-project')
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/login$/)
  expect(browserErrors).toEqual([])
})

test('preserves entered values on validation failure and redirects when the session expires', async ({ page }) => {
  test.skip(!password, 'Set the administrator password for the running Compose stack')
  await page.goto('/login')
  await credentials(page, password!)
  await page.getByRole('button', { name: 'Create project', exact: true }).first().click()
  const dialog = page.getByRole('dialog')
  const input = dialog.getByLabel('Project name')
  await input.fill('Preserved value')
  await page.route('**/api/admin/projects', async (route) => {
    if (route.request().method() !== 'POST') return route.continue()
    await route.fulfill({ status: 422, json: { error: { code: 'validation_error', message: 'Check fields',
      fields: [{ path: ['name'], message: 'Use a different name.' }],
    } } })
  })
  await dialog.getByRole('button', { name: 'Create project' }).click()
  await expect(dialog.getByText('Use a different name.')).toBeVisible()
  await expect(input).toHaveValue('Preserved value')
  await page.keyboard.press('Escape')
  await page.context().clearCookies()
  await page.getByRole('link', { name: 'System health' }).click()
  await expect(page).toHaveURL(/\/login$/)
})
