import assert from "node:assert/strict";
import {
  chromium,
  CHROMIUM_PATH,
  WEB_URL,
  apiJson,
  createOrgApi,
  registerAndOnboard,
} from "./fixtures.mjs";

assert.equal(WEB_URL, "http://127.0.0.1:4174");
assert.equal(
  process.env.E2E_API_URL || "http://127.0.0.1:8012",
  "http://127.0.0.1:8012",
);
const browser = await chromium.launch({
  headless: true,
  executablePath: CHROMIUM_PATH,
});
try {
  const page = await browser.newPage();
  await page.route("**/*", (route) =>
    ["http://127.0.0.1:4174", "http://127.0.0.1:8012"].includes(
      new URL(route.request().url()).origin,
    )
      ? route.continue()
      : route.abort(),
  );
  page.setDefaultTimeout(95000);
  const suffix = Date.now();
  await registerAndOnboard(page, {
    name: "Demo Owner",
    email: `demo${suffix}@example.com`,
    password: "StrongPass123!",
    skills: "HR",
    experience: 4,
  });
  const token = await page.evaluate(() => localStorage.getItem("hr_token"));
  const org = await createOrgApi(token, "Synthetic HR " + suffix);
  const root = "/api/v1/organizations/" + org.id;
  const security = await apiJson(root + "/governance/security-summary", {
    token,
  });
  assert.equal(
    security.provider.name,
    "local",
    "Refusing to exercise a cloud model",
  );
  assert.equal(
    (
      await apiJson(root + "/governance/provider-check", {
        token,
        method: "POST",
        body: {},
      })
    ).metadata_access,
    true,
  );
  await page.reload();
  await page.locator("#org-switcher-select").waitFor();
  await page
    .locator("aside")
    .getByRole("button", { name: "AI Assistant", exact: true })
    .click();
  await page.evaluate(() => {
    const original = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const response = await original(...args);
      if (response.url.endsWith("/workspace/chat"))
        window.demoStream = response.clone().text();
      return response;
    };
  });
  async function ask(prompt) {
    const done = page.waitForResponse(
      (r) =>
        r.url() === "http://127.0.0.1:8012/api/v1/workspace/chat" &&
        r.request().method() === "POST",
    );
    await page.getByPlaceholder(/Message Orgix/).fill(prompt);
    await page.getByRole("button", { name: "Send", exact: true }).click();
    const response = await done;
    assert.equal(response.status(), 200);
    await page.waitForFunction(() => !!window.demoStream);
    const stream = await page.evaluate(async () => {
      const data = await window.demoStream;
      delete window.demoStream;
      return data;
    });
    return stream
      .trim()
      .split("\n")
      .map((line) => JSON.parse(line));
  }
  const reply = await ask("In one sentence, explain employee onboarding.");
  assert.ok(
    reply.at(-1).done && reply.map((item) => item.text).join("").length > 12,
  );
  await page.getByRole("button", { name: "New chat" }).click();
  const reads = [];
  page.on("response", (r) => {
    if (r.url().endsWith("/operations/brief") && r.request().method() === "GET")
      reads.push(r.url());
  });
  const events = await ask(
    "Use the operations_brief tool to check my upcoming meetings and tasks.",
  );
  assert.deepEqual(events, [{ tool: "operations_brief" }]);
  await page
    .getByRole("region", { name: "Operations brief" })
    .getByText(org.name)
    .waitFor();
  assert.deepEqual(reads, [
    "http://127.0.0.1:8012" + root + "/operations/brief",
  ]);
  await page.getByRole("button", { name: "Return to chat" }).click();
  const instruction = `Invite colleague${suffix}@example.com as employee`;
  let externalChat = false;
  page.on("request", (r) => {
    if (r.url().endsWith("/workspace/chat")) externalChat = true;
  });
  await page.getByPlaceholder(/Message Orgix/).fill(instruction);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  assert.equal(
    await page.getByLabel("Action instruction").inputValue(),
    instruction,
  );
  await page.getByRole("button", { name: /Preview plan/i }).click();
  await page.getByRole("region", { name: "Action plan preview" }).waitFor();
  await page.getByRole("button", { name: /Confirm & create invite/i }).click();
  await page.getByRole("region", { name: "Invitation handoff" }).waitFor();
  assert.equal(externalChat, false);
  console.log("LOCAL_MODEL_AND_AUTHORIZED_BRIEF_PASS");
} finally {
  await browser.close();
}
