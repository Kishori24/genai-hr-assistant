// Targeted local Playwright E2E regression tests for Phase 1 Astra review findings:
//   1. Delayed tenant-switch isolation (directory, members, AI one-time invite token handoff)
//   2. Invite preview bound to exact token (input change invalidation + delayed preview discarded)
//   3. Logout isolation (pending #accept-invite token cleared on sign-out)
//   4. Solo-org deletion disclosure & server/UI acknowledgment enforcement
//
// Expects:
//   - Backend running at E2E_API_URL (default http://127.0.0.1:8011) with a fresh temp SQLite DB
//   - Frontend running at E2E_WEB_URL (default http://127.0.0.1:4173) targeting E2E_API_URL
//   - PLAYWRIGHT_CORE_PATH pointing to playwright-core (or installed in node_modules)
//   - Optional CHROMIUM_PATH pointing to a local Chromium binary
import { createRequire } from 'node:module'
import assert from 'node:assert/strict'

const require = createRequire(import.meta.url)
const pwModule = process.env.PLAYWRIGHT_CORE_PATH || 'playwright-core'
const { chromium } = require(pwModule)

const WEB_URL = (process.env.E2E_WEB_URL || 'http://127.0.0.1:4173').replace(/\/$/, '')
const CHROMIUM_PATH = process.env.CHROMIUM_PATH || undefined

function deferred() {
  let resolve
  const promise = new Promise((res) => {
    resolve = res
  })
  return { promise, resolve }
}

async function registerAndOnboard(page, { name, email, password = 'StrongPass123!' }) {
  await page.goto(WEB_URL, { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.locator('input[name="name"]').fill(name)
  await page.locator('input[name="email"]').fill(email)
  await page.locator('input[name="password"]').fill(password)
  await page.getByRole('button', { name: /Create your account/i }).click()

  await page.getByRole('button', { name: /Save and open dashboard/i }).waitFor()
  await page.locator('input[name="skills"]').fill('People Ops')
  await page.locator('input[name="experience"]').fill('5')
  await page.getByRole('button', { name: /Save and open dashboard/i }).click()
  await page.locator('aside').getByRole('button', { name: 'Organization' }).waitFor()
}

async function createOrg(page, name, industry = 'Software') {
  const form = page.locator('form').filter({ has: page.locator('input[name="industry"]') })
  if ((await form.count()) === 0) {
    await page.getByRole('button', { name: 'Create organization' }).first().click()
    await form.waitFor()
  }
  await page.locator('input[name="name"]').fill(name)
  await page.locator('input[name="industry"]').fill(industry)
  await form.getByRole('button', { name: 'Create organization' }).click()
  await page.getByText(`Created ${name}`).waitFor()
}

async function run() {
  const browser = await chromium.launch({
    headless: true,
    executablePath: CHROMIUM_PATH,
  })
  const errors = []

  try {
    // -----------------------------------------------------------------------
    // Scenario 1: Delayed tenant switch must NOT leak Org A data or invite token into Org B
    // -----------------------------------------------------------------------
    const ctx1 = await browser.newContext({ viewport: { width: 1280, height: 800 } })
    const page1 = await ctx1.newPage()
    page1.on('pageerror', (err) => errors.push(`ctx1 pageerror: ${err.message}`))

    await registerAndOnboard(page1, { name: 'Switch Owner', email: 'switch.owner@example.com' })
    await page1.locator('aside').getByRole('button', { name: 'Organization' }).click()
    await page1.getByRole('heading', { name: 'Organization', exact: true }).waitFor()
    await createOrg(page1, 'Alpha Tenant')
    const orgASelect = page1.locator('#org-switcher-select')
    await orgASelect.waitFor()
    const orgAId = await orgASelect.inputValue()

    await createOrg(page1, 'Beta Tenant')
    const orgBId = await orgASelect.inputValue()
    assert.notEqual(orgAId, orgBId, 'should have two distinct organizations')

    // Switch back to Alpha and prepare an AI invite plan
    await orgASelect.selectOption(orgAId)
    await page1.getByRole('tab', { name: /Orgix AI Actions/i }).click()
    await page1.getByLabel('Action instruction').fill('Invite invitee.alpha@example.com as employee')
    await page1.getByRole('button', { name: /Preview plan/i }).click()
    await page1.getByRole('region', { name: 'Action plan preview' }).waitFor()

    // Hold Org A's confirm response AND Org A's summary/employees requests in flight
    const confirmGate = deferred()
    const confirmStarted = deferred()
    const empAGate = deferred()
    const empAStarted = deferred()
    let capturedAlphaToken = ''

    await page1.route(`**/api/v1/organizations/${orgAId}/ai/actions/*/confirm`, async (route) => {
      const response = await route.fetch()
      const body = await response.json()
      capturedAlphaToken = body.invite_code || ''
      confirmStarted.resolve()
      await confirmGate.promise
      await route.fulfill({ response, body: JSON.stringify(body) })
    })

    await page1.route(`**/api/v1/organizations/${orgAId}/employees*`, async (route) => {
      const response = await route.fetch()
      empAStarted.resolve()
      await empAGate.promise
      await route.fulfill({ response })
    })

    // Trigger Org A confirm (delayed) and immediately switch to Org B
    await page1.getByRole('button', { name: /Confirm & create invite/i }).click()
    await confirmStarted.promise
    await orgASelect.selectOption(orgBId)
    await page1.locator('main').getByText('Beta Tenant').first().waitFor()

    // Now release Org A's delayed confirm response (which contains a one-time invite token!)
    confirmGate.resolve()
    await page1.waitForTimeout(400)

    // Verify Org B does NOT show Org A's one-time invite handoff or token
    assert.equal(await page1.getByRole('region', { name: 'Invitation handoff' }).count(), 0, 'Org A invite handoff must not leak into Org B')
    assert.ok(capturedAlphaToken.length >= 16, 'captured Alpha invite token should be non-empty')
    assert.equal((await page1.locator('main').innerText()).includes(capturedAlphaToken), false, 'Org A invite token must not appear in Org B UI')

    // Also verify delayed Employees response from Org A does not overwrite Org B
    await page1.locator('aside').getByRole('button', { name: 'Employees' }).click()
    await page1.getByText('Tenant-isolated directory for').waitFor()
    await orgASelect.selectOption(orgAId)
    await empAStarted.promise
    await orgASelect.selectOption(orgBId)
    await page1.getByText('Tenant-isolated directory for Beta Tenant').waitFor()
    empAGate.resolve()
    await page1.waitForTimeout(300)
    const empMainText = await page1.locator('main').innerText()
    assert.ok(empMainText.includes('Beta Tenant'), 'Employees page must remain scoped to Beta Tenant')
    assert.equal(empMainText.includes('Alpha Tenant'), false, 'Delayed Alpha response must not overwrite Beta Tenant')

    await page1.unrouteAll({ behavior: 'ignoreErrors' })
    console.log('E2E_SEC_PASS_1: delayed tenant switch & one-time invite token isolation')

    // -----------------------------------------------------------------------
    // Scenario 2: Invite preview bound to exact token & delayed preview discarded
    // -----------------------------------------------------------------------
    const ctx2 = await browser.newContext({ viewport: { width: 1280, height: 800 } })
    const page2 = await ctx2.newPage()
    page2.on('pageerror', (err) => errors.push(`ctx2 pageerror: ${err.message}`))
    await registerAndOnboard(page2, { name: 'Preview Tester', email: 'invitee.alpha@example.com' })
    await page2.locator('aside').getByRole('button', { name: 'Organization' }).click()

    const previewGate = deferred()
    const previewStarted = deferred()
    await page2.route('**/api/v1/invitations/preview', async (route) => {
      const post = route.request().postDataJSON()
      if (post?.token === capturedAlphaToken) {
        const response = await route.fetch()
        previewStarted.resolve()
        await previewGate.promise
        await route.fulfill({ response })
      } else {
        await route.continue()
      }
    })

    const inviteInput = page2.getByLabel('Invite link or code')
    await inviteInput.fill(capturedAlphaToken)
    await page2.getByRole('button', { name: /Review invite/i }).click()
    await previewStarted.promise

    // Change the input while preview A is still in flight
    const fakeTokenB = 'invalid-token-B-12345678901234567890'
    await inviteInput.fill(fakeTokenB)
    previewGate.resolve()
    await page2.waitForTimeout(400)

    // Preview for Alpha must NOT be displayed when input holds fakeTokenB
    assert.equal(await page2.getByRole('region', { name: 'Invitation preview' }).count(), 0, 'Delayed preview for token A must be discarded after input changed to token B')
    assert.equal(await page2.getByRole('button', { name: /Accept invitation/i }).count(), 0, 'Accept button must not be enabled for unreviewed token B')

    // Now review valid token A, verify preview shows, then edit input -> preview disappears immediately
    await page2.unroute('**/api/v1/invitations/preview')
    await inviteInput.fill(capturedAlphaToken)
    await page2.getByRole('button', { name: /Review invite/i }).click()
    await page2.getByRole('region', { name: 'Invitation preview' }).waitFor()
    await inviteInput.fill(capturedAlphaToken + 'x')
    assert.equal(await page2.getByRole('region', { name: 'Invitation preview' }).count(), 0, 'Editing invite input must immediately clear preview')
    console.log('E2E_SEC_PASS_2: invite preview bound to exact token & stale preview discarded')

    // -----------------------------------------------------------------------
    // Scenario 3: Logout clears pending #accept-invite token (no cross-account exposure)
    // -----------------------------------------------------------------------
    const ctx3 = await browser.newContext({ viewport: { width: 1280, height: 800 } })
    const page3 = await ctx3.newPage()
    page3.on('pageerror', (err) => errors.push(`ctx3 pageerror: ${err.message}`))

    await page3.goto(`${WEB_URL}/#accept-invite=${capturedAlphaToken}`, { waitUntil: 'networkidle' })
    assert.equal(page3.url().includes('accept-invite'), false, 'invite token must be stripped from URL')
    await page3.getByText('Organization invitation detected', { exact: false }).waitFor()

    // Sign in as User A, verify token is pre-filled, then log out
    await page3.getByRole('button', { name: 'Create account' }).click()
    await page3.locator('input[name="name"]').fill('User A Logout')
    await page3.locator('input[name="email"]').fill('usera.logout@example.com')
    await page3.locator('input[name="password"]').fill('StrongPass123!')
    await page3.getByRole('button', { name: /Create your account/i }).click()
    await page3.getByRole('button', { name: /Save and open dashboard/i }).waitFor()
    await page3.locator('input[name="skills"]').fill('Ops')
    await page3.locator('input[name="experience"]').fill('2')
    await page3.getByRole('button', { name: /Save and open dashboard/i }).click()

    await page3.getByLabel('Invite link or code').waitFor()
    assert.equal(await page3.getByLabel('Invite link or code').inputValue(), capturedAlphaToken, 'User A should see pending invite token before logout')

    // Log out from Settings
    await page3.locator('aside').getByRole('button', { name: 'Settings' }).click()
    await page3.locator('main').getByRole('button', { name: 'Log out' }).click()
    await page3.getByRole('button', { name: 'Create account' }).waitFor()

    // User B signs in on same browser session -> pending invite token MUST be cleared
    await page3.getByRole('button', { name: 'Create account' }).click()
    await page3.locator('input[name="name"]').fill('User B Clean')
    await page3.locator('input[name="email"]').fill('userb.clean@example.com')
    await page3.locator('input[name="password"]').fill('StrongPass123!')
    await page3.getByRole('button', { name: /Create your account/i }).click()
    await page3.getByRole('button', { name: /Save and open dashboard/i }).waitFor()
    await page3.locator('input[name="skills"]').fill('Ops')
    await page3.locator('input[name="experience"]').fill('2')
    await page3.getByRole('button', { name: /Save and open dashboard/i }).click()

    await page3.locator('aside').getByRole('button', { name: 'Organization' }).click()
    await page3.getByLabel('Invite link or code').waitFor()
    assert.equal(await page3.getByLabel('Invite link or code').inputValue(), '', 'Pending invite token must be cleared on logout')
    console.log('E2E_SEC_PASS_3: logout clears pending invite token')

    // -----------------------------------------------------------------------
    // Scenario 4: Solo-org deletion disclosure requires explicit acknowledgment
    // -----------------------------------------------------------------------
    await createOrg(page3, 'Doomed Solo Org')
    await page3.locator('aside').getByRole('button', { name: 'Settings' }).click()
    const affectedRegion = page3.getByRole('region', { name: 'Affected organizations' })
    await affectedRegion.waitFor()
    const affectedText = await affectedRegion.innerText()
    assert.ok(affectedText.includes('Doomed Solo Org'), 'Settings must disclose exact solo organization name')
    assert.ok(affectedText.includes('employee history'), 'Settings must disclose permanent deletion of employee history')

    const deleteBtn = page3.getByRole('button', { name: 'Delete account' })
    assert.equal(await deleteBtn.isDisabled(), true, 'Delete account must be disabled before acknowledging solo org deletion')

    await affectedRegion.locator('input[type="checkbox"]').check()
    assert.equal(await deleteBtn.isDisabled(), false, 'Delete account should enable after acknowledging solo org deletion')

    // Accept confirm dialog verifying it includes the org name, then delete account cleanly
    let dialogMessage = ''
    page3.once('dialog', async (dialog) => {
      dialogMessage = dialog.message()
      await dialog.accept()
    })
    const deleteForm = page3.locator('form').filter({ has: deleteBtn })
    await deleteForm.locator('input[name="password"]').fill('StrongPass123!')
    await deleteBtn.click()
    await page3.getByRole('button', { name: 'Create account' }).waitFor()
    assert.ok(dialogMessage.includes('Doomed Solo Org'), 'Confirmation dialog must name the affected solo org')
    console.log('E2E_SEC_PASS_4: solo-org deletion disclosure & acknowledgment enforced')

    assert.deepEqual(errors, [], `unexpected page errors: ${errors.join('; ')}`)
    console.log('E2E_SECURITY_ALL_PASS')
  } finally {
    await browser.close()
  }
}

run().catch((err) => {
  console.error('E2E_SECURITY_FAIL:', err)
  process.exit(1)
})
