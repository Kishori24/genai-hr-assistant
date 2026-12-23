// Targeted local Playwright E2E test for Orgix Phase 2 slice 2:
// Candidate Applications, Logged-Out Return, Explicit Consent Preview,
// My Applications, Staff Review Queue (Applied -> Screening -> Shortlist Review),
// Duplicate/Closed Job Protection, and Permissions/Tenant Isolation.
import assert from 'node:assert/strict'
import { chromium, WEB_URL, CHROMIUM_PATH, apiJson, registerAndOnboard, createOrgApi, inviteAndAcceptApi } from './fixtures.mjs'

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: CHROMIUM_PATH })
  const errors = []
  const suffix = Date.now().toString(36)

  try {
    // --- Seed Org A, Org B, HR, Employee, and published opening via API ---
    const ownerEmail = `owner.app.${suffix}@example.com`
    await apiJson('/api/v1/auth/register', {
      method: 'POST',
      body: { email: ownerEmail, full_name: 'Olivia Owner', password: 'StrongPass123!' },
    })
    const ownerLogin = await apiJson('/api/v1/auth/login', {
      method: 'POST',
      body: { email: ownerEmail, password: 'StrongPass123!' },
    })
    const ownerToken = ownerLogin.access_token
    await apiJson('/api/v1/candidates/profile', {
      token: ownerToken,
      method: 'POST',
      body: { skills: ['Leadership'], experience_years: 9 },
    })

    const orgA = await createOrgApi(ownerToken, `Helios Apply ${suffix}`)
    const orgB = await createOrgApi(ownerToken, `Beta Apply ${suffix}`)

    const hrEmail = `hr.app.${suffix}@example.com`
    const hrToken = await inviteAndAcceptApi(ownerToken, orgA.id, hrEmail, 'Hannah HR', 'hr')
    const empEmail = `emp.app.${suffix}@example.com`
    const empToken = await inviteAndAcceptApi(ownerToken, orgA.id, empEmail, 'Eli Employee', 'employee')

    const draft = await apiJson(`/api/v1/organizations/${orgA.id}/jobs`, {
      token: hrToken,
      method: 'POST',
      body: {
        title: 'Fullstack Product Engineer',
        department: 'Engineering',
        location: 'Hybrid - Bengaluru',
        headcount: 2,
        employment_type: 'full_time',
        experience_level: 'mid',
        skills: ['TypeScript', 'React', 'FastAPI'],
        description: 'Build thoughtful HR workflows and candidate experiences across Orgix.',
      },
    })
    const sub = await apiJson(`/api/v1/organizations/${orgA.id}/jobs/${draft.id}/submit`, {
      token: hrToken,
      method: 'POST',
      body: { expected_revision: draft.revision },
    })
    const appJob = await apiJson(`/api/v1/organizations/${orgA.id}/jobs/${draft.id}/approve`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: sub.revision },
    })
    const pubJob = await apiJson(`/api/v1/organizations/${orgA.id}/jobs/${draft.id}/publish`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: appJob.revision },
    })
    const jobHash = `#careers/${orgA.slug}/${pubJob.slug}`

    // --- 1. Logged-out candidate visits published opening, registers & onboards -> returns directly ---
    const candCtx = await browser.newContext({ viewport: { width: 390, height: 844 } })
    const candPage = await candCtx.newPage()
    candPage.on('pageerror', (err) => errors.push(`cand pageerror: ${err.message}`))

    await candPage.goto(`${WEB_URL}/${jobHash}`, { waitUntil: 'networkidle' })
    await candPage.getByRole('heading', { name: 'Fullstack Product Engineer' }).waitFor()
    await candPage.getByRole('button', { name: 'Create account to apply' }).click()

    await candPage.getByText(/return to this job opening/i).waitFor()
    const candEmail = `cand1.${suffix}@example.com`
    await candPage.locator('input[name="name"]').fill('Priya Candidate')
    await candPage.locator('input[name="email"]').fill(candEmail)
    await candPage.locator('input[name="password"]').fill('StrongPass123!')
    await candPage.getByRole('button', { name: /Create your account/i }).click()

    await candPage.getByRole('button', { name: /Save and return to opening/i }).waitFor({ timeout: 15000 })
    await candPage.locator('input[name="skills"]').fill('TypeScript, React, Python')
    await candPage.locator('input[name="experience"]').fill('4')
    await candPage.locator('input[name="phone"]').fill('+91-9999900001')
    await candPage.locator('input[name="location"]').fill('Bengaluru, India')
    await candPage.locator('textarea[name="bio"]').fill('PRIVATE_CAND_BIO_DO_NOT_SHARE')
    await candPage.getByRole('button', { name: /Save and return to opening/i }).click()

    // Automatically returned to the exact published job detail page with preview/consent card
    await candPage.getByRole('heading', { name: 'Apply for this role' }).waitFor({ timeout: 15000 })
    assert.ok(candPage.url().includes(jobHash), `expected return to ${jobHash}, got ${candPage.url()}`)

    const previewText = await candPage.locator('.app-card').innerText()
    assert.ok(previewText.includes('Priya Candidate'))
    assert.ok(previewText.includes(candEmail))
    assert.ok(previewText.includes('TypeScript, React, Python'))
    await candPage.getByRole('heading', { name: /Kept private \(never shared\)/i }).waitFor()
    assert.equal(previewText.includes('+91-9999900001'), false, 'private phone must never appear in shared preview')
    assert.equal(previewText.includes('PRIVATE_CAND_BIO_DO_NOT_SHARE'), false, 'private bio must never appear in shared preview')

    // Submit disabled until consent checkbox is checked
    const submitBtn = candPage.getByRole('button', { name: 'Submit application' })
    assert.equal(await submitBtn.isDisabled(), true, 'submit must stay disabled until consent checked')
    await candPage.locator('textarea[name="cover_note"]').fill('Excited to build reliable Orgix tools.')
    const consent = candPage.locator('.app-consent-check input[type="checkbox"]')
    await consent.check()
    assert.equal(await submitBtn.isDisabled(), false)
    // A profile update in another session invalidates the checked preview.
    const candToken = await candPage.evaluate(() => localStorage.getItem('hr_token'))
    const opening = `/api/v1/careers/${orgA.slug}/jobs/${pubJob.slug}`
    await apiJson('/api/v1/candidates/profile/me', {
      token: candToken, method: 'PUT', body: { location: 'Updated location' },
    })
    await submitBtn.click()
    await candPage.getByText('Updated location', { exact: true }).waitFor()
    await candPage.getByText(/review the updated information and consent again/i).waitFor()
    assert.equal(await consent.isChecked(), false)
    assert.equal(await submitBtn.isDisabled(), true)
    assert.equal((await apiJson('/api/v1/applications/me', { token: candToken })).total, 0)
    await consent.check()
    await submitBtn.click()

    await candPage.getByRole('heading', { name: 'Application submitted' }).waitFor({ timeout: 15000 })

    // Duplicate prevention on reload and via API
    await candPage.reload({ waitUntil: 'networkidle' })
    await candPage.getByText('You have already applied for').waitFor({ timeout: 15000 })
    const { preview_token, consent_version } = await apiJson(`${opening}/apply-preview`, { token: candToken })
    await apiJson(`${opening}/applications`, {
      token: candToken,
      method: 'POST',
      body: { consent_accepted: true, preview_token, consent_version },
      expectStatus: 409,
    })

    // Candidate views My Applications
    await candPage.getByRole('button', { name: 'View My applications' }).click()
    await candPage.getByRole('heading', { name: 'My Applications', exact: true }).waitFor({ timeout: 15000 })
    const myCard = candPage.getByRole('article', { name: 'Fullstack Product Engineer' })
    await myCard.waitFor()
    await myCard.getByText('Applied', { exact: true }).waitFor()
    assert.ok((await myCard.innerText()).includes('Excited to build reliable Orgix tools.'))

    // --- 2. Staff HR & Owner review queue: Applied -> Screening -> Shortlist Review ---
    const hrCtx = await browser.newContext({ viewport: { width: 1280, height: 860 } })
    const hrPage = await hrCtx.newPage()
    hrPage.on('pageerror', (err) => errors.push(`hr pageerror: ${err.message}`))
    await hrPage.goto(WEB_URL, { waitUntil: 'networkidle' })
    await hrPage.locator('input[name="email"]').fill(hrEmail)
    await hrPage.locator('input[name="password"]').fill('StrongPass123!')
    await hrPage.getByRole('button', { name: /Sign in to workspace/i }).click()
    await hrPage.locator('aside').waitFor({ timeout: 15000 })

    await hrPage.locator('aside').getByRole('button', { name: 'Recruitment' }).click()
    await hrPage.getByRole('tab', { name: 'Applications' }).click()
    const staffCard = hrPage.getByRole('article', { name: 'Priya Candidate application' })
    await staffCard.waitFor({ timeout: 15000 })
    const staffText = await staffCard.innerText()
    assert.ok(staffText.includes('TypeScript'))
    assert.ok(staffText.includes('Excited to build reliable Orgix tools.'))
    assert.equal(staffText.includes('+91-9999900001'), false, 'staff must NEVER see private phone')
    assert.equal(staffText.includes('PRIVATE_CAND_BIO_DO_NOT_SHARE'), false, 'staff must NEVER see private bio')
    assert.equal(await staffCard.getByRole('button', { name: /hire|reject/i }).count(), 0, 'no hire/reject buttons allowed')

    await staffCard.getByRole('button', { name: 'Move to Screening' }).click()
    await hrPage.getByText('Moved Priya Candidate to Screening.').waitFor({ timeout: 15000 })

    // Owner moves Screening -> Shortlist Review and verifies Org B isolation
    const ownerCtx = await browser.newContext({ viewport: { width: 1280, height: 860 } })
    const ownerPage = await ownerCtx.newPage()
    ownerPage.on('pageerror', (err) => errors.push(`owner pageerror: ${err.message}`))
    await ownerPage.goto(WEB_URL, { waitUntil: 'networkidle' })
    await ownerPage.locator('input[name="email"]').fill(ownerEmail)
    await ownerPage.locator('input[name="password"]').fill('StrongPass123!')
    await ownerPage.getByRole('button', { name: /Sign in to workspace/i }).click()
    await ownerPage.locator('aside').waitFor({ timeout: 15000 })
    await ownerPage.locator('#org-switcher-select').selectOption({ label: orgA.name })
    await ownerPage.locator('aside').getByRole('button', { name: 'Recruitment' }).click()
    await ownerPage.getByRole('tab', { name: 'Applications' }).click()
    const ownerAppCard = ownerPage.getByRole('article', { name: 'Priya Candidate application' })
    await ownerAppCard.waitFor({ timeout: 15000 })
    await ownerAppCard.getByRole('button', { name: 'Move to Shortlist Review' }).click()
    await ownerPage.getByText('Moved Priya Candidate to Shortlist review.').waitFor({ timeout: 15000 })
    await ownerAppCard.getByText('Shortlist review reached').waitFor()

    // Exercise the hiring calendar through both staff and applicant views.
    const panel = ownerAppCard.getByRole('region', { name: 'Hiring interviews' })
    await panel.getByRole('button', { name: 'Manage interviews' }).click()
    await panel.getByRole('button', { name: 'Schedule interview' }).click()
    const start = new Date(Date.now() + 86400000)
    await panel.locator('[name=start]').fill(new Date(start.getTime() - start.getTimezoneOffset() * 60000).toISOString().slice(0, 16))
    await panel.locator('[name=interviewer]').selectOption({ index: 1 })
    await panel.locator('[name=meeting]').fill('Studio 12')
    await panel.getByRole('button', { name: 'Confirm schedule' }).click()
    await panel.getByText('Studio 12').waitFor({ timeout: 10000 })
    await candPage.getByRole('button', { name: 'Refresh', exact:true }).click()
    await myCard.getByText('Studio 12').waitFor({ timeout: 10000 })
    assert.equal(await myCard.getByText(/scorecard|interviewer/i).count(), 0)
    if (await panel.getByRole('button', { name: 'Manage interviews' }).count())
      await panel.getByRole('button', { name: 'Manage interviews' }).click()
    await panel.getByRole('button', { name: 'Reschedule' }).click()
    await panel.locator('[name=meeting]').fill('Studio 14')
    await panel.getByRole('button', { name: 'Save changes' }).click()
    await panel.getByText('Studio 14').waitFor({ timeout: 10000 })
    if (await panel.getByRole('button', { name: 'Manage interviews' }).count())
      await panel.getByRole('button', { name: 'Manage interviews' }).click()
    await panel.getByRole('button', { name: 'Cancel interview' }).click()
    await panel.getByRole('button', { name: 'Confirm cancellation' }).click()
    await panel.getByText('Cancelled', { exact: true }).waitFor({ timeout: 10000 })

    // Optional real-clock check. Neither the browser nor the API clock is mocked.
    if (process.env.E2E_LIVE_SCORECARD === '1') {
      await panel.getByRole('button', { name: 'Schedule interview' }).click()
      const slot = new Date(Math.ceil((Date.now() + 15000) / 60000) * 60000)
      await panel.locator('[name=start]').fill(new Date(slot.getTime() - slot.getTimezoneOffset() * 60000).toISOString().slice(0, 16))
      const assigned = panel.locator('[name=interviewer]')
      const ownerId = await assigned.locator('option').filter({ hasText: 'Olivia Owner' }).getAttribute('value')
      await assigned.selectOption(ownerId)
      await panel.locator('[name=meeting]').fill('Room 22')
      await panel.getByRole('button', { name: 'Confirm schedule' }).click()
      await panel.getByText('Room 22').waitFor()
      await panel.getByRole('button', { name: 'Fill scorecard' }).click({ timeout: 90000 })
      for (const key of ['role_skills', 'problem_solving', 'communication']) {
        await panel.locator('[name=' + key + ']').selectOption('3')
        await panel.locator('[name=' + key + '_evidence]').fill('Internal evidence for ' + key)
      }
      await panel.getByRole('button', { name: 'Submit scorecard and complete' }).click()
      await panel.getByText('View scorecard').click()
      await panel.getByText(/Internal evidence for role_skills/).waitFor()
      await candPage.getByRole('button', { name: 'Refresh', exact:true }).click()
      await myCard.getByText('Completed', { exact: true }).waitFor()
      assert.equal(await myCard.getByText(/Internal evidence|scorecard/i).count(), 0)
    }

    if (process.env.E2E_LIVE_SCORECARD === '1') {
      const click = (card, name) => card.getByRole('button', {name, exact:true}).click()
      await hrPage.reload()
      await hrPage.locator('aside').getByRole('button', {name:'Recruitment'}).click()
      await hrPage.getByRole('tab',{name:'Applications'}).click()
      await click(staffCard,'Review employment offer')
      await staffCard.locator('[name=terms]').fill('Synthetic terms for the engineering role.')
      const future = d=>new Date(Date.now()+d*86400000).toISOString().slice(0,10)
      await staffCard.locator('[name=respond_by]').fill(future(5))
      await staffCard.locator('[name=starts_on]').fill(future(20))
      hrPage.once('dialog',d=>d.accept())
      await click(staffCard,'Submit offer for review')
      await staffCard.getByText(/Awaiting independent/).waitFor()
      await click(myCard,'Check offer')
      await myCard.getByText(/No offer available/).waitFor()
      await click(ownerAppCard,'Review employment offer')
      ownerPage.once('dialog',d=>d.accept())
      await click(ownerAppCard,'Issue offer')
      await ownerAppCard.getByText(/Offer .* issued/).waitFor()
      await click(myCard,'Refresh offer')
      await myCard.getByText(/Synthetic terms/).waitFor()
      candPage.once('dialog',d=>d.accept())
      await click(myCard,'Accept offer')
      await myCard.getByText(/Offer .* accepted/).waitFor()
      await click(staffCard,'Refresh offer')
      await staffCard.getByText(/Offer .* accepted/).waitFor()
      const actions = '/api/v1/organizations/'+orgA.id+'/ai/actions'
      const plan = await apiJson(actions+'/plan',{method:'POST',token:ownerToken,body:{instruction:'Invite '+candEmail+' as employee'}})
      const confirmed = await apiJson(actions+'/'+plan.id+'/confirm',{method:'POST',token:ownerToken,body:{idempotency_key:'offer-'+suffix}})
      await apiJson('/api/v1/invitations/accept',{method:'POST',token:candToken,body:{token:confirmed.invite_code}})
      await click(staffCard,'Refresh offer')
      hrPage.once('dialog',d=>d.accept())
      await click(staffCard,'Create onboarding checklist')
      await staffCard.getByText(/Open onboarding .* active/).waitFor()
      const onboarding = await apiJson('/api/v1/organizations/'+orgA.id+'/onboarding',{token:candToken})
      assert.equal(onboarding.items.length,1)
      assert.equal(onboarding.items[0].start_date,future(20))
      console.log("E2E_OFFERS_ONBOARDING_PASS")
    }
    // Switch to Org B -> must show 0 applications
    await ownerPage.locator('#org-switcher-select').selectOption({ label: orgB.name })
    await ownerPage.getByRole('tab', { name: 'Applications' }).click()
    await ownerPage.getByText('No applications yet').waitFor({ timeout: 15000 })

    // Candidate refreshes My Applications -> sees Shortlist review
    await candPage.getByRole('button', { name: 'Refresh', exact:true }).click()
    await myCard.getByText('Shortlist review').waitFor({ timeout: 15000 })
    await myCard.getByText('Cancelled', { exact: true }).waitFor({ timeout: 10000 })

    // --- 3. Permissions: Employee denied staff applications queue (UI & API) ---
    await apiJson(`/api/v1/organizations/${orgA.id}/applications`, { token: empToken, expectStatus: 403 })
    const empCtx = await browser.newContext({ viewport: { width: 1280, height: 860 } })
    const empPage = await empCtx.newPage()
    empPage.on('pageerror', (err) => errors.push(`emp pageerror: ${err.message}`))
    await empPage.goto(WEB_URL, { waitUntil: 'networkidle' })
    await empPage.locator('input[name="email"]').fill(empEmail)
    await empPage.locator('input[name="password"]').fill('StrongPass123!')
    await empPage.getByRole('button', { name: /Sign in to workspace/i }).click()
    await empPage.locator('aside').waitFor({ timeout: 15000 })
    await empPage.locator('aside').getByRole('button', { name: 'Recruitment' }).click()
    await empPage.getByText('Staff access required').waitFor({ timeout: 15000 })
    assert.equal(await empPage.getByRole('tab', { name: 'Applications' }).count(), 0)

    // --- 4. Logged-out Sign in return + closed job protection ---
    const lateEmail = `late.${suffix}@example.com`
    await apiJson('/api/v1/auth/register', {
      method: 'POST',
      body: { email: lateEmail, full_name: 'Late Candidate', password: 'StrongPass123!' },
    })
    const lateLogin = await apiJson('/api/v1/auth/login', {
      method: 'POST',
      body: { email: lateEmail, password: 'StrongPass123!' },
    })
    await apiJson('/api/v1/candidates/profile', {
      token: lateLogin.access_token,
      method: 'POST',
      body: { skills: ['Python'], experience_years: 3, location: 'Pune' },
    })

    const lateCtx = await browser.newContext({ viewport: { width: 390, height: 844 } })
    const latePage = await lateCtx.newPage()
    latePage.on('pageerror', (err) => errors.push(`late pageerror: ${err.message}`))
    await latePage.goto(`${WEB_URL}/${jobHash}`, { waitUntil: 'networkidle' })
    await latePage.getByRole('button', { name: 'Sign in to apply' }).click()
    await latePage.locator('input[name="email"]').fill(lateEmail)
    await latePage.locator('input[name="password"]').fill('StrongPass123!')
    await latePage.getByRole('button', { name: /Sign in to workspace/i }).click()

    await latePage.getByRole('heading', { name: 'Apply for this role' }).waitFor({ timeout: 15000 })
    assert.ok(latePage.url().includes(jobHash), `expected sign-in return to ${jobHash}, got ${latePage.url()}`)

    // Owner closes the job while Late Candidate has the preview open.
    await apiJson(`/api/v1/organizations/${orgA.id}/jobs/${pubJob.id}/close`, {
      token: ownerToken,
      method: 'POST',
      body: { expected_revision: pubJob.revision },
    })

    await latePage.locator('.app-consent-check input[type="checkbox"]').check()
    await latePage.getByRole('button', { name: 'Submit application' }).click()
    await latePage.getByRole('heading', { name: 'Applications closed' }).waitFor({ timeout: 15000 })
    await latePage.getByText(/closed and is no longer accepting applications/i).waitFor()

    assert.equal(errors.length, 0, `unexpected page errors: ${errors.join('; ')}`)
    console.log('E2E_APPLICATIONS_PASS')
  } finally {
    await browser.close()
  }
}

run().catch((err) => {
  console.error(err)
  process.exit(1)
})
