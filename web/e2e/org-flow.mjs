// Targeted local Playwright E2E test for Orgix Phase 1 Organization flow.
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

async function run() {
  const suffix = Date.now().toString(36)
  const browser = await chromium.launch({
    headless: true,
    executablePath: CHROMIUM_PATH,
  })
  const errors = []

  try {
    // --- Context 1: Owner registers, creates org, plans & confirms AI invite ---
    const ownerCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
    const ownerPage = await ownerCtx.newPage()
    ownerPage.on('pageerror', (err) => {
      console.error('OWNER_PAGEERROR:', err.message)
      errors.push(`owner pageerror: ${err.message}`)
    })
    ownerPage.on('console', (msg) => {
      if (msg.type() === 'error') console.error('OWNER_CONSOLE_ERROR:', msg.text())
    })

    await ownerPage.goto(WEB_URL, { waitUntil: 'networkidle' })
    await ownerPage.getByRole('button', { name: 'Create account' }).waitFor({ timeout: 15000 })
    const heroText = await ownerPage.locator('main').innerText()
    assert.ok(heroText.includes('HIRE SMARTER. MANAGE EFFORTLESSLY. WORK HUMANLY.'), 'auth hero should display Orgix tagline')

    // Register owner
    await ownerPage.getByRole('button', { name: 'Create account' }).click()
    await ownerPage.locator('input[name="name"]').fill('Olivia Owner')
    await ownerPage.locator('input[name="email"]').fill('olivia.e2e' + suffix + '@example.com')
    await ownerPage.locator('input[name="password"]').fill('StrongPass123!')
    await ownerPage.getByRole('button', { name: /Create your account/i }).click()

    // Complete candidate onboarding profile (existing flow preserved)
    await ownerPage.getByRole('button', { name: /Save and open dashboard/i }).waitFor()
    await ownerPage.locator('input[name="skills"]').fill('People Ops, Recruiting')
    await ownerPage.locator('input[name="experience"]').fill('6')
    await ownerPage.getByRole('button', { name: /Save and open dashboard/i }).click()

    // Navigate to Organization page
    await ownerPage.locator('aside').getByRole('button', { name: 'Organization' }).click()
    await ownerPage.getByRole('heading', { name: 'Organization', exact: true }).waitFor()

    // Create organization
    await ownerPage.locator('input[name="name"]').fill('Helios Orgix E2E ' + suffix)
    await ownerPage.locator('input[name="industry"]').fill('Software')
    await ownerPage.locator('form').filter({ has: ownerPage.locator('input[name="industry"]') }).getByRole('button', { name: 'Create organization' }).click()
    await ownerPage.getByText('Created Helios Orgix E2E ' + suffix).waitFor()
    await ownerPage.locator('#org-switcher-select').waitFor()

    // Verify Analytics shows server-backed metrics (NOT sample data)
    await ownerPage.locator('aside').getByRole('button', { name: 'Analytics' }).click()
    await ownerPage.getByText('Live server-backed metrics for Helios Orgix E2E ' + suffix).waitFor()
    assert.equal(await ownerPage.getByText('Sample data').count(), 0)

    // Switch back to Organization and run Orgix AI invite action (incomplete -> clarification -> confirm)
    await ownerPage.locator('aside').getByRole('button', { name: 'Organization' }).click()
    await ownerPage.getByRole('tab', { name: /Orgix AI Actions/i }).click()

    // Clarification flow
    await ownerPage.getByLabel('Action instruction').fill('Invite jane.e2e' + suffix + '@example.com')
    await ownerPage.getByRole('button', { name: /Preview plan/i }).click()
    await ownerPage.getByRole('region', { name: 'Clarification required' }).waitFor()
    await ownerPage.getByRole('button', { name: 'Cancel' }).click()

    // Valid invite instruction -> explicit confirmation -> one-time copyable handoff
    await ownerPage.getByLabel('Action instruction').fill('Invite jane.e2e' + suffix + '@example.com as an employee in the Engineering team')
    await ownerPage.getByRole('button', { name: /Preview plan/i }).click()
    await ownerPage.getByRole('region', { name: 'Action plan preview' }).waitFor()
    await ownerPage.getByRole('button', { name: /Confirm & create invite/i }).click()

    const handoff = ownerPage.getByRole('region', { name: 'Invitation handoff' })
    await handoff.waitFor()
    const inviteUrl = await handoff.getByLabel('Invitation link').inputValue()
    const inviteCode = await handoff.getByLabel('Invitation code').inputValue()
    assert.ok(inviteUrl.includes('#accept-invite='), 'invite URL should contain #accept-invite=')
    assert.ok(inviteCode.length >= 16, 'invite code should be non-empty')

    // --- Context 2: Invitee signs up via invite link fragment and accepts ---
    const inviteeCtx = await browser.newContext({ viewport: { width: 390, height: 844 } })
    const inviteePage = await inviteeCtx.newPage()
    inviteePage.on('pageerror', (err) => errors.push(`invitee pageerror: ${err.message}`))

    // Load invite link pointing to local WEB_URL with the generated #accept-invite fragment
    const hashFragment = inviteUrl.slice(inviteUrl.indexOf('#'))
    await inviteePage.goto(`${WEB_URL}/${hashFragment}`, { waitUntil: 'networkidle' })
    // Verify token was stripped from the URL bar immediately
    assert.equal(inviteePage.url().includes('accept-invite'), false, 'invite token must be cleared from URL bar')
    await inviteePage.getByText('Organization invitation detected', { exact: false }).waitFor()

    await inviteePage.getByRole('button', { name: 'Create account' }).click()
    await inviteePage.locator('input[name="name"]').fill('Jane Invitee')
    await inviteePage.locator('input[name="email"]').fill('jane.e2e' + suffix + '@example.com')
    await inviteePage.locator('input[name="password"]').fill('StrongPass123!')
    await inviteePage.getByRole('button', { name: /Create your account/i }).click()

    await inviteePage.getByRole('button', { name: /Save and open dashboard/i }).waitFor()
    await inviteePage.locator('input[name="skills"]').fill('TypeScript, Python')
    await inviteePage.locator('input[name="experience"]').fill('4')
    await inviteePage.getByRole('button', { name: /Save and open dashboard/i }).click()

    // Automatically lands on Organization page with invite pre-filled
    await inviteePage.getByRole('button', { name: /Review invite/i }).waitFor()
    await inviteePage.getByRole('button', { name: /Review invite/i }).click()
    await inviteePage.getByRole('region', { name: 'Invitation preview' }).waitFor()
    await inviteePage.getByText('Helios Orgix E2E ' + suffix, { exact: false }).first().waitFor()
    await inviteePage.getByRole('button', { name: /Accept invitation/i }).click()
    await inviteePage.getByText('Joined Helios Orgix E2E ' + suffix).waitFor()

    // Verify Employee directory shows both Olivia and Jane on mobile bottom nav
    await inviteePage.locator('nav').getByRole('button', { name: 'Team' }).click()
    await inviteePage.getByRole('heading', { name: 'Employees', exact: true }).waitFor()
    await inviteePage.getByText('Jane Invitee').waitFor()
    await inviteePage.getByText('Olivia Owner').waitFor()

    // Verify owner sees updated live counts & Audit Log has entries without raw token
    await ownerPage.locator('aside').getByRole('button', { name: 'Employees' }).click()
    await ownerPage.getByText('Jane Invitee').waitFor()
    await ownerPage.locator('aside').getByRole('button', { name: 'Organization' }).click()
    await ownerPage.getByRole('tab', { name: 'Audit Log' }).click()
    await ownerPage.getByText('invitation.accepted').waitFor()
    assert.equal((await ownerPage.locator('main').innerText()).includes(inviteCode), false, 'audit log must not expose raw invite code')

    assert.deepEqual(errors, [], `unexpected page errors: ${errors.join('; ')}`)
    console.log('E2E_PASS: owner create/AI invite/clarify/confirm + invitee fragment accept + mobile employee directory + audit check')
  } finally {
    await browser.close()
  }
}

run().catch((err) => {
  console.error('E2E_FAIL:', err)
  process.exit(1)
})
