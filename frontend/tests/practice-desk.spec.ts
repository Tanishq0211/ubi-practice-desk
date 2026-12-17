import { randomUUID } from "node:crypto"
import { expect, test, type Page } from "@playwright/test"

// A small independent invoice fixture with a selectable-text layout.
function invoicePdf() {
  const lines = [
    "Alder Office Supplies",
    "Tax Invoice",
    "Invoice Number: ALDER-4817",
    "Invoice Date: 2026-10-02",
    "Currency: EUR",
    "Bill To: Willow Studio",
    "Description                 Quantity         Unit Price         Amount",
    "Paper archive tray            2                  19.50             39.00",
    "Subtotal: 39.00",
    "Total: EUR 39.00",
  ]
  const content = ["BT /F1 12 Tf 50 760 Td", ...lines.flatMap((line, index) => (index ? ["0 -23 Td", "(" + line + ") Tj"] : ["(" + line + ") Tj"])), "ET"].join("\n")
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    "<< /Length " + Buffer.byteLength(content) + " >>\nstream\n" + content + "\nendstream",
  ]
  let pdf = "%PDF-1.4\n"
  const offsets = objects.map((body, index) => {
    const offset = Buffer.byteLength(pdf)
    pdf += String(index + 1) + " 0 obj\n" + body + "\nendobj\n"
    return offset
  })
  const xref = Buffer.byteLength(pdf)
  pdf += "xref\n0 6\n0000000000 65535 f \n" + offsets.map(offset => String(offset).padStart(10, "0") + " 00000 n \n").join("")
  pdf += "trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n" + xref + "\n%%EOF\n"
  return Buffer.from(pdf)
}

async function signUp(page: Page, email: string, name: string) {
  const password = "Practice-" + randomUUID()
  await page.goto("/")
  await page.getByRole("button", { name: "Create an account" }).click()
  await page.getByLabel("Full name").fill(name)
  await page.getByLabel("Email address").fill(email)
  await page.getByLabel("Password").fill(password)
  await page.getByRole("button", { name: "Create account", exact: true }).click()
  await expect(page.getByRole("heading", { name: "Create a practice" })).toBeVisible()
  return password
}

test("workspace registration, upload, evidence, repeat reuse and unassigned denial", async ({ page, browser }, testInfo) => {
  const consoleErrors: string[] = []
  page.on("pageerror", error => consoleErrors.push(error.message))
  const run = randomUUID().slice(0, 12)
  const baseURL = testInfo.project.use.baseURL!
  const restricted = await browser.newContext({ baseURL })
  const restrictedPage = await restricted.newPage()
  const unassignedEmail = "unassigned." + run + "@example.com"
  await signUp(restrictedPage, unassignedEmail, "Unassigned Accountant")
  const ownerEmail = "reviewer." + run + "@example.com"
  const password = await signUp(page, ownerEmail, "Riley Taylor")
  await page.getByLabel("Practice name").fill("Northfield Accounting")
  await page.getByRole("button", { name: "Create a practice" }).click()
  await page.getByRole("button", { name: "Create client workspace" }).click()
  await page.getByLabel("Client name").fill("Willow Studio")
  await page.getByRole("button", { name: "Create a client workspace" }).click()
  await expect(page.getByRole("heading", { name: "Document library" })).toBeVisible()

  await page.getByRole("link", { name: "Team & access" }).click()
  await page.getByRole("button", { name: "Add member" }).click()
  await page.getByLabel("Email address").fill(unassignedEmail)
  await page.getByRole("button", { name: "Save access" }).click()
  await expect(page.getByText(unassignedEmail, { exact: true })).toBeVisible()
  await page.getByRole("link", { name: "Documents", exact: true }).click()
  const input = page.getByLabel("Files to upload")
  const invoice = { name: "Alder Office Supplies invoice.pdf", mimeType: "application/pdf", buffer: invoicePdf() }
  await input.setInputFiles(invoice)
  await expect(page.getByText("1 file received")).toBeVisible()
  await expect(page.getByRole("cell", { name: "Ready", exact: true })).toBeVisible({ timeout: 45_000 })

  await input.setInputFiles(invoice)
  await expect(page.getByText("1 duplicate reused")).toBeVisible()
  await expect(page.getByRole("row")).toHaveCount(2)
  if (process.env.PD_BROWSER_SCREENSHOTS) await page.screenshot({ path: testInfo.outputPath("document-library.png") })
  await page.getByRole("button", { name: "Inspect " + invoice.name }).click()
  await expect(page.getByRole("heading", { name: invoice.name, exact: true })).toBeVisible()
  await expect(page.getByRole("link", { name: "Export JSON" })).toBeVisible()
  await expect(page.getByRole("img", { name: invoice.name + ", page 1" })).toBeVisible()
  await page.getByRole("button", { name: "Transcription", exact: true }).click()
  await expect(page.getByText(/ALDER-4817/, { exact: false })).toBeVisible()
  const protectedRoute = page.url()
  await restrictedPage.goto(protectedRoute)
  await expect(restrictedPage.getByRole("heading", { name: "Workspace unavailable" })).toBeVisible()
  await restricted.close()

  await page.getByRole("link", { name: "Ask documents" }).click()
  await page.getByRole("combobox", { name: "Search in" }).selectOption({ label: invoice.name })
  const query = "What is the invoice number ALDER-4817?"
  const composer = page.getByLabel("Your question")
  const sendQuestion = page.getByRole("button", { name: "Send question" })
  let releaseFirst = () => {}
  const releaseResponse = new Promise<void>(resolve => { releaseFirst = resolve })
  let holdFirst = true
  await page.route(/\/chat$/, async route => {
    if (!holdFirst || route.request().method() !== "POST") return route.continue()
    holdFirst = false
    const response = await route.fetch()
    // Delay delivery of the real API response so the second draft is entered while the first is pending.
    await releaseResponse
    await route.fulfill({ response })
  })
  await composer.fill(query)
  await sendQuestion.click()
  try {
    await expect(page.getByText("Searching indexed documents…")).toBeVisible()
    await expect(composer).toHaveValue("")
    await composer.fill(query)
    await expect(sendQuestion).toBeDisabled()
  } finally {
    releaseFirst()
  }
  await expect(page.getByText("Cache MISS", { exact: true })).toBeVisible()
  await expect(composer).toHaveValue(query)
  await sendQuestion.click()
  await expect(page.getByText(query, { exact: true })).toHaveCount(2)
  await expect(page.getByText("Cache HIT", { exact: true }).last()).toBeVisible()
  await page.getByRole("button", { name: invoice.name + " · p. 1" }).last().click()
  await expect(page.getByRole("img", { name: invoice.name + ", page 1" })).toBeVisible()
  if (process.env.PD_BROWSER_SCREENSHOTS) await page.screenshot({ path: testInfo.outputPath("evidence-chat.png") })
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  if (process.env.PD_BROWSER_SCREENSHOTS) await page.screenshot({ path: testInfo.outputPath("mobile-evidence-chat.png"), fullPage: true })

  await page.getByRole("button", { name: "New client", exact: true }).click()
  await page.getByLabel("Client name").fill("Birch Studio")
  await page.getByRole("button", { name: "Create a client workspace" }).click()
  await expect(page.getByRole("heading", { name: "Document library" })).toBeVisible()
  await page.getByRole("link", { name: "Ask documents" }).click()
  await expect(page.getByRole("heading", { name: "Ask a question" })).toBeVisible()
  await expect(page.getByText(query, { exact: true })).toHaveCount(0)
  await expect(page.getByRole("heading", { name: "Source evidence" })).toBeVisible()
  await page.getByRole("combobox", { name: "Active client workspace" }).selectOption({ label: "Willow Studio" })
  await page.getByRole("link", { name: "Ask documents" }).click()
  await expect(page.getByText(query, { exact: true })).toHaveCount(2)

  await page.getByRole("button", { name: "Sign out" }).click()
  await expect(page.getByRole("heading", { name: "Sign in to Practice Desk" })).toBeVisible()
  await page.getByLabel("Email address").fill(ownerEmail)
  await page.getByLabel("Password").fill(password)
  await page.getByRole("button", { name: "Sign in", exact: true }).click()
  await expect(page.getByRole("heading", { name: "Workspace overview" })).toBeVisible()
  expect(consoleErrors).toEqual([])
})
