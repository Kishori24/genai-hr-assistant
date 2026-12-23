// Targeted local Playwright E2E test for Orgix Phase 2 Job Requisitions & Public Careers Board.
// Expects:
//   - Backend running at E2E_API_URL (default http://127.0.0.1:8012) with a fresh temp SQLite DB
//   - Frontend running at E2E_WEB_URL (default http://127.0.0.1:4174) targeting E2E_API_URL
//   - PLAYWRIGHT_CORE_PATH pointing to playwright-core (or installed in node_modules)
//   - Optional CHROMIUM_PATH pointing to a local Chromium binary
import { createRequire } from 'node:module'
import assert from 'node:assert/strict'

const require = createRequire(import.meta.url)
const pwModule = process.env.PLAYWRIGHT_CORE_PATH || 'playwright-core'
const { chromium } = require(pwModule)

const WEB_URL = (process.env.E2E_WEB_URL || 'http://127.0.0.1:4174').replace(/\/$/, '')
const API_URL = (process.env.E2E_API_URL || 'http://127.0.0.1:8012').replace(/\/$/, '')
const CHROMIUM_PATH = process.env.CHROMIUM_PATH || undefined

async function apiJson(path, { token, method = 'GET', body } = {}) {
  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  })
  const text = await res.text()
  const json = text ? JSON.parse(text) : null
  if (!res.ok) {
    throw new Error(`API ${method} ${path} failed (${res.status}): ${text}`)
  }
  return json
}

async function registerAndOnboard(page, { name, email, password, skills, experience }) {
  await page.goto(WEB_URL, { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.locator('input[name="name"]').fill(name)
  await page.locator('input[name="email"]').fill(email)
  await page.locator('input[name="password"]').fill(password)
  await page.getByRole('button', { name: /Create your account/i }).click()

  await page.getByRole('button', { name: /Save and open dashboard/i }).waitFor({ timeout: 15000 })
  await page.locator('input[name="skills"]').fill(skills)
  await page.locator('input[name="experience"]').fill(String(experience))
  await page.getByRole('button', { name: /Save and open dashboard/i }).click()
  await page.locator('aside').waitFor({ timeout: 15000 })
}

async function createOrg(page, name, industry) {
  await page.locator('aside').getByRole('button', { name: 'Organization' }).click()
  await page.getByRole('heading', { name: 'Organization', exact: true }).waitFor()
  const form = page.locator('form').filter({ has: page.locator('input[name="industry"]') })
  if ((await form.count()) === 0) {
    await page.getByRole('button', { name: 'Create organization' }).first().click()
    await form.waitFor()
  }
  await page.locator('input[name="name"]').fill(name)
  await page.locator('input[name="industry"]').fill(industry)
  await form.getByRole('button', { name: 'Create organization' }).click()
  await page.getByText(`Created ${name}`).waitFor({ timeout: 15000 })
}

async function run() {
  const browser = await chromium.launch({
    headless: true,
    executablePath: CHROMIUM_PATH,
  })
  const errors = []

  try {
    // --- Context 1: Owner creates Org A and Org B, invites HR to Org A ---
    const ownerCtx = await browser.newContext({ viewport: { width: 1280, height: 860 } })
    const ownerPage = await ownerCtx.newPage()
    ownerPage.on('pageerror', (err) => errors.push(`owner pageerror: ${err.message}`))

    const suffix = Date.now().toString(36)
    await registerAndOnboard(ownerPage, {
      name: 'Olivia Owner',
      email: `owner.${suffix}@example.com`,
      password: 'StrongPass123!',
      skills: 'Leadership, People Ops',
      experience: 8,
    })

    await createOrg(ownerPage, 'Helios Careers E2E', 'Software')
    await createOrg(ownerPage, 'Beta Careers E2E', 'Fintech')

    const ownerToken = await ownerPage.evaluate(() => localStorage.getItem('hr_token'))
    const ownerOrgs = await apiJson('/api/v1/organizations', { token: ownerToken })
    const heliosOrg = ownerOrgs.find((o) => o.name === 'Helios Careers E2E')
    assert.ok(heliosOrg, 'expected Helios Careers E2E org')

    // Switch back to Helios Careers E2E
    const switcher = ownerPage.locator('#org-switcher-select')
    await switcher.selectOption({ label: 'Helios Careers E2E' })
    await ownerPage.waitForTimeout(300)

    // Invite HR member via Orgix AI Actions
    const hrEmail = `hr.${suffix}@example.com`
    await ownerPage.locator('aside').getByRole('button', { name: 'Organization' }).click()
    await ownerPage.getByRole('tab', { name: /Orgix AI Actions/i }).click()
    await ownerPage.getByLabel('Action instruction').fill(`Invite ${hrEmail} as hr`)
    await ownerPage.getByRole('button', { name: /Preview plan/i }).click()
    await ownerPage.getByRole('region', { name: 'Action plan preview' }).waitFor()
    await ownerPage.getByRole('button', { name: /Confirm & create invite/i }).click()
    const handoff = ownerPage.getByRole('region', { name: 'Invitation handoff' })
    await handoff.waitFor()
    const inviteUrl = await handoff.getByLabel('Invitation link').inputValue()
    const hashFragment = inviteUrl.slice(inviteUrl.indexOf('#'))

    // --- Context 2: HR accepts invite, drafts/edits/submits job requisition ---
    const hrCtx = await browser.newContext({ viewport: { width: 1280, height: 860 } })
    const hrPage = await hrCtx.newPage()
    hrPage.on('pageerror', (err) => errors.push(`hr pageerror: ${err.message}`))

    await hrPage.goto(`${WEB_URL}/${hashFragment}`, { waitUntil: 'networkidle' })
    assert.equal(hrPage.url().includes('accept-invite'), false, 'invite token must be stripped')
    await hrPage.getByRole('button', { name: 'Create account' }).click()
    await hrPage.locator('input[name="name"]').fill('Hannah HR')
    await hrPage.locator('input[name="email"]').fill(hrEmail)
    await hrPage.locator('input[name="password"]').fill('StrongPass123!')
    await hrPage.getByRole('button', { name: /Create your account/i }).click()
    await hrPage.getByRole('button', { name: /Save and open dashboard/i }).waitFor()
    await hrPage.locator('input[name="skills"]').fill('Recruiting, HRIS')
    await hrPage.locator('input[name="experience"]').fill('5')
    await hrPage.getByRole('button', { name: /Save and open dashboard/i }).click()

    await hrPage.getByRole('button', { name: /Review invite/i }).click()
    await hrPage.getByRole('button', { name: /Accept invitation/i }).click()
    await hrPage.locator('#org-switcher-select').waitFor({ timeout: 15000 })

    // HR opens Recruitment and creates draft with confidential working title, then renames before submit.
    await hrPage.locator('aside').getByRole('button', { name: 'Recruitment' }).click()
    await hrPage.getByRole('heading', { name: 'Recruitment', exact: true }).waitFor()
    const boardUrl = await hrPage.getByLabel('Public careers board URL').inputValue()
    assert.ok(boardUrl.includes('#careers/'), 'board URL should use #careers/ hash route')

    await hrPage.getByRole('button', { name: /New requisition/i }).click()
    await hrPage.locator('input[name="title"]').fill('Confidential Reorganization Backfill')
    await hrPage.locator('input[name="department"]').fill('Engineering')
    await hrPage.locator('input[name="location"]').fill('Remote')
    await hrPage.locator('input[name="headcount"]').fill('2')
    await hrPage.locator('select[name="employment_type"]').selectOption('full_time')
    await hrPage.locator('select[name="experience_level"]').selectOption('senior')
    await hrPage.locator('input[name="experience_min_years"]').fill('4')
    await hrPage.locator('input[name="experience_max_years"]').fill('8')
    await hrPage.locator('input[name="salary_min"]').fill('130000')
    await hrPage.locator('input[name="salary_max"]').fill('170000')
    await hrPage.locator('input[name="salary_currency"]').fill('USD')
    await hrPage.locator('input[name="skills"]').fill('Python, FastAPI, PostgreSQL')
    await hrPage.locator('textarea[name="description"]').fill('Build secure multi-tenant APIs and reliable hiring workflows for Orgix.')
    await hrPage.getByRole('button', { name: 'Save as draft' }).click()

    await hrPage.getByText('Created draft requisition "Confidential Reorganization Backfill".').waitFor()
    const secretCard = hrPage.getByRole('article', { name: 'Confidential Reorganization Backfill' })
    await secretCard.getByRole('button', { name: 'Edit' }).click()
    await hrPage.locator('input[name="title"]').fill('Platform Engineer')
    await hrPage.getByRole('button', { name: 'Save changes' }).click()
    await hrPage.getByText('Updated draft "Platform Engineer".').waitFor()

    const hrCard = hrPage.getByRole('article', { name: 'Platform Engineer' })
    await hrCard.getByRole('button', { name: 'Submit for approval' }).click()
    await hrPage.getByText('Submitted "Platform Engineer" for approval.').waitFor()
    await hrCard.getByText('Awaiting owner or admin review').waitFor()
    assert.equal(await hrCard.getByRole('button', { name: 'Approve' }).count(), 0, 'HR must not see Approve')
    assert.equal(await hrCard.getByRole('button', { name: 'Publish opening' }).count(), 0, 'HR must not see Publish')

    // --- Owner returns for edits -> HR revises & resubmits -> Owner hits stale approve 409 -> reviews & approves ---
    await ownerPage.locator('aside').getByRole('button', { name: 'Recruitment' }).click()
    await ownerPage.getByRole('heading', { name: 'Recruitment', exact: true }).waitFor()
    const ownerCard = ownerPage.getByRole('article', { name: 'Platform Engineer' })
    await ownerCard.waitFor()
    await ownerCard.getByRole('button', { name: 'Return for edits' }).click()
    await ownerCard.getByLabel('Feedback for edits (internal only)').fill('SECRET_REVIEW_NOTE_CLARIFY_ONCALL')
    await ownerCard.getByRole('button', { name: 'Send back for edits' }).click()
    await ownerPage.getByText('Returned "Platform Engineer" for edits.').waitFor()

    // HR sees note, edits location, resubmits
    await hrPage.getByRole('button', { name: /Refresh/i }).click()
    await hrCard.getByText('SECRET_REVIEW_NOTE_CLARIFY_ONCALL').waitFor()
    await hrCard.getByRole('button', { name: 'Edit' }).click()
    await hrPage.locator('input[name="location"]').fill('Hybrid - Bengaluru')
    await hrPage.getByRole('button', { name: 'Save changes' }).click()
    await hrPage.getByText('Updated draft "Platform Engineer".').waitFor()
    await hrCard.getByRole('button', { name: 'Submit for approval' }).click()
    await hrPage.getByText('Submitted "Platform Engineer" for approval.').waitFor()

    // Owner loads pending submission (rev 6). Simulate concurrent return+edit+resubmit behind Owner's back.
    await ownerPage.getByRole('button', { name: /Refresh/i }).click()
    await ownerCard.getByText('Rev 6').waitFor()
    const listedBeforeStale = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs`, { token: ownerToken })
    const platformJob = listedBeforeStale.items.find((j) => j.title === 'Platform Engineer')
    const rRet = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${platformJob.id}/request-changes`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: platformJob.revision, note: 'SECRET_REVIEW_NOTE_CLARIFY_ONCALL' },
    })
    const rEdit = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${platformJob.id}`, {
      token: ownerToken,
      method: 'PATCH',
      body: { expected_revision: rRet.revision, headcount: 3 },
    })
    await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${platformJob.id}/submit`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: rEdit.revision },
    })

    // Stale approval click must return 409, show actionable conflict alert, and auto-refresh to Rev 9.
    await ownerCard.getByRole('button', { name: 'Approve' }).click()
    await ownerPage.getByText(/expected revision 6, current revision 9/i).waitFor({ timeout: 10000 })
    await ownerCard.getByText('Rev 9').waitFor({ timeout: 10000 })

    // Stale review binding regression (A): refreshing after a revision bump closes the form and clears old feedback.
    await ownerCard.getByRole('button', { name: 'Return for edits' }).click()
    await ownerCard.getByLabel('Feedback for edits (internal only)').fill('STALE_REV9_FEEDBACK_REFRESH')
    const rRet9 = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${platformJob.id}/request-changes`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: 9, note: 'SECRET_REVIEW_NOTE_CLARIFY_ONCALL' },
    })
    const rEdit10 = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${platformJob.id}`, {
      token: ownerToken,
      method: 'PATCH',
      body: { expected_revision: rRet9.revision, headcount: 4 },
    })
    await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${platformJob.id}/submit`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: rEdit10.revision },
    })
    await ownerPage.getByRole('button', { name: /Refresh/i }).click()
    await ownerCard.getByText('Rev 12').waitFor({ timeout: 10000 })
    assert.equal(await ownerCard.locator('.rec-return-form').count(), 0, 'stale return form must close when revision changes on refresh')
    await ownerPage.getByText(/updated to rev 12; closed stale feedback form/i).waitFor({ timeout: 10000 })
    await ownerCard.getByRole('button', { name: 'Return for edits' }).click()
    assert.equal(
      await ownerCard.getByLabel('Feedback for edits (internal only)').inputValue(),
      '',
      're-opening return form for a new revision must not carry over old feedback',
    )

    // Stale review binding regression (B): submitting feedback after a concurrent revision bump must use the captured revision and 409.
    await ownerCard.getByLabel('Feedback for edits (internal only)').fill('STALE_REV12_FEEDBACK_SUBMIT')
    const rRet12 = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${platformJob.id}/request-changes`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: 12, note: 'SECRET_REVIEW_NOTE_CLARIFY_ONCALL' },
    })
    const rEdit13 = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${platformJob.id}`, {
      token: ownerToken,
      method: 'PATCH',
      body: { expected_revision: rRet12.revision, headcount: 3 },
    })
    await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${platformJob.id}/submit`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: rEdit13.revision },
    })
    await ownerCard.getByRole('button', { name: 'Send back for edits' }).click()
    await ownerPage.getByText(/expected revision 12, current revision 15/i).waitFor({ timeout: 10000 })
    await ownerCard.getByText('Rev 15').waitFor({ timeout: 10000 })
    assert.equal(await ownerCard.locator('.rec-return-form').count(), 0, 'stale return form must close after 409 auto-refresh')
    await ownerCard.getByRole('button', { name: 'Return for edits' }).click()
    assert.equal(
      await ownerCard.getByLabel('Feedback for edits (internal only)').inputValue(),
      '',
      're-opening return form after 409 must not carry over old feedback',
    )
    await ownerCard.getByRole('button', { name: 'Cancel' }).click()

    // Owner reviews latest revision (Rev 15) and approves (still NOT public!)
    await ownerCard.getByRole('button', { name: 'Approve' }).click()
    await ownerPage.getByText('Approved "Platform Engineer". Ready for explicit publication.').waitFor()

    // --- Draft edit conflict handling: editor preserves unsaved edits & offers Load latest version ---
    const conflictDraft = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs`, {
      token: ownerToken,
      method: 'POST',
      body: {
        title: 'Conflict Draft Role',
        department: 'Operations',
        location: 'Remote',
        employment_type: 'full_time',
        experience_level: 'mid',
        headcount: 1,
        skills: ['SQL'],
        description: 'Manage operational workflows and coordinate team hiring pipelines safely.',
      },
    })
    await hrPage.getByRole('button', { name: /Refresh/i }).click()
    const conflictCard = hrPage.getByRole('article', { name: 'Conflict Draft Role' })
    await conflictCard.waitFor()
    await conflictCard.getByRole('button', { name: 'Edit' }).click()
    await hrPage.locator('input[name="title"]').fill('Unsaved HR Title Edit')
    // Bump server revision behind HR's open editor.
    await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${conflictDraft.id}`, {
      token: ownerToken,
      method: 'PATCH',
      body: { expected_revision: conflictDraft.revision, location: 'Hybrid - Mumbai' },
    })
    await hrPage.getByRole('button', { name: 'Save changes' }).click()
    const conflictBanner = hrPage.locator('.rec-conflict-banner')
    await conflictBanner.waitFor({ timeout: 10000 })
    assert.equal(await hrPage.locator('input[name="title"]').inputValue(), 'Unsaved HR Title Edit', 'unsaved edits must be preserved on 409')
    await conflictBanner.getByRole('button', { name: /Load latest version/i }).click()
    await hrPage.getByText('Loaded revision 2 of "Conflict Draft Role"').waitFor({ timeout: 10000 })
    assert.equal(await hrPage.locator('input[name="location"]').inputValue(), 'Hybrid - Mumbai')
    await hrPage.getByRole('button', { name: 'Cancel' }).first().click()

    // Verify logged-out public board does NOT expose approved-but-unpublished opening
    const publicCtx = await browser.newContext({ viewport: { width: 390, height: 844 } })
    const publicPage = await publicCtx.newPage()
    publicPage.on('pageerror', (err) => errors.push(`public pageerror: ${err.message}`))

    const boardHash = boardUrl.slice(boardUrl.indexOf('#'))
    await publicPage.goto(`${WEB_URL}/${boardHash}`, { waitUntil: 'networkidle' })
    await publicPage.getByRole('heading', { name: /Open roles at Helios Careers E2E/i }).waitFor()
    await publicPage.getByText('No published openings right now').waitFor()

    // Owner explicitly publishes -> slug derived from approved title, never confidential draft title
    await ownerCard.getByRole('button', { name: 'Publish opening' }).click()
    await ownerPage.getByText('Published "Platform Engineer" to the public careers board.').waitFor()
    const liveHref = await ownerCard.getByRole('link', { name: /View live/i }).getAttribute('href')
    assert.ok(liveHref && liveHref.startsWith('#careers/'), `expected #careers/... href, got ${liveHref}`)
    assert.ok(liveHref.includes('/platform-engineer-'), `expected slug from approved title, got ${liveHref}`)
    assert.equal(liveHref.toLowerCase().includes('confidential'), false, 'confidential draft title must not leak into slug')
    assert.equal(liveHref.toLowerCase().includes('reorganization'), false, 'confidential draft title must not leak into slug')

    // Tenant switching isolation: switch Owner to Beta Careers E2E -> zero openings leaked
    await switcher.selectOption({ label: 'Beta Careers E2E' })
    await ownerPage.getByText('No job requisitions found').waitFor({ timeout: 10000 })
    assert.equal(await ownerPage.getByRole('article', { name: 'Platform Engineer' }).count(), 0)
    const betaBoardUrl = await ownerPage.getByLabel('Public careers board URL').inputValue()
    // Switch back to Helios Careers E2E
    await switcher.selectOption({ label: 'Helios Careers E2E' })
    await ownerCard.waitFor({ timeout: 10000 })

    // Public logged-out mobile view sees published opening, NO internal note, NO fake Apply button
    await publicPage.reload({ waitUntil: 'networkidle' })
    await publicPage.getByRole('heading', { name: 'Platform Engineer' }).waitFor()
    const boardText = await publicPage.locator('body').innerText()
    assert.equal(boardText.includes('SECRET_REVIEW_NOTE_CLARIFY_ONCALL'), false, 'review note must NEVER leak publicly')
    assert.equal(await publicPage.getByRole('button', { name: /apply/i }).count(), 0, 'must not show fake apply buttons')
    assert.ok(boardText.includes('Hybrid - Bengaluru'))

    // Open job detail via View role link
    await publicPage.getByRole('link', { name: 'View role' }).click()
    await publicPage.getByRole('button', { name: 'Sign in to apply' }).waitFor()
    assert.ok(publicPage.url().includes(liveHref), 'detail hash should remain in URL')
    const detailText = await publicPage.locator('body').innerText()
    assert.equal(detailText.includes('SECRET_REVIEW_NOTE_CLARIFY_ONCALL'), false, 'review note must not appear on detail')
    assert.equal(await publicPage.getByRole('button', { name: 'Submit application' }).count(), 0, 'logged-out visitor must not see direct submit button')

    // --- Seed 21 additional published openings to verify pagination on staff & public boards ---
    for (let i = 1; i <= 21; i++) {
      const createdExtra = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs`, {
        token: ownerToken,
        method: 'POST',
        body: {
          title: `Pagination Role ${String(i).padStart(2, '0')}`,
          department: 'Engineering',
          location: 'Remote',
          employment_type: 'full_time',
          experience_level: 'mid',
          headcount: 1,
          skills: ['TypeScript'],
          description: 'Support scalable multi-tenant hiring workflows across distributed teams.',
        },
      })
      const subExtra = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${createdExtra.id}/submit`, {
        token: ownerToken,
        method: 'POST',
        body: { expected_revision: createdExtra.revision },
      })
      const appExtra = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${createdExtra.id}/approve`, {
        token: ownerToken,
        method: 'POST',
        body: { expected_revision: subExtra.revision },
      })
      await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${createdExtra.id}/publish`, {
        token: ownerToken,
        method: 'POST',
        body: { expected_revision: appExtra.revision },
      })
    }

    // Staff pagination (23 total: 22 published + 1 draft).
    await ownerPage.getByRole('button', { name: /Refresh/i }).click()
    const staffNav = ownerPage.getByRole('navigation', { name: 'Requisitions pagination' })
    await staffNav.getByText('Showing 1–20 of 23').waitFor({ timeout: 10000 })
    await staffNav.getByRole('button', { name: 'Next' }).click()
    await staffNav.getByText('Showing 21–23 of 23').waitFor({ timeout: 10000 })

    // Public pagination (22 published) + debounced search keeping focus.
    const searchRequests = []
    await publicPage.route('**/api/v1/careers/**', async (route) => {
      const url = new URL(route.request().url())
      if (url.searchParams.has('q')) {
        searchRequests.push(url.searchParams.get('q'))
        await new Promise((resolve) => setTimeout(resolve, 220))
      }
      await route.continue()
    })
    await publicPage.goto(`${WEB_URL}/${boardHash}`, { waitUntil: 'networkidle' })
    const pubNav = publicPage.getByRole('navigation', { name: 'Openings pagination' })
    await pubNav.getByText('Showing 1–20 of 22').waitFor({ timeout: 10000 })
    await pubNav.getByRole('button', { name: 'Next' }).click()
    await pubNav.getByText('Showing 21–22 of 22').waitFor({ timeout: 10000 })

    // Public search keeps focus during slow debounced filtering.
    const searchInput = publicPage.getByLabel('Search open roles')
    const searchResponsePromise = publicPage.waitForResponse((res) => {
      try {
        const url = new URL(res.url())
        return url.pathname.includes('/api/v1/careers/') && url.searchParams.get('q') === 'Platform'
      } catch {
        return false
      }
    })
    await searchInput.click()
    await searchInput.pressSequentially('Platform', { delay: 30 })
    assert.equal(await searchInput.evaluate((el) => document.activeElement === el), true, 'search input must keep focus while typing')
    await publicPage.waitForTimeout(320)
    assert.equal(await searchInput.evaluate((el) => document.activeElement === el), true, 'search input must keep focus while request is in flight')
    const searchRes = await searchResponsePromise
    assert.equal(searchRes.status(), 200, 'debounced search request must succeed')
    await pubNav.getByText('Showing 1–1 of 1').waitFor({ timeout: 10000 })
    await publicPage.getByRole('heading', { name: 'Platform Engineer' }).waitFor({ timeout: 10000 })
    assert.equal(await searchInput.evaluate((el) => document.activeElement === el), true, 'search input must stay focused after results load')
    assert.ok(searchRequests.length >= 1 && searchRequests.length <= 2, `expected debounced search requests (1-2), got ${searchRequests.length}: ${JSON.stringify(searchRequests)}`)
    assert.equal(searchRequests[searchRequests.length - 1], 'Platform')
    await publicPage.unroute('**/api/v1/careers/**')

    // --- Demoted HR loses cached internal data immediately on 403 and membership refreshes ---
    const members = await apiJson(`/api/v1/organizations/${heliosOrg.id}/members`, { token: ownerToken })
    const hrMember = members.find((m) => m.email.toLowerCase() === hrEmail.toLowerCase())
    assert.ok(hrMember, 'expected HR membership')
    const latestConflict = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${conflictDraft.id}`, { token: ownerToken })
    const conflictSal = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${conflictDraft.id}`, {
      token: ownerToken,
      method: 'PATCH',
      body: { expected_revision: latestConflict.revision, salary_min: 140000, salary_max: 185000, salary_currency: 'USD' },
    })
    const conflictSub = await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${conflictDraft.id}/submit`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: conflictSal.revision },
    })
    await apiJson(`/api/v1/organizations/${heliosOrg.id}/jobs/${conflictDraft.id}/request-changes`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: conflictSub.revision, note: 'SECRET_DEMOTION_NOTE_INTERNAL' },
    })
    await hrPage.getByLabel('Search requisitions').fill('Conflict Draft Role')
    await hrPage.getByText('SECRET_DEMOTION_NOTE_INTERNAL').waitFor({ timeout: 10000 })
    await hrPage.getByText('185,000').waitFor({ timeout: 10000 })

    // Hold one pre-demotion 200 OK list response AND pause GET /api/v1/organizations so
    // RecruitmentContent stays mounted when the stale list response resolves after 403.
    let releaseStaleList = () => {}
    let staleListFetched = () => {}
    const staleListFetchedPromise = new Promise((resolve) => {
      staleListFetched = resolve
    })
    const staleListGate = new Promise((resolve) => {
      releaseStaleList = resolve
    })
    let heldStaleList = false

    let releaseOrgsRefresh = () => {}
    const orgsRefreshGate = new Promise((resolve) => {
      releaseOrgsRefresh = resolve
    })

    const jobsListUrlMatch = (url) =>
      url.pathname === `/api/v1/organizations/${heliosOrg.id}/jobs`
    const orgsUrlMatch = (url) => url.pathname === '/api/v1/organizations'

    await hrPage.route('**/api/v1/organizations**', async (route) => {
      const req = route.request()
      const url = new URL(req.url())
      if (req.method() === 'GET' && jobsListUrlMatch(url) && !heldStaleList) {
        heldStaleList = true
        const resp = await route.fetch()
        assert.equal(resp.status(), 200, 'pre-demotion list response should be 200 OK')
        staleListFetched()
        await staleListGate
        await route.fulfill({ response: resp })
        return
      }
      if (req.method() === 'GET' && orgsUrlMatch(url)) {
        await orgsRefreshGate
        await route.continue()
        return
      }
      await route.continue()
    })

    await hrPage.getByRole('button', { name: /Refresh/i }).click()
    await staleListFetchedPromise

    await apiJson(`/api/v1/organizations/${heliosOrg.id}/members/${hrMember.id}`, {
      token: ownerToken,
      method: 'PATCH',
      body: { role: 'employee' },
    })

    // Trigger a real 403 via card action while the pre-demotion 200 OK list request is still in flight.
    await hrPage.getByRole('article', { name: 'Conflict Draft Role' }).getByRole('button', { name: 'Submit for approval' }).click()
    await hrPage.getByText('Access unavailable').waitFor({ timeout: 10000 })
    const hrBodyOnAuthLost = await hrPage.locator('body').innerText()
    assert.equal(hrBodyOnAuthLost.includes('SECRET_DEMOTION_NOTE_INTERNAL'), false, 'access denial must clear internal review notes immediately')
    assert.equal(hrBodyOnAuthLost.includes('185,000'), false, 'access denial must clear salary data immediately')
    assert.equal(hrBodyOnAuthLost.includes('Conflict Draft Role'), false, 'access denial must clear cached job titles immediately')

    // Release the late 200 OK list response while RecruitmentContent is still mounted.
    releaseStaleList()
    await hrPage.waitForTimeout(300)
    await hrPage.getByText('Access unavailable').waitFor({ timeout: 5000 })
    const hrBodyAfterLate200 = await hrPage.locator('body').innerText()
    assert.equal(hrBodyAfterLate200.includes('SECRET_DEMOTION_NOTE_INTERNAL'), false, 'late 200 list response must not restore internal review notes')
    assert.equal(hrBodyAfterLate200.includes('185,000'), false, 'late 200 list response must not restore salary data')
    assert.equal(hrBodyAfterLate200.includes('Conflict Draft Role'), false, 'late 200 list response must not restore cached job titles')

    // Now allow org membership refresh to finish -> transitions to Staff access required.
    releaseOrgsRefresh()
    await hrPage.getByText('Staff access required').waitFor({ timeout: 10000 })
    const hrBodyAfterDemote = await hrPage.locator('body').innerText()
    assert.equal(hrBodyAfterDemote.includes('SECRET_DEMOTION_NOTE_INTERNAL'), false, 'demoted HR must not retain internal review notes')
    assert.equal(hrBodyAfterDemote.includes('185,000'), false, 'demoted HR must not retain salary data')
    assert.equal(hrBodyAfterDemote.includes('Conflict Draft Role'), false, 'demoted HR must not retain cached job titles')
    await hrPage.unroute('**/api/v1/organizations**')

    // Beta org public board is isolated & empty
    const betaHash = betaBoardUrl.slice(betaBoardUrl.indexOf('#'))
    await publicPage.goto(`${WEB_URL}/${betaHash}`, { waitUntil: 'networkidle' })
    await publicPage.getByRole('heading', { name: /Open roles at Beta Careers E2E/i }).waitFor()
    await publicPage.getByText('No published openings right now').waitFor()

    // Owner closes Platform Engineer -> public detail returns Opening not available
    await ownerPage.getByLabel('Search requisitions').fill('Platform Engineer')
    await ownerCard.waitFor({ timeout: 10000 })
    await ownerCard.getByRole('button', { name: 'Close opening' }).click()
    await ownerPage.getByText('Closed "Platform Engineer" and removed it from the public careers board.').waitFor()
    await publicPage.goto(`${WEB_URL}/${liveHref}`, { waitUntil: 'networkidle' })
    await publicPage.getByRole('heading', { name: 'Opening not available' }).waitFor()

    // Hash route compatibility: reset-password link works both via hashchange and cold load
    await publicPage.goto(`${WEB_URL}/#reset-password=validresettoken123456`, { waitUntil: 'networkidle' })
    await publicPage.getByRole('heading', { name: 'Choose a new password.' }).waitFor({ timeout: 10000 })
    assert.equal(publicPage.url().includes('reset-password'), false, 'reset token must still be stripped')

    const coldResetCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
    const coldResetPage = await coldResetCtx.newPage()
    coldResetPage.on('pageerror', (err) => errors.push(`coldReset pageerror: ${err.message}`))
    await coldResetPage.goto(`${WEB_URL}/#reset-password=coldresettoken123456`, { waitUntil: 'networkidle' })
    await coldResetPage.getByRole('heading', { name: 'Choose a new password.' }).waitFor({ timeout: 10000 })
    assert.equal(coldResetPage.url().includes('reset-password'), false, 'cold reset token must be stripped')
    await coldResetCtx.close()

    assert.equal(errors.length, 0, `unexpected pageerrors: ${errors.join('; ')}`)
    console.log('E2E_JOBS_PASS')
  } finally {
    await browser.close()
  }
}

run().catch((err) => {
  console.error('E2E_JOBS_FAIL:', err)
  process.exit(1)
})
