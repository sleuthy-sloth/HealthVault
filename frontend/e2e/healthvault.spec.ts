import { test, expect, type Page } from "@playwright/test";

const REPORT_MARKDOWN = `# Patient-Reported Symptom Summary & Clinical Terminology Reference

> **Patient-Reported Symptom Summary & Clinical Terminology Reference — not a medical diagnosis.**

- **Provider:** Dr. Jane Smith — Neurology

## New or updated symptoms since last visit

| Date | Severity | Patient-reported description | Clinical terminology reference |
| --- | --- | --- | --- |
| 2026-12-17T14:30:00 | 6/10 | Tingling in left fingers and flushed cheeks | Paresthesia of skin (ICD-10: R20.2) |

## Questions to consider asking

1. Could the symptoms be related to the medication change?

## Advocacy & charting script

"I keep a detailed symptom log that I brought to review with you."

*Patient-Reported Symptom Summary & Clinical Terminology Reference — not a medical diagnosis.*
`;

const REPORT_PATH = "06_Reports/2026-12-17-dr-jane-smith-update.md";

const REPORT_CONTENT = {
  path: REPORT_PATH,
  meta: {
    generated: "2026-12-17T16:00:00",
    provider: "Dr. Jane Smith",
    title: "Patient-Reported Symptom Summary & Clinical Terminology Reference",
  },
  markdown: REPORT_MARKDOWN,
  pdf_path: "06_Reports/2026-12-17-dr-jane-smith-update.pdf",
  html_path: "06_Reports/2026-12-17-dr-jane-smith-update.html",
};

const PROVIDER = {
  id: "prov_001",
  name: "Dr. Jane Smith",
  specialty: "Neurology",
  last_visit: "2026-09-14",
  next_visit: "2026-12-22",
  focus_areas: ["neurological"],
  path: "05_Providers/dr-jane-smith.md",
  has_report: false,
};

const SIGNED_IN_STATUS = {
  authenticated: true,
  method: "cookie",
  token_configured: true,
  expired: false,
  reason: "cookie",
  expires_at: "2030-01-01T00:00:00+00:00",
};

async function mockSignedIn(page: Page) {
  await page.route("**/api/auth/session", async (route, request) => {
    if (request.method() === "POST") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(SIGNED_IN_STATUS),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(SIGNED_IN_STATUS),
    });
  });
}

test("capture page posts a text note to same-origin /api with the session cookie flow", async ({
  page,
}) => {
  await mockSignedIn(page);

  let capturedUrl = "";
  let capturedHeader: string | undefined;
  let capturedBody: Record<string, unknown> | null = null;

  await page.route("**/api/ingest/text", async (route, request) => {
    capturedUrl = request.url();
    capturedHeader = request.headers()["x-healthvault-token"];
    capturedBody = request.postDataJSON() as Record<string, unknown>;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        kind: "text",
        id: "sym_20261217_smoke",
        note: "2026-12-17-1430-tingling.md",
        path: "01_Symptoms/2026-12-17-1430-tingling.md",
        severity: 6,
        summary: "Tingling fingers and flushed cheeks",
        clinical_terms: [
          { term: "Paresthesia of skin", code_hint: "ICD-10: R20.2" },
        ],
        status: "processed",
      }),
    });
  });

  await page.goto("/capture");
  await expect(page.getByRole("button", { name: /Signed in/i })).toBeVisible();
  await page.getByLabel("What's going on?").fill("Tingling in left fingers and flushed cheeks");
  await page.getByRole("button", { name: "Save symptom note" }).click();

  await expect(page.getByText("Saved text note")).toBeVisible();
  await expect(page.getByText("Tingling fingers and flushed cheeks")).toBeVisible();

  expect(capturedBody).toEqual({ text: "Tingling in left fingers and flushed cheeks" });
  // No token header from the browser: auth travels in the session cookie.
  expect(capturedHeader).toBeUndefined();
  expect(await page.evaluate(() => window.localStorage.getItem("healthvault-token"))).toBeNull();
  expect(capturedUrl.startsWith("http://127.0.0.1:3100/api/")).toBe(true);
  expect(capturedUrl.endsWith("/api/ingest/text")).toBe(true);
});

test("sign-in exchanges the token for a session cookie; expired and sign-out states are clear", async ({
  page,
}) => {
  let signedIn = false;
  let expired = true;
  let signInBody: Record<string, unknown> | null = null;

  await page.route("**/api/auth/session", async (route, request) => {
    if (request.method() === "POST") {
      signInBody = request.postDataJSON() as Record<string, unknown>;
      signedIn = true;
      expired = false;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(SIGNED_IN_STATUS),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(
        signedIn
          ? SIGNED_IN_STATUS
          : {
              authenticated: false,
              method: null,
              token_configured: true,
              expired,
              reason: expired ? "expired" : "missing",
              expires_at: null,
            },
      ),
    });
  });
  await page.route("**/api/auth/logout", async (route) => {
    signedIn = false;
    expired = false;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ signed_out: true, authenticated: false }),
    });
  });

  await page.goto("/capture");

  const expiredPill = page.getByRole("button", { name: /Session expired/i });
  await expect(expiredPill).toBeVisible();
  await expiredPill.click();
  await expect(page.getByText(/Your session expired\. Enter the Hub token/)).toBeVisible();

  await page.getByLabel("Hub token").fill("test-token");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();

  const signedInPill = page.getByRole("button", { name: /Signed in/i });
  await expect(signedInPill).toBeVisible();
  expect(signInBody).toEqual({ token: "test-token" });
  expect(await page.evaluate(() => window.localStorage.getItem("healthvault-token"))).toBeNull();

  await signedInPill.click();
  await expect(page.getByText(/Session expires/)).toBeVisible();
  await page.getByRole("button", { name: "Sign out of HealthVault" }).click();

  await expect(page.getByRole("button", { name: /Sign in to HealthVault/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /Signed in/i })).toBeHidden();
});

test("reports page generates a report and shows the offline HTML copy", async ({ page }) => {
  await mockSignedIn(page);

  let generated = false;
  const reportSummary = {
    markdown_path: REPORT_PATH,
    pdf_path: "06_Reports/2026-12-17-dr-jane-smith-update.pdf",
    html_path: "06_Reports/2026-12-17-dr-jane-smith-update.html",
    provider: "Dr. Jane Smith",
    provider_id: "prov_001",
    generated: "2026-12-17T16:00:00",
    symptom_count: 1,
    title: "Patient-Reported Symptom Summary & Clinical Terminology Reference",
    disclaimer:
      "Patient-Reported Symptom Summary & Clinical Terminology Reference — not a medical diagnosis.",
  };

  await page.route("**/api/providers", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ providers: [PROVIDER] }),
    });
  });

  const generateBodies: Record<string, unknown>[] = [];
  await page.route("**/api/reports/generate/prov_001", async (route, request) => {
    generated = true;
    const body = request.postDataJSON() as Record<string, unknown>;
    generateBodies.push(body);
    const embed = body.embed_images !== false;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        provider: { id: "prov_001", name: "Dr. Jane Smith" },
        markdown_path: REPORT_PATH,
        pdf_path: reportSummary.pdf_path,
        html_path: reportSummary.html_path,
        warning: null,
        symptom_count: 1,
        generated: "2026-12-17T16:00:00",
        title: reportSummary.title,
        disclaimer: reportSummary.disclaimer,
        embedded_images: embed ? 1 : 0,
        skipped_images: [],
      }),
    });
  });

  await page.route("**/api/reports", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ reports: generated ? [reportSummary] : [] }),
    });
  });

  await page.goto("/reports");
  await expect(page.getByRole("heading", { name: "Dr. Jane Smith" })).toBeVisible();
  const embedToggle = page.getByRole("checkbox", {
    name: /Embed linked photos in the PDF and offline HTML/,
  });
  await expect(embedToggle).toBeChecked();
  await page.getByRole("button", { name: "Generate update report for Dr. Jane Smith" }).click();

  await expect(page.getByText("Report ready for Dr. Jane Smith")).toBeVisible();
  await expect(page.getByText("(offline HTML)")).toBeVisible();
  await expect(page.getByText("Embedded 1 photo in the PDF and offline HTML.")).toBeVisible();
  await expect(page.getByText("offline HTML ready")).toBeVisible();
  expect(generateBodies[0]).toEqual({ embed_images: true });

  // Per-report toggle: turning it off sends embed_images=false.
  await embedToggle.uncheck();
  await page.getByRole("button", { name: "Generate update report for Dr. Jane Smith" }).click();
  await expect.poll(() => generateBodies.length).toBe(2);
  expect(generateBodies[1]).toEqual({ embed_images: false });
  await expect(page.getByText("Embedded 1 photo in the PDF and offline HTML.")).toBeHidden();

  const openLink = page.getByRole("link", { name: /Open report for Dr\. Jane Smith in Exam Room Mode/ });
  await expect(openLink).toBeVisible();
  expect(await openLink.getAttribute("href")).toContain("/exam?path=");
});

test("exam room renders the report, toggles scripts, and offers the offline HTML button", async ({
  page,
}) => {
  await mockSignedIn(page);
  await page.route(/\/api\/reports\/content\?/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(REPORT_CONTENT),
    });
  });

  await page.goto(`/exam?path=${encodeURIComponent(REPORT_PATH)}`);
  await expect(page.getByRole("heading", { name: "Exam Room Mode" })).toBeVisible();
  await expect(page.getByText("Tingling in left fingers and flushed cheeks")).toBeVisible();
  await expect(page.getByRole("button", { name: "Open PDF" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Open offline HTML" })).toBeVisible();

  await page.getByRole("button", { name: "Advocacy & Charting Scripts" }).click();
  const dialog = page.getByRole("dialog", { name: "Advocacy and charting scripts" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("Read this aloud")).toBeVisible();
  await expect(
    dialog.getByText("Could the symptoms be related to the medication change?"),
  ).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
});

test("exam room falls back to the cached report when the Hub is unreachable", async ({
  page,
}) => {
  await mockSignedIn(page);

  let reachable = true;
  await page.route(/\/api\/reports\/content\?/, async (route) => {
    if (!reachable) {
      await route.abort();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(REPORT_CONTENT),
    });
  });

  await page.goto(`/exam?path=${encodeURIComponent(REPORT_PATH)}`);
  await expect(page.getByText("Tingling in left fingers and flushed cheeks")).toBeVisible();

  reachable = false;
  await page.reload();
  await expect(page.getByText(/Offline — showing report cached/)).toBeVisible();
  await expect(page.getByText("Tingling in left fingers and flushed cheeks")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try reconnecting" })).toBeVisible();
});

test("passcode-locked cache encrypts reports, prompts to unlock, falls back to the Hub, and clears", async ({
  page,
}) => {
  await mockSignedIn(page);

  let reachable = true;
  await page.route(/\/api\/reports\/content\?/, async (route) => {
    if (!reachable) {
      await route.abort();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(REPORT_CONTENT),
    });
  });

  const storageSnapshot = () =>
    page.evaluate(() => {
      const out: Record<string, string> = {};
      for (let i = 0; i < window.localStorage.length; i += 1) {
        const key = window.localStorage.key(i);
        if (key) out[key] = window.localStorage.getItem(key) ?? "";
      }
      return out;
    });

  await page.goto(`/exam?path=${encodeURIComponent(REPORT_PATH)}`);
  await expect(page.getByText("Tingling in left fingers and flushed cheeks")).toBeVisible();
  await expect(
    page.getByRole("button", { name: /Offline cache unencrypted/i }),
  ).toBeVisible();

  // Enable the passcode lock from the cache settings drawer.
  await page.getByRole("button", { name: /Offline cache unencrypted/i }).click();
  const panel = page.getByRole("dialog", { name: "Offline cache settings" });
  await expect(panel).toBeVisible();
  await panel.getByLabel("New cache passcode").fill("1234");
  await panel.getByLabel("Confirm passcode").fill("1234");
  await panel.getByRole("button", { name: "Set passcode" }).click();
  await expect(panel.getByText("Passcode set — cached reports are now encrypted.")).toBeVisible();
  await panel.getByRole("button", { name: "Close" }).click();

  await expect(page.getByRole("button", { name: /Offline cache unlocked/i })).toBeVisible();

  // Stored reports are AES-GCM ciphertext now, not plaintext Markdown.
  const locked = await storageSnapshot();
  const entryKeys = Object.keys(locked).filter((k) => k.startsWith("healthvault-exam-report:"));
  expect(entryKeys.length).toBeGreaterThan(0);
  for (const k of entryKeys) {
    expect(locked[k]).not.toContain("Tingling");
    const envelope = JSON.parse(locked[k]) as { v: number; enc: string; iv: string; data: string };
    expect(envelope.v).toBe(1);
    expect(envelope.enc).toBe("AES-GCM");
    expect(envelope.iv).toBeTruthy();
    expect(envelope.data).toBeTruthy();
  }
  expect(locked["healthvault-exam-cache-lock"]).toContain("PBKDF2-SHA256");
  expect(locked["healthvault-exam-cache-lock"]).not.toContain("1234");

  // A reload locks the cache again, but the Hub report still loads while reachable.
  await page.reload();
  await expect(page.getByText("Tingling in left fingers and flushed cheeks")).toBeVisible();
  await expect(page.getByRole("button", { name: /Offline cache locked/i })).toBeVisible();
  const prompt = page.getByRole("region", { name: "Unlock offline cache" });
  await expect(prompt).toBeVisible();

  // With the Hub unreachable and the cache locked, the report falls back to the
  // unlock prompt instead of showing plaintext.
  reachable = false;
  await page.reload();
  await expect(prompt).toBeVisible();
  await expect(page.getByText("Tingling in left fingers and flushed cheeks")).toBeHidden();
  await expect(
    page.getByText(/The Hub is unreachable and the offline cache is locked/),
  ).toBeVisible();

  await prompt.getByLabel("Cache passcode").fill("9999");
  await prompt.getByRole("button", { name: "Unlock cache" }).click();
  await expect(prompt.getByText("Wrong passcode.")).toBeVisible();

  await prompt.getByLabel("Cache passcode").fill("1234");
  await prompt.getByRole("button", { name: "Unlock cache" }).click();
  await expect(page.getByText("Tingling in left fingers and flushed cheeks")).toBeVisible();
  await expect(page.getByText(/Offline — showing report cached/)).toBeVisible();
  await expect(page.getByRole("button", { name: /Offline cache unlocked/i })).toBeVisible();
  await expect(prompt).toBeHidden();

  // Clear cached reports, then remove the passcode lock.
  await page.getByRole("button", { name: /Offline cache unlocked/i }).click();
  await expect(panel).toBeVisible();
  await panel.getByRole("button", { name: "Clear cached reports" }).click();
  await expect(panel.getByText("Cleared 1 cached report.")).toBeVisible();
  const cleared = await storageSnapshot();
  expect(
    Object.keys(cleared).filter((k) => k.startsWith("healthvault-exam-report:")),
  ).toHaveLength(0);

  await panel.getByRole("button", { name: "Remove passcode" }).click();
  await expect(panel.getByText(/Passcode removed/)).toBeVisible();
  await panel.getByRole("button", { name: "Close" }).click();
  await expect(
    page.getByRole("button", { name: /Offline cache unencrypted/i }),
  ).toBeVisible();
  expect((await storageSnapshot())["healthvault-exam-cache-lock"]).toBeUndefined();
});

test("header search shows highlighted snippets and opens a result in the Mind Map drawer", async ({
  page,
}) => {
  await mockSignedIn(page);

  const searchCalls: string[] = [];
  await page.route(/\/api\/search\?/, async (route, request) => {
    searchCalls.push(request.url());
    const url = new URL(request.url());
    const q = url.searchParams.get("q") ?? "";
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        query: q,
        terms: q.toLowerCase().split(/\s+/).filter(Boolean),
        total: 1,
        truncated: false,
        counts: { symptom: 1, medication: 0, provider: 0, research: 0 },
        results: [
          {
            id: "sym_001",
            type: "symptom",
            title: "Tingling in left fingers",
            path: "01_Symptoms/2026-12-17-1430-tingling.md",
            snippet: "Tingling in left fingers and flushed cheeks after lunch",
            highlights: [{ start: 0, end: 8 }],
          },
        ],
      }),
    });
  });

  await page.route("**/api/graph", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ nodes: [], edges: [] }),
    });
  });
  await page.route("**/api/graph/node/sym_001", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "sym_001",
        type: "symptom",
        label: "Tingling in left fingers",
        path: "01_Symptoms/2026-12-17-1430-tingling.md",
        body: "Raw symptom body",
        meta: {
          date: "2026-12-17T14:30:00",
          severity: 6,
          body_systems: ["neurological"],
        },
        edges: [],
        related: [],
      }),
    });
  });

  await page.goto("/capture");
  await page.getByRole("searchbox", { name: "Search notes" }).fill("tingling");
  await page.getByRole("button", { name: "Search", exact: true }).click();

  await expect(page).toHaveURL(/\/search\?q=tingling$/);
  await expect(page.getByRole("heading", { name: "Search" })).toBeVisible();
  await expect(page.getByText(/1 result for/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Tingling in left fingers" })).toBeVisible();
  await expect(page.locator("mark")).toHaveText("Tingling");
  expect(searchCalls.length).toBeGreaterThan(0);
  expect(new URL(searchCalls[0]).searchParams.get("q")).toBe("tingling");

  const openLink = page.getByRole("link", {
    name: /Open Tingling in left fingers in the Mind Map/i,
  });
  await expect(openLink).toHaveAttribute("href", "/?node=sym_001");
  await openLink.click();

  await expect(page).toHaveURL(/\/\?node=sym_001$/);
  await expect(page.getByText("Raw symptom body")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Tingling in left fingers" })).toBeVisible();
});

test("reports page imports from calendar, exports visits .ics, and keeps the ICS fallback", async ({
  page,
}) => {
  await mockSignedIn(page);

  await page.route("**/api/providers", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ providers: [PROVIDER] }),
    });
  });
  await page.route("**/api/reports", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ reports: [] }),
    });
  });

  const caldavBodies: unknown[] = [];
  await page.route("**/api/calendar/caldav/import", async (route, request) => {
    caldavBodies.push(request.postDataJSON());
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        events: 3,
        providers_updated: 1,
        updated: [{ path: "05_Providers/dr-jane-smith.md", next_visit: "2026-12-22" }],
        skipped_ambiguous: 0,
      }),
    });
  });

  let icsBody: Record<string, unknown> | null = null;
  await page.route("**/api/calendar/import", async (route, request) => {
    icsBody = request.postDataJSON() as Record<string, unknown>;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        events: 2,
        providers_updated: 1,
        updated: [],
        skipped_ambiguous: 0,
      }),
    });
  });

  let exportCalls = 0;
  await page.route("**/api/calendar/export/visits.ics", async (route) => {
    exportCalls += 1;
    await route.fulfill({
      status: 200,
      contentType: "text/calendar; charset=utf-8",
      body:
        "BEGIN:VCALENDAR\r\n" +
        "BEGIN:VEVENT\r\nUID:1\r\nSUMMARY:Dr. Jane Smith — next visit\r\nEND:VEVENT\r\n" +
        "BEGIN:VEVENT\r\nUID:2\r\nSUMMARY:Dr. Jane Smith — last visit\r\nEND:VEVENT\r\n" +
        "END:VCALENDAR\r\n",
    });
  });

  await page.goto("/reports");
  await expect(page.getByRole("heading", { name: "Upcoming providers" })).toBeVisible();

  await page.getByRole("button", { name: "Import from calendar" }).click();
  await expect(page.getByText("Imported 3 calendar events; updated 1 provider.")).toBeVisible();
  expect(caldavBodies[0]).toEqual({});

  await page.setInputFiles("#ics-file-input", {
    name: "calendar.ics",
    mimeType: "text/calendar",
    buffer: Buffer.from("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"),
  });
  await page.getByRole("button", { name: "Import ICS file" }).click();
  await expect(page.getByText("Imported 2 calendar events; updated 1 provider.")).toBeVisible();
  expect(icsBody).not.toBeNull();
  expect((icsBody as Record<string, unknown>).ics).toContain("BEGIN:VCALENDAR");

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export visits (.ics)" }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("healthvault-visits.ics");
  expect(exportCalls).toBe(1);
  await expect(
    page.getByText("Exported 2 visit dates to healthvault-visits.ics."),
  ).toBeVisible();
});

test("exam room reading controls persist text size and high contrast", async ({ page }) => {
  await mockSignedIn(page);
  await page.route(/\/api\/reports\/content\?/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(REPORT_CONTENT),
    });
  });

  await page.goto(`/exam?path=${encodeURIComponent(REPORT_PATH)}`);
  const article = page.locator("article");
  await expect(article).toBeVisible();
  await expect(page.getByText("100%", { exact: true })).toBeVisible();
  expect(await article.evaluate((el) => window.getComputedStyle(el).fontSize)).toBe("16px");

  const decrease = page.getByRole("button", { name: "Decrease text size" });
  const increase = page.getByRole("button", { name: "Increase text size" });
  const reset = page.getByRole("button", { name: "Reset text size to 100%" });

  await increase.click();
  await expect(page.getByText("115%", { exact: true })).toBeVisible();
  expect(await article.evaluate((el) => window.getComputedStyle(el).fontSize)).toBe("18px");
  expect(
    await page.evaluate(() => window.localStorage.getItem("healthvault-exam-text-size")),
  ).toBe("2");

  await increase.click();
  await increase.click();
  await expect(page.getByText("150%", { exact: true })).toBeVisible();
  await expect(increase).toBeDisabled();
  expect(await article.evaluate((el) => window.getComputedStyle(el).fontSize)).toBe("24px");

  const contrast = page.getByRole("button", { name: "High contrast mode" });
  await expect(contrast).toHaveAttribute("aria-pressed", "false");
  await contrast.click();
  await expect(contrast).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("High contrast: on")).toBeVisible();
  expect(
    await page.evaluate(() => window.localStorage.getItem("healthvault-exam-high-contrast")),
  ).toBe("true");
  expect(await article.evaluate((el) => window.getComputedStyle(el).color)).toBe(
    "rgb(0, 0, 0)",
  );
  expect(await article.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(255, 255, 255)",
  );

  // Scripts drawer uses the same scaled size and high-contrast surface.
  await page.getByRole("button", { name: "Advocacy & Charting Scripts" }).click();
  const dialog = page.getByRole("dialog", { name: "Advocacy and charting scripts" });
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveClass(/exam-scripts-drawer/);
  expect(await dialog.evaluate((el) => window.getComputedStyle(el).fontSize)).toBe("24px");
  await page.keyboard.press("Escape");

  // Persisted per device across reload.
  await page.reload();
  await expect(page.getByText("150%", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "High contrast mode" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(
    await page.locator("article").evaluate((el) => window.getComputedStyle(el).fontSize),
  ).toBe("24px");

  await reset.click();
  await expect(page.getByText("100%", { exact: true })).toBeVisible();
  expect(
    await page.locator("article").evaluate((el) => window.getComputedStyle(el).fontSize),
  ).toBe("16px");
  await decrease.click();
  await expect(page.getByText("90%", { exact: true })).toBeVisible();
  await expect(decrease).toBeDisabled();
});

test("timeline screen charts severity and medication changes with range states", async ({
  page,
}) => {
  await mockSignedIn(page);

  const timelineFixture = {
    months: 6,
    start: "2026-06-17T12:00:00",
    end: "2026-12-17T12:00:00",
    symptom_count: 2,
    medication_change_count: 1,
    severity_points: [
      { id: "sym_old", date: "2026-08-01T09:00:00", severity: 4 },
      { id: "sym_new", date: "2026-12-01T09:00:00", severity: 6 },
    ],
    medication_markers: [
      {
        id: "med_001",
        date: "2026-10-05T09:00:00",
        label: "TestMed 25mg: Increased to 25mg",
      },
    ],
    entries: [
      {
        id: "sym_old",
        type: "symptom",
        date: "2026-08-01T09:00:00",
        severity: 4,
        title: "Older symptom",
        snippet: "Older symptom details",
        path: "01_Symptoms/old.md",
      },
      {
        id: "med_001",
        type: "medication",
        date: "2026-10-05T09:00:00",
        severity: null,
        title: "TestMed 25mg",
        snippet: "Increased to 25mg — partial relief",
        path: "02_Medications/test-med.md",
      },
      {
        id: "sym_new",
        type: "symptom",
        date: "2026-12-01T09:00:00",
        severity: 6,
        title: "Tingling in left fingers",
        snippet: "Tingling in left fingers and flushed cheeks",
        path: "01_Symptoms/new.md",
      },
    ],
  };

  const requested: number[] = [];
  let fail12 = true;
  await page.route(/\/api\/timeline\?/, async (route, request) => {
    const url = new URL(request.url());
    const months = Number(url.searchParams.get("months") ?? "6");
    requested.push(months);
    if (months === 3) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          months: 3,
          start: "2026-09-17T12:00:00",
          end: "2026-12-17T12:00:00",
          symptom_count: 0,
          medication_change_count: 0,
          severity_points: [],
          medication_markers: [],
          entries: [],
        }),
      });
      return;
    }
    if (months === 12 && fail12) {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Timeline unavailable" }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ...timelineFixture, months }),
    });
  });

  await page.route("**/api/graph", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ nodes: [], edges: [] }),
    });
  });
  await page.route("**/api/graph/node/sym_new", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "sym_new",
        type: "symptom",
        label: "Tingling in left fingers",
        path: "01_Symptoms/new.md",
        body: "Raw symptom body",
        meta: {
          date: "2026-12-01T09:00:00",
          severity: 6,
          body_systems: ["neurological"],
        },
        edges: [],
        related: [],
      }),
    });
  });

  await page.goto("/timeline");
  await expect(page.getByRole("heading", { name: "Symptom timeline" })).toBeVisible();
  await expect(page.getByRole("button", { name: "6 months" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const searchLink = page.getByRole("link", { name: "Open in search" });
  await expect(searchLink).toHaveAttribute("href", "/search");

  await expect(page.getByTestId("timeline-chart")).toBeVisible();
  await expect(page.getByTestId("severity-point-label")).toHaveCount(2);
  await expect(page.getByTestId("med-marker")).toHaveCount(1);
  await expect(page.getByRole("heading", { name: "Tingling in left fingers" })).toBeVisible();
  await expect(page.getByText("TestMed 25mg")).toBeVisible();

  await page
    .getByRole("button", { name: "Show details for Tingling in left fingers" })
    .click();
  await expect(page.getByText("Tingling in left fingers and flushed cheeks")).toBeVisible();

  // 3-month range: empty state.
  await page.getByRole("button", { name: "3 months" }).click();
  await expect(
    page.getByText("No symptoms or medication changes in the last 3 months."),
  ).toBeVisible();

  // 12-month range: error state, then Try again succeeds.
  await page.getByRole("button", { name: "12 months" }).click();
  await expect(page.getByText("Timeline unavailable")).toBeVisible();
  fail12 = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: "Tingling in left fingers" })).toBeVisible();
  expect(requested).toEqual(expect.arrayContaining([6, 3, 12]));
  expect(requested.filter((m) => m === 12).length).toBe(2);

  // Entry opens the matching note in the Mind Map drawer.
  await page
    .getByRole("link", { name: "Open Tingling in left fingers in the Mind Map" })
    .click();
  await expect(page).toHaveURL(/\/\?node=sym_new$/);
  await expect(page.getByText("Raw symptom body")).toBeVisible();
});

test("emergency wallet card renders vault data, warnings, edit links and print", async ({
  page,
}) => {
  await mockSignedIn(page);
  await page.addInitScript(() => {
    (window as unknown as { __printed?: number }).__printed = 0;
    window.print = () => {
      const w = window as unknown as { __printed?: number };
      w.__printed = (w.__printed ?? 0) + 1;
    };
  });

  await page.route("**/api/card", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        generated_at: "2026-12-17T12:00:00",
        vault_name: "HealthVault",
        medications: [
          {
            id: "med_001",
            name: "TestMed",
            dosage: "25mg",
            frequency: "Daily AM",
            edit_path: "02_Medications/test-med.md",
          },
        ],
        allergies: ["penicillin", "latex"],
        emergency_contacts: [
          {
            name: "Alex Doe",
            relation: "Partner",
            phone: "+1 555 0199",
            edit_path: "_system/emergency_contacts.md",
          },
        ],
        contacts_exists: true,
        contacts_path: "_system/emergency_contacts.md",
        providers: [
          {
            id: "prov_002",
            name: "Dr. Alex Smith",
            phone: "",
            edit_path: "05_Providers/dr-alex-smith.md",
          },
        ],
        warnings: ["Provider phone missing: Dr. Alex Smith."],
        disclaimer: "Patient-reported — not a medical diagnosis.",
      }),
    });
  });

  await page.goto("/card");
  await expect(page.getByRole("heading", { name: "Emergency wallet card" })).toBeVisible();
  const card = page.locator(".wallet-card");
  await expect(card).toBeVisible();
  await expect(card.getByText("Emergency health card")).toBeVisible();
  await expect(card.getByText("TestMed", { exact: true })).toBeVisible();
  await expect(card.getByText(/25mg/)).toBeVisible();
  await expect(card.getByText("penicillin", { exact: true })).toBeVisible();
  await expect(card.getByText("latex", { exact: true })).toBeVisible();
  await expect(card.getByText(/Alex Doe/)).toBeVisible();
  await expect(card.getByText(/\+1 555 0199/)).toBeVisible();
  await expect(card.getByText("Dr. Alex Smith", { exact: true })).toBeVisible();
  await expect(card.getByText(/phone not recorded/)).toBeVisible();
  await expect(card.getByText("Patient-reported — not a medical diagnosis.")).toBeVisible();
  await expect(card.locator("svg.wallet-cross")).toBeVisible();

  await expect(page.getByText("Some fields are missing")).toBeVisible();
  await expect(page.getByText("Provider phone missing: Dr. Alex Smith.")).toBeVisible();

  const contactsLink = page.getByRole("link", { name: "Edit Emergency contacts in Obsidian" });
  await expect(contactsLink).toHaveAttribute(
    "href",
    "obsidian://open?vault=HealthVault&file=_system/emergency_contacts",
  );
  const providerLink = page.getByRole("link", { name: "Edit Provider: Dr. Alex Smith in Obsidian" });
  await expect(providerLink).toHaveAttribute(
    "href",
    "obsidian://open?vault=HealthVault&file=05_Providers/dr-alex-smith",
  );

  await page.getByRole("button", { name: "Print / Save PDF" }).click();
  expect(await page.evaluate(() => (window as unknown as { __printed?: number }).__printed)).toBe(1);

  // Print layout hides page chrome and keeps the card on an 8.5×11 page with two columns.
  await page.emulateMedia({ media: "print" });
  await expect(page.locator("body > header")).toBeHidden();
  await expect(card).toBeVisible();
  const gridCols = await page
    .locator(".wallet-grid")
    .evaluate((el) => window.getComputedStyle(el).gridTemplateColumns);
  expect(gridCols.split(" ").length).toBe(2);
});

test("idle auto-lock is configurable, warns, resets on activity, locks the cache and signs out", async ({
  page,
}) => {
  await page.clock.install();

  let signedIn = true;
  const logoutCalls: number[] = [];
  await page.route("**/api/auth/session", async (route, request) => {
    if (request.method() === "POST") {
      signedIn = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(SIGNED_IN_STATUS),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(
        signedIn
          ? SIGNED_IN_STATUS
          : {
              authenticated: false,
              method: null,
              token_configured: true,
              expired: false,
              reason: "missing",
              expires_at: null,
            },
      ),
    });
  });
  await page.route("**/api/auth/logout", async (route) => {
    logoutCalls.push(Date.now());
    signedIn = false;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ signed_out: true, authenticated: false }),
    });
  });
  await page.route(/\/api\/reports\/content\?/, async (route) => {
    if (!signedIn) {
      await route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({
          detail: "Missing or invalid HealthVault session or token.",
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(REPORT_CONTENT),
    });
  });

  await page.goto(`/exam?path=${encodeURIComponent(REPORT_PATH)}`);
  await expect(page.getByRole("heading", { name: "Exam Room Mode" })).toBeVisible();

  const warningText = "Auto-lock in 1 minute — tap or type to stay signed in.";

  // Optional: disabled by default, so no warning or lock after a long idle time.
  await page.clock.fastForward(10 * 60_000);
  await expect(page.getByText(warningText)).toBeHidden();
  expect(logoutCalls).toHaveLength(0);

  // Configure a passcode (to prove the cache key locks) and a 2-minute idle timeout.
  await page.getByRole("button", { name: /Offline cache unencrypted/i }).click();
  const panel = page.getByRole("dialog", { name: "Offline cache settings" });
  await expect(panel).toBeVisible();
  await panel.getByLabel("New cache passcode").fill("1234");
  await panel.getByLabel("Confirm passcode").fill("1234");
  await panel.getByRole("button", { name: "Set passcode" }).click();
  await expect(
    panel.getByText("Passcode set — cached reports are now encrypted."),
  ).toBeVisible();
  await expect(panel.getByLabel("Enable idle auto-lock")).not.toBeChecked();
  await panel.getByLabel("Enable idle auto-lock").check();
  await panel.getByLabel("Auto-lock timeout").selectOption("2");
  await panel.getByRole("button", { name: "Close" }).click();

  // Warns one minute before locking.
  await page.clock.fastForward(60_000);
  await expect(page.getByText(warningText)).toBeVisible();
  await expect(page.getByRole("button", { name: "Stay signed in" })).toBeVisible();

  // Activity resets the timer.
  await page.getByRole("button", { name: "Stay signed in" }).click();
  await expect(page.getByText(warningText)).toBeHidden();
  await page.clock.fastForward(30_000);
  await expect(page.getByText(warningText)).toBeHidden();
  await page.clock.fastForward(30_000);
  await expect(page.getByText(warningText)).toBeVisible();

  // Two idle minutes: locks the offline cache key, logs out and shows sign-in.
  await page.clock.fastForward(60_000);
  await expect.poll(() => logoutCalls.length).toBe(1);
  await expect(
    page.getByRole("button", { name: /Sign in to HealthVault/i }),
  ).toBeVisible();
  await expect(page.getByText("Offline cache locked")).toBeVisible();
});

test("idle auto-lock defers until an active report generation finishes", async ({ page }) => {
  await page.clock.install();
  await page.addInitScript(() => {
    window.localStorage.setItem(
      "healthvault-idle-lock",
      JSON.stringify({ enabled: true, minutes: 2 }),
    );
  });

  let signedIn = true;
  let logoutCount = 0;
  await page.route("**/api/auth/session", async (route, request) => {
    if (request.method() === "POST") {
      signedIn = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(SIGNED_IN_STATUS),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(
        signedIn
          ? SIGNED_IN_STATUS
          : {
              authenticated: false,
              method: null,
              token_configured: true,
              expired: false,
              reason: "missing",
              expires_at: null,
            },
      ),
    });
  });
  await page.route("**/api/auth/logout", async (route) => {
    logoutCount += 1;
    signedIn = false;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ signed_out: true, authenticated: false }),
    });
  });
  await page.route("**/api/providers", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ providers: [PROVIDER] }),
    });
  });
  await page.route("**/api/reports", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ reports: [] }),
    });
  });

  let release: (() => void) | null = null;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/reports/generate/prov_001", async (route) => {
    await gate;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        provider: { id: "prov_001", name: "Dr. Jane Smith" },
        markdown_path: REPORT_PATH,
        pdf_path: null,
        html_path: null,
        warning: null,
        symptom_count: 1,
        generated: "2026-12-17T16:00:00",
        title: "Patient-Reported Symptom Summary & Clinical Terminology Reference",
        disclaimer:
          "Patient-Reported Symptom Summary & Clinical Terminology Reference — not a medical diagnosis.",
      }),
    });
  });

  await page.goto("/reports");
  await expect(page.getByRole("heading", { name: "Dr. Jane Smith" })).toBeVisible();
  await page.getByRole("button", { name: "Generate update report for Dr. Jane Smith" }).click();

  // Idle timeout passes while generation is still in flight.
  await page.clock.fastForward(60_000);
  await expect(
    page.getByText("Auto-lock in 1 minute — tap or type to stay signed in."),
  ).toBeVisible();
  await page.clock.fastForward(60_000);
  expect(logoutCount).toBe(0);

  // Finishing generation releases the inhibitor and the pending lock runs.
  release?.();
  await expect.poll(() => logoutCount).toBe(1);
  await expect(
    page.getByRole("button", { name: /Sign in to HealthVault/i }),
  ).toBeVisible();
});

test("theme toggle switches light, dark and follows the system, persisted per device", async ({
  page,
}) => {
  await mockSignedIn(page);
  await page.emulateMedia({ colorScheme: "light" });

  await page.goto("/capture");
  await expect(page.getByRole("heading", { name: "Quick Brain-Dump Logger" })).toBeVisible();

  const html = page.locator("html");
  const bodyBg = () =>
    page.evaluate(() => window.getComputedStyle(document.body).backgroundColor);

  const themeSelect = page.getByLabel("Theme");
  await expect(themeSelect).toBeVisible();
  await expect(themeSelect).toHaveValue("system");
  const box = await themeSelect.boundingBox();
  expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);

  // Follow system: the OS colour scheme decides.
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect.poll(bodyBg).toBe("rgb(11, 18, 32)");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(html).toHaveAttribute("data-theme", "light");
  await expect.poll(bodyBg).toBe("rgb(248, 250, 252)");

  // Dark: chosen explicitly and remembered across reloads.
  await themeSelect.selectOption("dark");
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect.poll(bodyBg).toBe("rgb(11, 18, 32)");
  expect(await page.evaluate(() => window.localStorage.getItem("healthvault-theme"))).toBe(
    "dark",
  );

  await page.reload();
  await expect(page.getByRole("heading", { name: "Quick Brain-Dump Logger" })).toBeVisible();
  await expect(page.getByLabel("Theme")).toHaveValue("dark");
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect.poll(bodyBg).toBe("rgb(11, 18, 32)");

  // Light: chosen explicitly, even while the OS is dark.
  await page.emulateMedia({ colorScheme: "dark" });
  await page.getByLabel("Theme").selectOption("light");
  await expect(html).toHaveAttribute("data-theme", "light");
  await expect.poll(bodyBg).toBe("rgb(248, 250, 252)");
  expect(await page.evaluate(() => window.localStorage.getItem("healthvault-theme"))).toBe(
    "light",
  );

  // Back to following the system.
  await page.getByLabel("Theme").selectOption("system");
  await expect(html).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(() => window.localStorage.getItem("healthvault-theme"))).toBe(
    "system",
  );
});

test("dark theme colors the navigation, Mind Map, Reports, Timeline, Capture and Search", async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("healthvault-theme", "dark");
  });
  await mockSignedIn(page);

  await page.route("**/api/graph", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        nodes: [{ id: "sym_1", type: "symptom", label: "Tingling in left fingers" }],
        edges: [],
        generated_at: "2026-12-17T16:00:00",
        stale: false,
        counts: {
          nodes: 1,
          edges: 0,
          by_type: { symptom: 1 },
          by_edge_type: {},
        },
      }),
    });
  });

  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("heading", { name: "Mind Map Explorer" })).toBeVisible();

  // Navigation and header surfaces use the dark palette.
  expect(
    await page
      .locator("body > header")
      .evaluate((el) => window.getComputedStyle(el).backgroundColor),
  ).toBe("rgba(30, 41, 59, 0.95)");
  expect(
    await page
      .getByRole("link", { name: "Reports", exact: true })
      .evaluate((el) => window.getComputedStyle(el).color),
  ).toBe("rgb(203, 213, 225)");

  // Mind Map surface and typed node.
  const node = page.locator(".health-node");
  await expect(node).toBeVisible();
  expect(await node.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(59, 28, 28)",
  );
  expect(await node.evaluate((el) => window.getComputedStyle(el).borderColor)).toBe(
    "rgb(248, 113, 113)",
  );
  expect(
    await page
      .locator(".react-flow")
      .locator("xpath=..")
      .evaluate((el) => window.getComputedStyle(el).backgroundColor),
  ).toBe("rgb(30, 41, 59)");

  // Reports panel surface.
  await page.route("**/api/providers", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ providers: [PROVIDER] }),
    });
  });
  await page.route("**/api/reports", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ reports: [] }),
    });
  });
  await page.goto("/reports");
  await expect(page.getByRole("heading", { name: "Upcoming providers" })).toBeVisible();
  expect(
    await page
      .locator("label")
      .filter({ hasText: "Embed linked photos" })
      .evaluate((el) => window.getComputedStyle(el).backgroundColor),
  ).toBe("rgb(30, 41, 59)");

  // Timeline chart panel and dark chart strokes.
  await page.route(/\/api\/timeline\?/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        months: 6,
        start: "2026-06-17T12:00:00",
        end: "2026-12-17T12:00:00",
        symptom_count: 1,
        medication_change_count: 0,
        severity_points: [{ id: "sym_1", date: "2026-12-01T09:00:00", severity: 6 }],
        medication_markers: [],
        entries: [],
      }),
    });
  });
  await page.goto("/timeline");
  await expect(page.getByTestId("timeline-chart")).toBeVisible();
  expect(
    await page.locator("figure").evaluate((el) => window.getComputedStyle(el).backgroundColor),
  ).toBe("rgb(30, 41, 59)");
  expect(
    await page
      .locator('[data-testid="timeline-chart"] line')
      .first()
      .evaluate((el) => window.getComputedStyle(el).stroke),
  ).toBe("rgb(51, 65, 85)");

  // Capture form inputs are dark, not browser-default white.
  await page.goto("/capture");
  const textInput = page.getByLabel("What's going on?");
  await expect(textInput).toBeVisible();
  expect(await textInput.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(15, 23, 42)",
  );
  expect(await textInput.evaluate((el) => window.getComputedStyle(el).color)).toBe(
    "rgb(226, 232, 240)",
  );

  // Search highlights stay readable on the dark palette.
  await page.route(/\/api\/search\?/, async (route, request) => {
    const q = new URL(request.url()).searchParams.get("q") ?? "";
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        query: q,
        terms: q.toLowerCase().split(/\s+/).filter(Boolean),
        total: 1,
        truncated: false,
        counts: { symptom: 1, medication: 0, provider: 0, research: 0 },
        results: [
          {
            id: "sym_1",
            type: "symptom",
            title: "Tingling in left fingers",
            path: "01_Symptoms/2026-12-17-1430-tingling.md",
            snippet: "Tingling in left fingers and flushed cheeks after lunch",
            highlights: [{ start: 0, end: 8 }],
          },
        ],
      }),
    });
  });
  await page.goto("/search?q=tingling");
  await expect(page.getByRole("heading", { name: "Tingling in left fingers" })).toBeVisible();
  expect(
    await page
      .locator("mark")
      .first()
      .evaluate((el) => window.getComputedStyle(el).backgroundColor),
  ).toBe("rgb(133, 77, 14)");
});

test("dark theme keeps Exam Room high contrast and printed wallet card black-on-white", async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("healthvault-theme", "dark");
  });
  await mockSignedIn(page);
  await page.route(/\/api\/reports\/content\?/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(REPORT_CONTENT),
    });
  });

  await page.goto(`/exam?path=${encodeURIComponent(REPORT_PATH)}`);
  await expect(page.getByRole("heading", { name: "Exam Room Mode" })).toBeVisible();
  const article = page.locator("article");
  await expect(article).toBeVisible();
  expect(await article.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(30, 41, 59)",
  );
  expect(await article.evaluate((el) => window.getComputedStyle(el).color)).toBe(
    "rgb(226, 232, 240)",
  );

  // The scripts drawer follows the dark palette too.
  await page.getByRole("button", { name: "Advocacy & Charting Scripts" }).click();
  const dialog = page.getByRole("dialog", { name: "Advocacy and charting scripts" });
  await expect(dialog).toBeVisible();
  expect(await dialog.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(30, 41, 59)",
  );
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  // High-contrast mode still forces black-on-white in dark theme.
  const contrast = page.getByRole("button", { name: "High contrast mode" });
  await contrast.click();
  await expect(contrast).toHaveAttribute("aria-pressed", "true");
  expect(await article.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(255, 255, 255)",
  );
  expect(await article.evaluate((el) => window.getComputedStyle(el).color)).toBe(
    "rgb(0, 0, 0)",
  );
  await contrast.click();
  await expect(contrast).toHaveAttribute("aria-pressed", "false");
  expect(await article.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(30, 41, 59)",
  );

  // Wallet card: dark on screen, black-on-white when printed.
  await page.route("**/api/card", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        generated_at: "2026-12-17T12:00:00",
        vault_name: "HealthVault",
        medications: [
          {
            id: "med_001",
            name: "TestMed",
            dosage: "25mg",
            frequency: "Daily AM",
            edit_path: "02_Medications/test-med.md",
          },
        ],
        allergies: ["penicillin"],
        emergency_contacts: [
          {
            name: "Alex Doe",
            relation: "Partner",
            phone: "+1 555 0199",
            edit_path: "_system/emergency_contacts.md",
          },
        ],
        contacts_exists: true,
        contacts_path: "_system/emergency_contacts.md",
        providers: [
          {
            id: "prov_002",
            name: "Dr. Alex Smith",
            phone: "+1 555 0134",
            edit_path: "05_Providers/dr-alex-smith.md",
          },
        ],
        warnings: [],
        disclaimer: "Patient-reported — not a medical diagnosis.",
      }),
    });
  });

  await page.goto("/card");
  await expect(page.getByRole("heading", { name: "Emergency wallet card" })).toBeVisible();
  const card = page.locator(".wallet-card");
  await expect(card).toBeVisible();
  expect(await card.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(11, 18, 32)",
  );
  expect(await card.locator("h2").evaluate((el) => window.getComputedStyle(el).color)).toBe(
    "rgb(248, 250, 252)",
  );

  await page.emulateMedia({ media: "print" });
  await expect(page.locator("body > header")).toBeHidden();
  expect(await card.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(255, 255, 255)",
  );
  expect(await card.locator("h2").evaluate((el) => window.getComputedStyle(el).color)).toBe(
    "rgb(0, 0, 0)",
  );
  expect(
    await card
      .locator("svg.wallet-cross rect")
      .first()
      .evaluate((el) => window.getComputedStyle(el).fill),
  ).toBe("rgb(220, 38, 38)");
});

test("adherence screen logs today's doses, switches Week/Month and charts 30 days", async ({
  page,
}) => {
  await mockSignedIn(page);

  const today = "2026-12-17";
  let todayStatus: "taken" | "skipped" | null = null;
  const checkinBodies: Record<string, unknown>[] = [];
  const periods: string[] = [];

  const chart = Array.from({ length: 30 }, (_, index) => {
    const d = new Date(Date.UTC(2026, 10, 18 + index));
    const date = d.toISOString().slice(0, 10);
    const percent = date === "2026-12-16" ? 100 : 0;
    return { date, taken: percent === 100 ? 1 : 0, expected: 1, percent };
  });
  const strip = (count: number) =>
    Array.from({ length: count }, (_, index) => {
      const d = new Date(Date.UTC(2026, 11, 17 - (count - 1 - index)));
      const date = d.toISOString().slice(0, 10);
      const status =
        date === "2026-12-16"
          ? "complete"
          : date === today
            ? todayStatus === "taken"
              ? "complete"
              : todayStatus === "skipped"
                ? "partial"
                : "pending"
            : "missed";
      return {
        date,
        status,
        taken: status === "complete" ? 1 : 0,
        skipped: status === "partial" ? 1 : 0,
        expected: 1,
      };
    });

  await page.route(/\/api\/adherence\?/, async (route, request) => {
    const period = new URL(request.url()).searchParams.get("period") ?? "week";
    periods.push(period);
    const stripDays = strip(period === "month" ? 30 : 7);
    const takenToday = todayStatus === "taken" ? 1 : 0;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        generated_at: "2026-12-17T12:00:00",
        today,
        period,
        start: stripDays[0].date,
        end: today,
        window_start: "2026-11-18",
        medications: [
          {
            id: "med_001",
            name: "TestMed",
            dosage: "25mg",
            frequency: "Daily AM",
            time_of_day: "Morning",
            today_status: todayStatus,
            today_at: todayStatus ? "2026-12-17T08:00:00" : null,
            edit_path: "02_Medications/test-med.md",
          },
        ],
        days: stripDays,
        chart: chart.map((point) =>
          point.date === today ? { ...point, taken: takenToday, percent: takenToday * 100 } : point,
        ),
        summaries: [
          {
            id: "med_001",
            name: "TestMed",
            dosage: "25mg",
            frequency: "Daily AM",
            taken: 1 + takenToday,
            skipped: 0,
            expected: 30,
            percent: Math.round(((1 + takenToday) / 30) * 100),
            edit_path: "02_Medications/test-med.md",
          },
        ],
      }),
    });
  });

  await page.route("**/api/adherence/checkin", async (route, request) => {
    const body = request.postDataJSON() as Record<string, unknown>;
    checkinBodies.push(body);
    todayStatus = body.status as "taken" | "skipped" | null;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        med_id: body.med_id,
        name: "TestMed",
        date: body.date,
        status: body.status,
      }),
    });
  });

  await page.goto("/adherence");
  await expect(page.getByRole("heading", { name: "Medication adherence" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Week" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("link", { name: "Open card" })).toHaveAttribute("href", "/card");

  // Today's row: time-of-day label and 44 px pill-shaped Taken/Skipped buttons.
  const row = page.locator('[data-testid="adherence-row-med_001"]');
  await expect(row).toBeVisible();
  await expect(row.getByText("Morning")).toBeVisible();
  const takenButton = row.getByRole("button", { name: "Taken: TestMed" });
  const skippedButton = row.getByRole("button", { name: "Skipped: TestMed" });
  await expect(takenButton).toHaveAttribute("aria-pressed", "false");
  expect((await takenButton.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect((await skippedButton.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);

  // Week strip: 7 days; completed day solid blue, missed day outlined red.
  await expect(page.locator('[data-testid="adherence-calendar"] li')).toHaveCount(7);
  const completeDay = page.locator('[data-testid="calendar-day-2026-12-16"]');
  expect(await completeDay.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(37, 99, 235)",
  );
  const missedDay = page.locator('[data-testid="calendar-day-2026-12-15"]');
  expect(await missedDay.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe(
    "rgb(255, 255, 255)",
  );
  expect(await missedDay.evaluate((el) => window.getComputedStyle(el).borderTopColor)).toBe(
    "rgb(239, 68, 68)",
  );

  // 30-day bar chart with percentage labels and per-medication summary.
  await expect(page.getByTestId("adherence-chart")).toBeVisible();
  await expect(page.locator('[data-testid="adherence-bar"]')).toHaveCount(30);
  await expect(page.locator('[data-testid="adherence-bar-label"]').last()).toHaveText("0");
  await expect(page.locator('[data-testid="adherence-summary-med_001"]')).toContainText("3%");

  // Taken logs a check-in and reflects the taken state.
  await takenButton.click();
  await expect.poll(() => checkinBodies.length).toBe(1);
  expect(checkinBodies[0]).toEqual({ med_id: "med_001", status: "taken", date: today });
  await expect(takenButton).toHaveAttribute("aria-pressed", "true");
  await expect(row.getByTestId("dose-status")).toContainText("Taken at");
  await expect(page.locator('[data-testid="adherence-bar-label"]').last()).toHaveText("100");

  // Tapping the active choice again clears the check-in.
  await row.getByRole("button", { name: "Taken: TestMed" }).click();
  await expect.poll(() => checkinBodies.length).toBe(2);
  expect(checkinBodies[1]).toEqual({ med_id: "med_001", status: null, date: today });
  await expect(row.getByRole("button", { name: "Taken: TestMed" })).toHaveAttribute(
    "aria-pressed",
    "false",
  );

  // Skipped logs the skipped state.
  await row.getByRole("button", { name: "Skipped: TestMed" }).click();
  await expect.poll(() => checkinBodies.length).toBe(3);
  expect(checkinBodies[2]).toEqual({ med_id: "med_001", status: "skipped", date: today });
  await expect(row.getByRole("button", { name: "Skipped: TestMed" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  // Month chip loads a 30-day calendar strip.
  await page.getByRole("button", { name: "Month" }).click();
  await expect(page.getByRole("button", { name: "Month" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.locator('[data-testid="adherence-calendar"] li')).toHaveCount(30);
  expect(periods).toEqual(expect.arrayContaining(["week", "month"]));
});

test("adherence screen shows empty states for no active medications and no logged doses", async ({
  page,
}) => {
  await mockSignedIn(page);
  let hasMeds = false;

  await page.route(/\/api\/adherence\?/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        generated_at: "2026-12-17T12:00:00",
        today: "2026-12-17",
        period: "week",
        start: "2026-12-11",
        end: "2026-12-17",
        window_start: "2026-11-18",
        medications: hasMeds
          ? [
              {
                id: "med_001",
                name: "TestMed",
                dosage: "25mg",
                frequency: "Daily AM",
                time_of_day: "Morning",
                today_status: null,
                today_at: null,
                edit_path: "02_Medications/test-med.md",
              },
            ]
          : [],
        days: hasMeds
          ? [{ date: "2026-12-17", status: "pending", taken: 0, skipped: 0, expected: 1 }]
          : [],
        chart: Array.from({ length: 30 }, () => ({
          date: "2026-12-17",
          taken: 0,
          expected: 0,
          percent: 0,
        })),
        summaries: hasMeds
          ? [
              {
                id: "med_001",
                name: "TestMed",
                dosage: "25mg",
                frequency: "Daily AM",
                taken: 0,
                skipped: 0,
                expected: 30,
                percent: 0,
                edit_path: "02_Medications/test-med.md",
              },
            ]
          : [],
      }),
    });
  });

  await page.goto("/adherence");
  await expect(page.getByText("No active medications to track yet")).toBeVisible();
  await expect(page.locator('[data-testid="adherence-row-med_001"]')).toBeHidden();

  // With an active medication but no check-ins, prompt to log the first dose.
  hasMeds = true;
  await page.reload();
  await expect(page.locator('[data-testid="adherence-row-med_001"]')).toBeVisible();
  await expect(page.getByTestId("adherence-empty")).toContainText("Log your first dose");
  await expect(page.getByTestId("adherence-chart")).toBeHidden();
});
