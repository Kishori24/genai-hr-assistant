import assert from "node:assert/strict";
import {
  chromium,
  WEB_URL,
  CHROMIUM_PATH,
  apiJson,
  createOrgApi,
  inviteAndAcceptApi,
} from "./fixtures.mjs";

const browser = await chromium.launch({
  headless: true,
  executablePath: CHROMIUM_PATH,
});
const suffix = Date.now();
const password = "StrongPass123!";
const email = "owner" + suffix + "@example.com";
const employee = "worker" + suffix + "@example.com";
const errors = [];
async function login(address) {
  const page = await browser.newPage();
  page.setDefaultTimeout(12000);
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(WEB_URL);
  await page.locator("[name=email]").fill(address);
  await page.locator("[name=password]").fill(password);
  await page.getByRole("button", { name: /Sign in to workspace/i }).click();
  await page.locator("#org-switcher-select").waitFor();
  return page;
}
const button = (page, name) => page.getByRole("button", { name, exact: true });
try {
  await apiJson("/api/v1/auth/register", {
    method: "POST",
    body: { email, password, full_name: "Owner Test" },
  });
  const { access_token: token } = await apiJson("/api/v1/auth/login", {
    method: "POST",
    body: { email, password },
  });
  await apiJson("/api/v1/candidates/profile", {
    method: "POST",
    token,
    body: { skills: ["QA"], experience_years: 3 },
  });
  const org = await createOrgApi(token, "Leave " + suffix);
  await inviteAndAcceptApi(token, org.id, employee, "Worker Test", "employee");
  const owner = await login(email);
  const worker = await login(employee);
  const next = new Date(Date.now() + 7 * 86400000);
  while (next.getUTCDay() !== 1) next.setUTCDate(next.getUTCDate() + 1);
  const year = String(next.getUTCFullYear());
  await button(owner.locator("aside"), "Leave").click();
  await owner.getByLabel("Leave year").selectOption(year);
  await owner.getByLabel("Paid days per employee").fill("15");
  await button(owner, "Save policy").click();
  await owner.getByText(/Leave policy saved/).waitFor();
  await button(worker.locator("aside"), "AI Assistant").click();
  await worker
    .getByPlaceholder("Message Orgix…")
    .fill("I need leave " + next.toISOString().slice(0, 10));
  await button(worker, "Send").click();
  await worker
    .locator(".leave-preview")
    .getByText(/1 paid working day/)
    .waitFor();
  await button(worker, "Submit for approval").click();
  await worker.getByText("pending", { exact: true }).waitFor();
  await button(owner, "Refresh leave").click();
  await button(owner, "Approve").click();
  await button(owner, "Confirm approve").click();
  await owner.getByText("Request updated.").waitFor();
  await button(worker, "Refresh leave").click();
  await worker
    .locator(".leave-entry")
    .getByText("approved", { exact: true })
    .waitFor();
  await worker.setViewportSize({ width: 390, height: 844 });
  await worker
    .locator(".leave-metrics")
    .getByText("14", { exact: true })
    .waitFor();
  assert.ok(
    await worker.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  );
  await button(worker.locator(".leave-entry"), "Cancel").click();
  await button(worker, "Confirm cancel").click();
  await worker.getByText("cancelled", { exact: true }).waitFor();
  assert.deepEqual(errors, []);
  console.log("E2E_LEAVE_PASS");
  await worker.setViewportSize({ width: 1280, height: 800 });
  await button(worker.locator("aside"), "Attendance").click();
  await button(worker, "Clock in").click();
  await button(worker, "Clock out").click();
  await button(worker, "Correct times").click();
  const earlier = new Date(Date.now() - 3600000);
  await worker
    .getByLabel("Corrected start")
    .fill(
      new Date(earlier.getTime() - earlier.getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 16),
    );
  await worker.getByLabel("Reason").fill("Started before clocking in");
  await button(worker, "Request correction").click();
  await worker.getByText("Correction sent for review.").waitFor();
  await button(owner.locator("aside"), "Attendance").click();
  await owner.getByText(/Started before clocking in/).waitFor();
  await owner.getByLabel("Review note").fill("Checked against shift");
  await button(owner, "Approve time").click();
  await owner.getByText("Review saved.").waitFor();
  await button(worker, "Refresh attendance").click();
  await worker.getByText(/Checked against shift/).waitFor();
  await worker.setViewportSize({ width: 390, height: 844 });
  assert.ok(
    await worker.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  );
  assert.deepEqual(errors, []);
  console.log("E2E_ATTENDANCE_PASS");
  await button(owner, "Schedule shift").click();
  await owner
    .locator('select[name="employee"]')
    .selectOption({ label: "Worker Test" });
  const iso = next.toISOString().slice(0, 10);
  await owner.getByLabel("Shift start").fill(iso + "T10:00");
  await owner.getByLabel("Shift end").fill(iso + "T16:00");
  await button(owner, "Save shift").click();
  await button(owner, "Cancel shift").waitFor();
  await button(worker, "Refresh shifts").click();
  await worker.locator(".leave-entry").getByText("Worker Test").waitFor();
  assert.equal(await button(worker, "Cancel shift").count(), 0);
  owner.once("dialog", (dialog) => dialog.accept());
  await button(owner, "Cancel shift").click();
  await owner.getByText("Cancelled", { exact: true }).waitFor();
  await button(worker, "Refresh shifts").click();
  await worker.getByText("Cancelled", { exact: true }).waitFor();
  console.log("E2E_SHIFTS_PASS");
  await worker.setViewportSize({ width: 1280, height: 800 });
  await button(owner.locator("aside"), "HR Helpdesk").click();
  await owner.getByLabel("Policy title").fill("Travel");
  await owner.getByLabel("Policy text").fill("Keep taxi receipts.");
  owner.once("dialog", (dialog) => dialog.accept());
  await button(owner, "Publish policy").click();
  await owner.getByText("Policy published.").waitFor();
  await button(worker.locator("aside"), "AI Assistant").click();
  await worker
    .getByPlaceholder("Message Orgix…")
    .fill("What is our taxi policy?");
  await button(worker, "Send").click();
  await worker
    .locator("blockquote")
    .getByText("Travel · Version 1 · Line 1")
    .waitFor();
  await button(worker, "Send question to staff").click();
  await worker.getByText("Question sent to staff.").waitFor();
  await button(owner, "Notifications").click();
  await owner
    .getByRole("button", { name: /HR Helpdesk · 1 awaiting review/ })
    .click();
  await owner.getByLabel("Reply to Worker Test").fill("Ask the travel team.");
  await button(owner, "Send reply").click();
  await owner.getByText("Reply sent.").waitFor();
  await button(worker, "Notifications").click();
  await worker.getByRole("button", { name: /HR question answered/ }).click();
  await worker.getByText("Ask the travel team.").waitFor();
  assert.deepEqual(errors, []);
  console.log("E2E_HELPDESK_PASS");
  await button(owner.locator("aside"), "Employees").click();
  await button(owner, "Organization chart").click();
  await button(owner, "Change manager for Worker Test").click();
  await owner
    .getByLabel("Manager for Worker Test", { exact: true })
    .selectOption({ label: "Owner Test · Founder / Owner" });
  await button(owner, "Save reporting line").click();
  await button(owner, "Direct reports of Owner Test").waitFor();
  await button(worker.locator("aside"), "Employees").click();
  await button(worker, "Organization chart").click();
  await button(worker, "Direct reports of Owner Test").click();
  assert.equal(
    await worker.locator(".tree-scroll").getByText("Worker Test").count(),
    0,
  );
  assert.equal(
    await worker.locator(".tree-scroll").getByText("Change manager").count(),
    0,
  );
  assert.deepEqual(errors, []);
  console.log("E2E_REPORTING_PASS");
} finally {
  await browser.close();
}
