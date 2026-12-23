import { createRequire } from 'node:module'
import assert from 'node:assert/strict'

const require = createRequire(import.meta.url)
const pwModule = process.env.PLAYWRIGHT_CORE_PATH || 'playwright-core'
const { chromium } = require(pwModule)

const WEB_URL = (process.env.E2E_WEB_URL || 'http://127.0.0.1:4174').replace(/\/$/, '')
const API_URL = (process.env.E2E_API_URL || 'http://127.0.0.1:8012').replace(/\/$/, '')
const CHROMIUM_PATH = process.env.CHROMIUM_PATH || undefined

async function apiJson(path, { token, method = 'GET', body, expectStatus } = {}) {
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
  if (expectStatus !== undefined) {
    assert.equal(res.status, expectStatus, `API ${method} ${path} returned ${res.status}: ${text}`)
    return json
  }
  if (!res.ok) {
    throw new Error(`API ${method} ${path} failed (${res.status}): ${text}`)
  }
  return json
}

async function registerAndOnboard(page, { name, email, password, skills, experience, location = 'Bengaluru' }) {
  await page.goto(WEB_URL, { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.locator('input[name="name"]').fill(name)
  await page.locator('input[name="email"]').fill(email)
  await page.locator('input[name="password"]').fill(password)
  await page.getByRole('button', { name: /Create your account/i }).click()
  await page.getByRole('button', { name: /Save and open dashboard/i }).waitFor({ timeout: 15000 })
  await page.locator('input[name="skills"]').fill(skills)
  await page.locator('input[name="experience"]').fill(String(experience))
  await page.locator('input[name="location"]').fill(location)
  await page.getByRole('button', { name: /Save and open dashboard/i }).click()
  await page.locator('aside').waitFor({ timeout: 15000 })
}

async function createOrgApi(token, name) {
  return apiJson('/api/v1/organizations', { token, method: 'POST', body: { name, industry: 'Software' } })
}

async function inviteAndAcceptApi(ownerToken, orgId, email, name, role) {
  const plan = await apiJson(`/api/v1/organizations/${orgId}/ai/actions/plan`, {
    token: ownerToken,
    method: 'POST',
    body: { instruction: `Invite ${email} as ${role}` },
  })
  const conf = await apiJson(`/api/v1/organizations/${orgId}/ai/actions/${plan.id}/confirm`, {
    token: ownerToken,
    method: 'POST',
    body: { idempotency_key: `e2e-${Date.now()}-${Math.random()}` },
  })
  await apiJson('/api/v1/auth/register', {
    method: 'POST',
    body: { email, full_name: name, password: 'StrongPass123!', role: 'candidate' },
  })
  const login = await apiJson('/api/v1/auth/login', {
    method: 'POST',
    body: { email, password: 'StrongPass123!' },
  })
  const token = login.access_token
  await apiJson('/api/v1/candidates/profile', {
    token,
    method: 'POST',
    body: { skills: ['Recruiting'], experience_years: 4, location: 'Remote' },
  })
  await apiJson('/api/v1/invitations/accept', {
    token,
    method: 'POST',
    body: { token: conf.invite_code },
  })
  return token
}

export { chromium, WEB_URL, CHROMIUM_PATH, apiJson, registerAndOnboard, createOrgApi, inviteAndAcceptApi }
