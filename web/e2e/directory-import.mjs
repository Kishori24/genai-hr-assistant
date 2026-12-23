import assert from "node:assert/strict";
import {
  chromium,
  CHROMIUM_PATH,
  createOrgApi,
  registerAndOnboard,
} from "./fixtures.mjs";

const browser = await chromium.launch({
  headless: true,
  executablePath: CHROMIUM_PATH,
});
try {
  const page = await browser.newPage();
  const suffix = Date.now();
  await registerAndOnboard(page, {
    name: "Import Owner",
    email: `owner${suffix}@example.com`,
    password: "StrongPass123!",
    skills: "Operations",
    experience: 3,
  });
  const token = await page.evaluate(() => localStorage.getItem("hr_token"));
  await createOrgApi(token, "Directory QA " + suffix);
  await page.reload();
  await page.locator("#org-switcher-select").waitFor();
  const nav = page.locator("aside");
  await nav.getByRole("button", { name: "Organization", exact: true }).click();
  const profile = page.getByRole("button", { name: "Open HR profile" });
  await profile.click();
  await page.getByLabel("Designation", { exact: true }).fill("HR partner");
  await page.getByLabel("Specialty").fill("Learning");
  await page.getByLabel("Region served").fill("Central");
  await page.getByLabel("Years in HR").fill("5");
  await page.getByLabel("Responsibilities").fill("Coordinate onboarding");
  await page.getByRole("button", { name: "Save HR profile" }).click();
  await page.getByText("HR profile saved.").waitFor();
  await page.reload();
  await nav.getByRole("button", { name: "Organization", exact: true }).click();
  await profile.click();
  assert.equal(await page.getByLabel("Specialty").inputValue(), "Learning");
  await page
    .locator("aside")
    .getByRole("button", { name: "Employees", exact: true })
    .click();
  await page.getByText("Map a CSV file to the directory").click();
  await page.getByLabel("Employee CSV").setInputFiles({
    name: "people.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      "Person,Mail,Department\nExample Analyst,analyst@example.com,Finance",
    ),
  });
  const form = page.locator("details").filter({ hasText: "Map a CSV" });
  await form.getByLabel(/full name/i).selectOption("Person");
  await form.getByLabel(/^email/i).selectOption("Mail");
  await form.getByRole("button", { name: "Preview import" }).click();
  await form.getByText("Example Analyst").waitFor();
  await form.getByRole("button", { name: /Confirm import/ }).click();
  await form.getByText(/Created 1 directory/).waitFor();
  await page.getByText("Example Analyst", { exact: true }).first().waitFor();
  assert.equal(
    await page.getByText("Example Analyst", { exact: true }).count(),
    1,
  );
  console.log("DIRECTORY_IMPORT_PASS");
} finally {
  await browser.close();
}
