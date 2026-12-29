const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const baseUrl = process.env.E2E_BASE_URL || "http://127.0.0.1:3000";
const screenshots = process.env.SCREENSHOT_DIR || "artifacts";
const testPassword = process.env.E2E_PASSWORD || "E2e-reviewer-password-2026";
const users = {
  reviewer: [process.env.E2E_REVIEWER || "e2e-reviewer", testPassword],
  approver: [process.env.E2E_APPROVER || "e2e-approver", testPassword],
  viewer: [process.env.E2E_VIEWER || "e2e-viewer", testPassword],
  other: [process.env.E2E_OTHER || "e2e-other", testPassword],
};

function syntheticPdf(lines) {
  const ops = ["BT /F1 11 Tf 72 740 Td"];
  lines.forEach((line, index) => {
    if (index) ops.push("0 -18 Td");
    const escaped = line.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)");
    ops.push("(" + escaped + ") Tj");
  });
  ops.push("ET");
  const stream = ops.join(" ").replace(/[^\x00-\x7f]/g, "?");
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
    "<< /Length " + Buffer.byteLength(stream, "latin1") + " >>\nstream\n" + stream + "\nendstream",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  let pdf = "%PDF-1.4\n";
  const offsets = [0];
  objects.forEach((object, i) => {
    offsets.push(Buffer.byteLength(pdf, "latin1"));
    pdf += (i + 1) + " 0 obj\n" + object + "\nendobj\n";
  });
  const xref = Buffer.byteLength(pdf, "latin1");
  pdf += "xref\n0 " + offsets.length + "\n0000000000 65535 f \n";
  offsets.slice(1).forEach((offset) => { pdf += String(offset).padStart(10, "0") + " 00000 n \n"; });
  pdf += "trailer\n<< /Size " + offsets.length + " /Root 1 0 R >>\nstartxref\n" + xref + "\n%%EOF\n";
  return Buffer.from(pdf, "latin1");
}

async function login(page, username, password) {
  await page.goto(baseUrl + "/en/login");
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(baseUrl + "/en/dashboard");
  await page.getByRole("heading", { name: /Control quality/ }).waitFor();
}

async function waitForRunSource(runId) {
  const response = await fetch("http://127.0.0.1:8000/v1/auth/token", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: users.reviewer[0], password: users.reviewer[1] }),
  });
  assert.equal(response.status, 200, "Reviewer test account should authenticate to the isolated API");
  const token = (await response.json()).access_token;
  for (let attempt = 0; attempt < 40; attempt++) {
    const source = await fetch("http://127.0.0.1:8000/v1/runs/" + encodeURIComponent(runId) + "/source", {
      headers: { Authorization: "Bearer " + token },
    });
    const runResponse = await fetch("http://127.0.0.1:8000/v1/runs/" + encodeURIComponent(runId), {
      headers: { Authorization: "Bearer " + token },
    });
    if (source.ok && runResponse.ok) {
      const payload = await source.json();
      const run = await runResponse.json();
      if (payload.pages?.some((page) => page.text.includes("Vendor: Example Supply"))
        && ["SUCCESS", "WARN", "NEEDS_REVIEW"].includes(run.status) && run.result) return;
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("Synthetic invoice run did not produce source evidence within 10 seconds");
}

async function screenshot(page, name, width, height, expectedDir) {
  await page.setViewportSize({ width, height });
  await page.waitForTimeout(150);
  const layout = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, width: window.innerWidth }));
  assert.ok(layout.scroll <= layout.width + 1, name + " horizontal overflow " + layout.scroll + "px > " + layout.width + "px");
  assert.equal(await page.locator(".app-shell, .login-page").first().getAttribute("dir"), expectedDir);
  await page.screenshot({ path: path.join(screenshots, name + ".png"), fullPage: true });
}

(async () => {
  fs.mkdirSync(screenshots, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  try {
    const anon = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const anonPage = await anon.newPage();
    await anonPage.goto(baseUrl + "/en/dashboard");
    await anonPage.waitForURL(baseUrl + "/en/login");
    const blockedLogin = await anon.request.post(baseUrl + "/api/auth/login", {
      headers: { Origin: "https://attacker.example", "Content-Type": "application/json" },
      data: JSON.stringify({ username: users.reviewer[0], password: users.reviewer[1] }),
    });
    assert.equal(blockedLogin.status(), 403, "Cross-origin login must be rejected");

    await anonPage.getByLabel("Username").focus();
    await anonPage.keyboard.press("Tab");
    assert.equal(await anonPage.evaluate(() => document.activeElement && document.activeElement.id), "password", "Login form must be keyboard navigable");
    await screenshot(anonPage, "login-en-1440", 1440, 1000, "ltr");

    const reviewerContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const reviewerPage = await reviewerContext.newPage();
    const reviewerPageErrors = [];
    reviewerPage.on("pageerror", (error) => reviewerPageErrors.push(error.stack || error.message));
    reviewerPage.on("console", (message) => { if (message.type() === "error") reviewerPageErrors.push(message.text()); });
    await login(reviewerPage, ...users.reviewer);

    await reviewerPage.goto(baseUrl + "/en/upload");
    await reviewerPage.locator('input[type="file"]').setInputFiles({
      name: "synthetic-review.pdf",
      mimeType: "application/pdf",
      buffer: syntheticPdf([
        "Vendor: Example Supply",
        "Invoice No: EX-E2E-100",
        "Invoice Date: 2026-03-14",
        "Item: Widget A | Quantity: 10 | Unit Price: 10.00 | Amount: 100.00",
        "Subtotal: 100.00 USD",
        "Discount: 0.00 USD",
        "Tax: 25.50 USD",
        "Total: 125.50 USD",
      ]),
    });
    await reviewerPage.getByRole("button", { name: "Submit Document" }).click();
    await reviewerPage.getByText("Document was accepted successfully.").waitFor({ timeout: 15000 });
    const detailLink = reviewerPage.getByRole("link", { name: "Open Run Detail" });
    await detailLink.waitFor();
    const detailPath = await detailLink.getAttribute("href");
    const runId = decodeURIComponent(new URL(detailPath, baseUrl).pathname.split("/").pop());
    await waitForRunSource(runId);

    const duplicatePdf = syntheticPdf([
      "Vendor: Example Supply",
      "Invoice No: EX-E2E-100",
      "Invoice Date: 2026-03-15",
      "Subtotal: 110.00 USD",
      "Tax: 27.50 USD",
      "Total: 137.50 USD",
    ]);
    await reviewerPage.goto(baseUrl + "/en/upload");
    await reviewerPage.locator('input[type="file"]').setInputFiles({
      name: "synthetic-review-variant.pdf",
      mimeType: "application/pdf",
      buffer: duplicatePdf,
    });
    await reviewerPage.getByRole("button", { name: "Submit Document" }).click();
    await reviewerPage.getByText("Document was accepted successfully.").waitFor({ timeout: 15000 });
    const duplicateDetailLink = reviewerPage.getByRole("link", { name: "Open Run Detail" });
    await duplicateDetailLink.waitFor();
    const duplicateDetailPath = await duplicateDetailLink.getAttribute("href");
    const duplicateRunId = decodeURIComponent(new URL(duplicateDetailPath, baseUrl).pathname.split("/").pop());
    assert.notEqual(duplicateRunId, runId);
    await waitForRunSource(duplicateRunId);

    await reviewerPage.goto(baseUrl + "/en/runs");
    await reviewerPage.getByRole("link", { name: runId }).waitFor({ timeout: 8000 });
    await reviewerPage.getByRole("row").filter({ hasText: runId }).getByText("Potential match (1)").waitFor({ timeout: 8000 });
    await reviewerPage.getByRole("link", { name: runId }).waitFor({ timeout: 8000 });
    await reviewerPage.goto(baseUrl + detailPath);
    try {
      await reviewerPage.getByRole("heading", { name: "Correct, approve, or reject with evidence" }).waitFor({ timeout: 15000 });
    } catch (error) {
      console.error("Run detail URL:", reviewerPage.url());
      console.error("Run detail body:", (await reviewerPage.locator("body").innerText()).slice(0, 3000));
      console.error("Browser errors:", reviewerPageErrors.join("\n---\n"));
      throw error;
    }
    const sourceView = reviewerPage.getByLabel("OCR source text");
    assert.ok((await sourceView.innerText()).includes("Vendor: Example Supply"), "Detail page should render source evidence");

    await reviewerPage.locator("#review-field").selectOption("vendor_name");
    await reviewerPage.getByLabel("Corrected value").fill("Example Supply");
    await reviewerPage.getByLabel("Exact source quote with its field label").fill("Vendor: Example Supply");
    await reviewerPage.getByLabel("Reason for action").fill("Verified vendor on source document");
    await reviewerPage.getByRole("button", { name: "Save correction" }).click();
    await reviewerPage.getByText("Revision 1 saved.").waitFor();

    const blockedUpload = await reviewerContext.request.post(baseUrl + "/api/invoicemind/upload-and-run", {
      headers: { Origin: "https://attacker.example" },
    });
    assert.equal(blockedUpload.status(), 403, "Cross-origin upload must be rejected");
    const blockedCorrection = await reviewerContext.request.post(baseUrl + "/api/invoicemind/runs/" + encodeURIComponent(runId) + "/review", {
      headers: { Origin: "https://attacker.example", "Content-Type": "application/json" },
      data: JSON.stringify({ action: "APPROVE", reason: "foreign origin", expected_revision: 1 }),
    });
    assert.equal(blockedCorrection.status(), 403, "Cross-origin review must be rejected");
    const remainingCriticalCorrections = [
      ["invoice_no", "EX-E2E-100", "Invoice No: EX-E2E-100"],
      ["invoice_date", "2026-03-14", "Invoice Date: 2026-03-14"],
      ["total", "125.50", "Total: 125.50 USD"],
      ["currency", "USD", "Total: 125.50 USD"],
      ["currency_unit", "USD", "Total: 125.50 USD"],
    ];
    for (let index = 0; index < remainingCriticalCorrections.length; index++) {
      const [field, correctedValue, sourceQuote] = remainingCriticalCorrections[index];
      await reviewerPage.locator("#review-field").selectOption(field);
      await reviewerPage.getByLabel("Corrected value").fill(correctedValue);
      await reviewerPage.getByLabel("Exact source quote with its field label").fill(sourceQuote);
      await reviewerPage.getByLabel("Reason for action").fill("Verified " + field + " against source document");
      await reviewerPage.getByRole("button", { name: "Save correction" }).click();
      await reviewerPage.getByText("Revision " + (index + 2) + " saved.").waitFor({ timeout: 8000 });
    }

    const detailUrl = baseUrl + detailPath;
    const approverContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const approverPage = await approverContext.newPage();
    await login(approverPage, ...users.approver);
    await approverPage.goto(detailUrl);
    await approverPage.getByRole("heading", { name: "Correct, approve, or reject with evidence" }).waitFor();

    await reviewerPage.getByLabel("Reason for action").fill("Capture incomplete reconciliation as review evidence");
    await reviewerPage.getByRole("button", { name: "Require and run reconciliation" }).click();
    await reviewerPage.getByText("Revision 7 saved.").waitFor({ timeout: 8000 });
    await reviewerPage.getByText(/INSUFFICIENT_EVIDENCE/).first().waitFor();

    const blockedIncompleteApproval = await approverPage.evaluate(async (id) => {
      const response = await fetch("/api/invoicemind/runs/" + encodeURIComponent(id) + "/review", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "APPROVE", reason: "Incomplete PO and receipt", expected_revision: 7 })
      });
      return { status: response.status, payload: await response.json() };
    }, runId);
    assert.equal(blockedIncompleteApproval.status, 409);
    assert.equal(blockedIncompleteApproval.payload.detail?.error, "invoice_not_approvable");
    assert.ok(blockedIncompleteApproval.payload.detail?.fields?.includes("purchase_order_goods_receipt_not_fully_matched"));

    await reviewerPage.getByLabel("Purchase order reference", { exact: true }).fill("PO-E2E-100");
    await reviewerPage.getByLabel("Order currency").fill("USD");
    await reviewerPage.getByLabel("Amount unit").fill("USD");
    await reviewerPage.getByLabel("PO line description 1").fill("Widget A");
    await reviewerPage.getByLabel("Ordered quantity 1").fill("10");
    await reviewerPage.getByLabel("PO unit price 1").fill("10.00");
    await reviewerPage.getByLabel("PO line amount 1").fill("100.00");
    await reviewerPage.getByLabel("Goods receipt reference").fill("GR-E2E-100");
    await reviewerPage.getByLabel("Receipt purchase order reference").fill("PO-E2E-100");
    await reviewerPage.getByLabel("Receipt PO line number 1").fill("1");
    await reviewerPage.getByLabel("Received quantity 1").fill("10");
    await reviewerPage.getByLabel("Reason for action").fill("Compared synthetic invoice against reviewer-entered PO and receipt");
    await reviewerPage.getByRole("button", { name: "Require and run reconciliation" }).click();
    await reviewerPage.getByText("Revision 8 saved.").waitFor({ timeout: 8000 });
    await reviewerPage.getByText(/FULL_MATCH/).first().waitFor();
    await screenshot(reviewerPage, "review-reconciliation-en-1440", 1440, 1000, "ltr");
    await reviewerPage.goto(baseUrl + "/fa/runs/" + encodeURIComponent(runId));
    await reviewerPage.locator("#po-reference").waitFor();
    await reviewerPage.getByText(/FULL_MATCH/).first().waitFor();
    await screenshot(reviewerPage, "review-reconciliation-fa-390", 390, 844, "rtl");
    await reviewerPage.goto(detailUrl);

    await approverPage.reload();
    await approverPage.getByRole("heading", { name: "Correct, approve, or reject with evidence" }).waitFor();
    const approvalBeforeDisposition = await approverPage.evaluate(async ({ id, revision }) => {
      const response = await fetch("/api/invoicemind/runs/" + encodeURIComponent(id) + "/review", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "APPROVE", reason: "Approval before duplicate disposition", expected_revision: revision })
      });
      return { status: response.status, payload: await response.json() };
    }, { id: runId, revision: 8 });
    assert.equal(approvalBeforeDisposition.status, 409, "Potential duplicate must block approval until reviewed");
    assert.equal(approvalBeforeDisposition.payload.detail?.error, "duplicate_review_required");

    await reviewerPage.getByLabel("Reason for action").fill("Reviewed date and amount differences; same number was reused for a separate invoice");
    await reviewerPage.getByRole("button", { name: "Mark as not duplicate" }).click();
    await reviewerPage.getByText("Revision 9 saved.").waitFor({ timeout: 8000 });
    const concurrentDisposition = {
      action: "DUPLICATE_DISMISS",
      reason: "Concurrent duplicate disposition race check",
      expected_revision: 9,
      corrections: {}
    };
    const concurrentStatuses = await reviewerPage.evaluate(async ({ id, disposition }) => {
      const request = () => fetch("/api/invoicemind/runs/" + encodeURIComponent(id) + "/review", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(disposition)
      }).then((response) => response.status);
      return Promise.all([request(), request()]);
    }, { id: runId, disposition: concurrentDisposition });
    assert.deepEqual(concurrentStatuses.sort(), [200, 409],
      "Concurrent duplicate dispositions at one revision must produce one save and one conflict");

    await approverPage.reload();
    await approverPage.getByRole("heading", { name: "Correct, approve, or reject with evidence" }).waitFor();
    const stale = await approverPage.evaluate(async (id) => {
      const response = await fetch("/api/invoicemind/runs/" + encodeURIComponent(id) + "/review", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "APPROVE", reason: "stale browser revision", expected_revision: 0 })
      });
      return response.status;
    }, runId);
    assert.equal(stale, 409, "Stale revision should conflict");
    await approverPage.reload();
    await approverPage.getByLabel("Reason for action").fill("Verified evidence and duplicate disposition");
    await approverPage.getByRole("button", { name: "Approve invoice" }).click();
    await approverPage.getByText("Revision 11 saved.").waitFor({ timeout: 8000 });

    await approverPage.reload();
    await approverPage.getByText("The current explicitly approved snapshot is available for export.").waitFor({ timeout: 8000 });
    await reviewerPage.reload();
    await reviewerPage.locator("#review-field").selectOption("total");
    await reviewerPage.getByLabel("Corrected value").fill("125.50");
    await reviewerPage.getByLabel("Exact source quote with its field label").fill("Total: 125.50 USD");
    await reviewerPage.getByLabel("Reason for action").fill("Reconfirming total against source");
    await reviewerPage.getByRole("button", { name: "Save correction" }).click();
    await reviewerPage.getByText("Revision 12 saved.").waitFor();
    await approverPage.reload();
    await approverPage.getByText("Approved export is not available").waitFor({ timeout: 8000 });

    await screenshot(reviewerPage, "review-en-1440", 1440, 1000, "ltr");
    await screenshot(reviewerPage, "review-en-1024", 1024, 900, "ltr");
    await screenshot(reviewerPage, "review-en-390", 390, 844, "ltr");

    await reviewerPage.goto(baseUrl + duplicateDetailPath);
    await reviewerPage.getByRole("heading", { name: "Correct, approve, or reject with evidence" }).waitFor();
    await reviewerPage.getByLabel("Reason for action").fill("Same vendor and number, but source amount and date differ");
    await reviewerPage.getByRole("button", { name: "Confirm duplicate" }).click();
    await reviewerPage.getByText("Revision 1 saved.").waitFor({ timeout: 8000 });
    await reviewerPage.getByText("DUPLICATE_CONFIRMED", { exact: true }).first().waitFor();
    await approverPage.goto(baseUrl + duplicateDetailPath);
    await approverPage.getByText("Approved export is not available").waitFor({ timeout: 8000 });

    const viewerContext = await browser.newContext();
    const viewerPage = await viewerContext.newPage();
    await login(viewerPage, ...users.viewer);
    await viewerPage.goto(detailUrl);
    await viewerPage.getByText("Your account role is read-only for this workflow.").waitFor();
    assert.equal(await viewerPage.getByRole("button", { name: "Approve invoice" }).count(), 0);

    const otherContext = await browser.newContext();
    const otherPage = await otherContext.newPage();
    await login(otherPage, ...users.other);
    await otherPage.goto(detailUrl);
    await otherPage.getByText("Run detail could not be loaded").waitFor();
    const apiCrossTenant = await otherPage.evaluate(async (id) => {
      const response = await fetch("/api/invoicemind/runs/" + encodeURIComponent(id) + "/review");
      return response.status;
    }, runId);
    assert.equal(apiCrossTenant, 404, "Frontend proxy must preserve tenant isolation");
    const otherTokenResponse = await fetch("http://127.0.0.1:8000/v1/auth/token", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: users.other[0], password: users.other[1] }),
    });
    assert.equal(otherTokenResponse.status, 200);
    const otherToken = (await otherTokenResponse.json()).access_token;
    const duplicateCrossTenant = await fetch("http://127.0.0.1:8000/v1/runs/" + encodeURIComponent(runId) + "/duplicates", {
      headers: { Authorization: "Bearer " + otherToken },
    });
    assert.equal(duplicateCrossTenant.status, 404, "Duplicate endpoint must not reveal another tenant's run");
    const tenantBInbox = await fetch("http://127.0.0.1:8000/v1/runs?limit=500", {
      headers: { Authorization: "Bearer " + otherToken },
    });
    assert.equal(tenantBInbox.status, 200);
    const tenantBRuns = await tenantBInbox.json();
    assert.equal(tenantBRuns.items.some((item) => item.run_id === runId), false, "Tenant B inbox must omit tenant A's run");

    const expiredContext = await browser.newContext();
    await expiredContext.addCookies([{ name: "invoicemind_session", value: "expired-session-token", url: baseUrl, httpOnly: true, sameSite: "Lax" }]);
    const expiredPage = await expiredContext.newPage();
    await expiredPage.goto(baseUrl + "/en/dashboard");
    await expiredPage.waitForURL(baseUrl + "/en/login");

    await reviewerPage.goto(baseUrl + "/fa/dashboard");
    await reviewerPage.getByRole("heading", { name: /کیفیت پردازش/ }).waitFor();
    await screenshot(reviewerPage, "dashboard-fa-390", 390, 844, "rtl");

    const csrfResponse = await reviewerContext.request.post(baseUrl + "/api/auth/logout", {
      headers: { Origin: "https://attacker.example" },
    });
    const csrf = csrfResponse.status();
    assert.equal(csrf, 403, "Cross-origin logout must be rejected");
    await reviewerPage.goto(baseUrl + "/en/dashboard");
    await reviewerPage.getByRole("button", { name: "Sign out" }).click();
    await reviewerPage.waitForURL(baseUrl + "/en/login");
  } finally {
    await browser.close();
  }
  console.log("Browser journey passed; screenshots saved to " + screenshots);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
