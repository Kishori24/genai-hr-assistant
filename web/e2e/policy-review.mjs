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
  const org = await createOrgApi(token, "Synthetic policy QA " + suffix);
  await inviteAndAcceptApi(token, org.id, employee, "Worker Test", "admin");
  const owner = await login(email);
  const worker = await login(employee);
  await button(owner.locator("aside"), "Assignments").click();
  await owner.getByText("New assignment", { exact: true }).click();
  await owner.getByLabel("Work type").selectOption("learning");
  await owner.getByLabel("Assigned employee").selectOption({ index: 1 });
  await owner
    .getByLabel("Due date")
    .fill(new Date(Date.now() + 86400000).toISOString().slice(0, 10));
  await owner.getByLabel("Assignment title").fill("Privacy training");
  await owner
    .getByLabel("Instructions", { exact: true })
    .fill("Provide the course completion reference.");
  await button(owner, "Assign to employee").click();
  await owner.getByText("Assignment assigned.").waitFor();
  await button(worker.locator("aside"), "Assignments").click();
  await worker
    .getByLabel("Response or evidence")
    .fill("Synthetic reference 123");
  await button(worker, "Submit response").click();
  await worker.getByText("Assignment submitted.").waitFor();
  await button(owner, "Refresh assignments").click();
  await owner.getByText("Synthetic reference 123").waitFor();
  await owner
    .getByLabel("Review note")
    .fill("Verified against training register");
  owner.once("dialog", (d) => d.accept());
  await button(owner, "Verify completion").click();
  await owner.getByText("Assignment completed.").waitFor();
  await button(owner.locator("aside"), "Organization").click();
  await button(owner, "Start setup").click();
  await owner.getByLabel("Headquarters").fill("Synthetic HQ");
  await owner.getByLabel("Countries (comma separated)").fill("India");
  await owner.getByLabel("Time zone", { exact: true }).fill("Asia/Kolkata");
  await owner.getByLabel("Currency code").fill("INR");
  await button(owner, "Next step").click();
  for (const day of ["Sun", "Mon", "Tue", "Wed", "Thu"])
    await owner.getByRole("checkbox", { name: day, exact: true }).check();
  await owner.getByLabel("Opening time").fill("09:00");
  await owner.getByLabel("Closing time").fill("18:00");
  await button(owner, "Next step").click();
  await button(owner, "Save operating settings").click();
  await owner.getByText("Operating settings saved.").waitFor();
  await owner.reload();
  await button(owner.locator("aside"), "Organization").click();
  await owner.getByText(/Synthetic HQ .* India/).waitFor();
  const recipientEmail = "recipient" + suffix + "@example.com";
  await inviteAndAcceptApi(
    token,
    org.id,
    recipientEmail,
    "Pay Recipient",
    "employee",
  );
  const recipient = await login(recipientEmail);
  await button(owner.locator("aside"), "Payroll").click();
  await owner.getByText(/New statement/).click();
  await owner
    .getByLabel("Statement recipient")
    .selectOption({ label: "Pay Recipient · " + recipientEmail });
  await owner.getByLabel("Pay period").fill("2030-04");
  await owner.getByLabel(/Base pay/).fill("100.10");
  await owner.getByLabel(/Other earnings/).fill("0.20");
  await owner.getByLabel(/Deductions/).fill("0.01");
  await button(owner, "Send for review").click();
  await owner.getByText("Sent for independent review.").waitFor();
  await button(recipient.locator("aside"), "Payroll").click();
  await recipient.getByText(/No statements available/).waitFor();
  await button(worker.locator("aside"), "Payroll").click();
  await worker.getByLabel("Decision note").fill("Verified against register");
  worker.once("dialog", (d) => d.accept());
  await button(worker, "Publish statement").click();
  await worker.getByText("Statement published.").waitFor();
  await button(recipient, "Refresh payroll").click();
  await recipient.getByText("100.29", { exact: true }).waitFor();
  await recipient.close();
  for (const page of [owner, worker])
    await button(page.locator("aside"), "HR Helpdesk").click();
  owner.once("dialog", (d) => d.accept());
  await button(owner, "Require independent review").click();
  await owner.getByText("Independent review enabled.").waitFor();
  await button(worker, "Refresh helpdesk").click();
  await button(worker, "Publish policy").waitFor({ state: "hidden" });
  await worker.getByLabel("Policy title").fill("Travel");
  await worker
    .getByLabel(/Import plain text/)
    .setInputFiles({
      name: "policy.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Keep taxi receipts."),
    });
  await worker.waitForFunction(
    () =>
      document.querySelector("textarea[name=content]")?.value ===
      "Keep taxi receipts.",
  );
  await button(worker, "Submit for review").click();
  await button(worker, "Withdraw").waitFor();
  assert.equal(await button(worker, "Approve version").count(), 0);
  await button(owner, "Refresh helpdesk").click();
  owner.once("dialog", (d) => d.accept());
  await button(owner, "Approve version").click();
  await owner.getByText("Version approved.").waitFor();
  await worker.getByLabel("Ask about company policies").fill("taxi");
  await button(worker, "Search policies").click();
  await worker.getByText(/Version 1 .* Line 1/).waitFor();
  const year = String(new Date().getUTCFullYear() + 1);
  await worker.getByLabel("Policy title").fill("Paid leave " + year);
  await worker
    .getByLabel("Policy text")
    .fill("Employees receive 18 paid leave days annually.");
  await button(worker, "Submit for review").click();
  await button(worker, "Withdraw").waitFor();
  await button(owner, "Refresh helpdesk").click();
  owner.once("dialog", (d) => d.accept());
  await button(owner, "Approve version").click();
  await owner.getByText("Version approved.").waitFor();
  await button(owner.locator("aside"), "Leave").click();
  await owner.getByLabel("Leave year").selectOption(year);
  owner.once("dialog", (d) => d.accept());
  await button(owner, "Approve 18 days from version 1").click();
  await owner.getByText(/Leave policy saved/).waitFor();
  await button(worker.locator("aside"), "Leave").click();
  await worker.getByLabel("Leave year").selectOption(year);
  const day = new Date(year + "-01-04T00:00:00Z");
  while (day.getUTCDay() !== 1) day.setUTCDate(day.getUTCDate() + 1);
  await worker.getByText(/Working week .* Mon, Tue, Wed, Thu, Sun/).waitFor();
  await worker
    .getByLabel("When do you need time off?")
    .fill("leave " + day.toISOString().slice(0, 10));
  await button(worker, "Preview request").click();
  await worker.getByText(/Source: Paid leave/).waitFor();
  await button(worker, "Submit for approval").click();
  await worker.getByText("pending", { exact: true }).waitFor();
  await button(owner.locator("aside"), "AI Assistant").click();
  await owner
    .getByPlaceholder(/Message Orgix/)
    .fill("What is our paid leave policy?");
  await button(owner, "Send").click();
  const results = owner.getByRole("region", {
    name: "Published policy results",
  });
  await results.getByText(/18 paid leave days annually/).waitFor();
  await results.getByText(/Paid leave.*Version 1.*Line 1/).waitFor();
  await button(results, "Return to chat").click();
  await button(owner, "What needs my attention today?").click();
  const review = owner.getByRole("button", {
    name: /Leave requests awaiting review/,
  });
  assert.equal(await review.locator("strong").innerText(), "1");
  await review.click();
  await owner.getByLabel("Leave year").selectOption(year);
  await button(owner, "Approve").click();
  await button(owner, "Confirm approve").click();
  await owner.getByText("Request updated.").waitFor();
  await worker.reload();
  await button(worker.locator("aside"), "Leave").click();
  await worker.getByLabel("Leave year").selectOption(year);
  await worker
    .locator(".leave-metrics")
    .getByText("17", { exact: true })
    .waitFor();
  const second = await createOrgApi(token, "Synthetic isolation " + suffix);
  await owner.reload();
  const picker = owner.locator("#org-switcher-select");
  await picker.selectOption(org.id);
  await button(owner.locator("aside"), "AI Assistant").click();
  // Prove isolation without sending synthetic data to a billable provider.
  await owner.route("**/api/v1/workspace/chat", (route) =>
    route.fulfill({ status: 503, json: { detail: "Test outage" } }),
  );
  const marker = "Synthetic private resume " + suffix;
  await owner.getByPlaceholder(/Message Orgix/).fill(marker);
  await button(owner, "Send").click();
  await owner
    .getByRole("alert")
    .filter({ hasText: /AI service unavailable/ })
    .waitFor();
  assert.equal(await owner.getByText(/Offline guide/).count(), 0);
  await picker.selectOption(second.id);
  await button(owner.locator("aside"), "History").click();
  await owner.getByText("Conversation history", { exact: true }).waitFor();
  assert.equal(await owner.getByText(marker, { exact: true }).count(), 0);
  await picker.selectOption(org.id);
  await owner.getByText(marker, { exact: true }).first().waitFor();
  assert.deepEqual(errors, []);
  console.log("POLICY_REVIEW_PASS");
} finally {
  await browser.close();
}
