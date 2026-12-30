// Array order follows the owner's dark boards, 07–47. Each light pair is +45.
import { readFileSync } from "node:fs";
import process from "node:process";
import { URL } from "node:url";
import console from "node:console";
import assert from "node:assert/strict";
import { chromium } from "@playwright/test";
import { gzipSync } from "node:zlib";
export const screens = [
  "login",
  "login-states",
  "session-lifecycle",
  "auth-in-console",
  "overview",
  "explore",
  "run-detail",
  "sessions",
  "session-conversation",
  "session-timeline",
  "session-memories",
  "session-evidence",
  "session-raw",
  "memories",
  "memory-detail",
  "memory-retrievals",
  "memory-lineage",
  "memory-evidence",
  "agents",
  "agent-detail",
  "agent-sessions",
  "agent-memories",
  "agent-directive",
  "agent-config",
  "directives",
  "directive-detail",
  "policies",
  "evidence",
  "deliveries",
  "erasure-receipt",
  "audit-log",
  "platform",
  "coverage",
  "settings",
  "incidents",
  "drift",
  "budgets",
  "analytics",
  "providers",
  "mcp-tools",
  "access",
];
const url = new URL(process.env.REVIEW_URL || "http://127.0.0.1:3282").origin;
const browser = await chromium.launch();
try {
  const page = await browser.newPage({
    reducedMotion: "reduce",
    viewport: { width: 1440, height: 960 },
  });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (new URL(r.url()).origin !== url) errors.push(r.url());
  });
  page.on("response", (r) => {
    if (r.status() >= 400) errors.push(r.url());
  });
  const view = (id) => page.locator('[data-screen="' + id + '"]').waitFor();
  const click = (selector) => page.locator(selector).click();
  const text = (selector) => page.locator(selector).innerText();
  const go = async (id) => {
    await page.evaluate((key) => {
      globalThis.location.hash = key;
    }, id);
    await view(id.split("/")[0]);
  };
  const transfers = new Map();
  const pending = [];
  const measure = (r) => {
    if (r.ok() && /\.(css|js)$/.test(r.url()))
      pending.push(
        r.body().then((body) => transfers.set(r.url(), gzipSync(body).length)),
      );
  };
  page.on("response", measure);
  await page.goto(url + "/");
  assert.equal(await page.locator("footer a .social-mark").count(), 4);
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.locator("#decline-settings").waitFor();
  assert.deepEqual(await page.evaluate(() => Object.keys(globalThis.localStorage).filter(key=>key.startsWith("ibex-"))), []);
  await click("#decline-settings");
  await click("#theme");
  assert.equal(
    await page.evaluate(() =>
      globalThis.localStorage.getItem("ibex-theme"),
    ),
    null,
  );
  await page.reload();
  await page.locator("footer button").scrollIntoViewIfNeeded();
  await click("footer button");
  await click("#allow-settings");
  await click("#theme");
  await page.reload();
  await page.locator('html[data-theme="dark"]').waitFor();
  assert.equal(await page.locator(".preference-panel").count(), 0);
  await page.locator("footer button").scrollIntoViewIfNeeded();
  await click("footer button");
  await click("#decline-settings");
  assert.equal(
    await page.evaluate(() => globalThis.localStorage.getItem("ibex-density")),
    null,
  );
  assert.equal(
    await page.evaluate(() =>
      globalThis.localStorage.getItem("ibex-theme"),
    ),
    null,
  );
  await page.locator("footer button").scrollIntoViewIfNeeded();
  await click("footer button");
  await click("#allow-settings");
  assert.deepEqual(await page.context().cookies(), []);
  const prompts = new Set();
  for (const name of ["Claude Code", "Codex", "Cursor"]) {
    await page.getByRole("button", { name, exact: true }).click();
    assert.equal(await page.locator(".prompt:visible").count(), 0);
    for (const task of await page.locator(".task").all()) {
      await task.locator(".expand").click();
      await task.locator(".copy").click();
      const value = await page.evaluate(() =>
        globalThis.navigator.clipboard.readText(),
      );
      assert.equal(value, await task.locator(".prompt div").textContent());
      assert.match(value, /https:\/\/ibexharness.com/);
      prompts.add(value);
    }
  }
  assert.equal(prompts.size, 9);
  await click('[aria-controls="products"]');
  await click(".tour-link");
  await page.waitForURL("**/#tour");
  await click("#tour-0");
  for (const id of [
    "session-conversation",
    "session-timeline",
    "memory-lineage",
    "agent-detail",
    "run-detail",
    "evidence",
  ]) {
    const shot = page.locator("#tour img");
    await shot.scrollIntoViewIfNeeded();
    await shot.evaluate((img) => img.decode());
    assert.ok(
      (
        await page.locator("#tour-view a").first().getAttribute("href")
      ).startsWith("/demo/#" + id),
    );
    assert.ok((await shot.getAttribute("src")).includes(id));
    await page.keyboard.press("ArrowRight");
  }
  assert.match(await text(".result"), /3 of 4 packed/);
  await page.locator("#budget").press("End");
  assert.match(await text(".result"), /896 used · 0 free/);
  await page.locator("#budget").press("Home");
  assert.match(await text(".result"), /96 used · 0 free/);
  await page.getByRole("button", { name: "Manual", exact: true }).click();
  await page.getByRole("button", { name: "Python", exact: true }).click();
  await page.getByText(/import requests/).waitFor();
  await Promise.all(pending);
  const home = new Set(transfers.keys());
  await page.goto(url + "/demo/#agent-sessions");
  await view("agent-sessions");
  await Promise.all(pending);
  for (const [ext, limit] of [
    ["js", 80],
    ["css", 24],
  ]) {
    const total = [...transfers].reduce(
      (sum, [name, size]) =>
        sum + (!home.has(name) && name.endsWith("." + ext) ? size : 0),
      0,
    );
    console.log(ext, total, "incremental gzip bytes");
    assert(total > 0 && total <= limit * 1024);
  }
  page.off("response", measure);
  const origin = await page.evaluate(() => globalThis.performance.timeOrigin);
  const rows = page
    .getByRole("article", { name: "Sample records" })
    .getByRole("link");
  assert.equal(await rows.count(), 4);
  const press = (name) =>
    page.getByRole("button", { name, exact: true }).click();
  await press("Errored");
  assert.equal(await rows.count(), 1);
  await press("Save view");
  await press("All sessions");
  assert.equal(await rows.count(), 4);
  await press("Saved 1 · Errored");
  assert.equal(await rows.count(), 1);
  await press("All sessions");
  await click('.tools a[href="#agent-sessions/order-triage"]');
  await page.getByRole("heading", { name: "Order Triage" }).waitFor();
  assert.equal(
    await page
      .getByRole("main")
      .getByRole("navigation")
      .getByRole("link", { name: "Sessions" })
      .getAttribute("aria-current"),
    "page",
  );
  assert.match(await text(".inspector"), /Order Triage/);
  await click('.tools a[href="#agent-sessions/support-concierge"]');
  await page.getByRole("heading", { name: "Support Concierge" }).waitFor();
  const search = page.getByRole("searchbox");
  await search.fill("coupon");
  assert.equal(await rows.count(), 1);
  await rows.click();
  await view("session-conversation");
  assert.match(await text("h1"), /SAVE20/);
  assert.equal(await page.locator(".turn").count(), 6);
  assert.match(await text("#turn-3"), /timed out/);
  await click('.tabs a[href^="#session-evidence"]');
  await view("session-evidence");
  assert.match(await text(".stack"), /schema mismatch/);
  await page.getByRole("link", { name: /Inspect turn 4/ }).click();
  await view("run-detail");
  await page.getByRole("button", { name: /Model call/ }).hover();
  assert.match(await text(".inspector"), /timed out/);
  await page.goBack();
  await view("session-evidence");
  await page.goBack();
  await view("session-conversation");
  await page.goForward();
  await view("session-evidence");
  await page
    .getByRole("link", { name: /← Support Concierge Sessions/ })
    .click();
  await view("agent-sessions");
  assert.equal(await search.inputValue(), "coupon");
  await search.fill("");
  await click('.rail a[href="#memories"]');
  await view("memories");
  await page.getByRole("link", { name: /Office address is 14 Pine/ }).hover();
  assert.match(await text(".inspector"), /2b70d9e3/);
  assert.match(await text(".inspector"), /Use my office address/);
  assert.match(await text(".inspector"), /Recent retrievals/);
  await page.getByRole("link", { name: /Office address is 14 Pine/ }).focus();
  await page.keyboard.press("ArrowDown");
  assert.match(await text(".inspector"), /a41f77c0/);
  await page.keyboard.press("Enter");
  await view("memory-detail");
  await click('.tabs a[href^="#memory-lineage"]');
  await view("memory-lineage");
  assert.match(await text(".view"), /a41f77c0/);
  await click(".stack .card");
  await view("session-conversation");
  assert.match(await text("h1"), /48213/);
  await page.getByRole("button", { name: /Turn 2/ }).hover();
  assert.match(await text(".inspector"), /reroute_parcel/);
  assert.match(await text(".inspector"), /9,840 in/);
  assert.match(await text(".inspector"), /0.91/);
  assert.match(await text(".inspector"), /Harbor Rd/);
  await press("Response");
  assert.match(await text(".inspector"), /Wednesday/);
  await press("Summary");
  assert.equal(
    await page.evaluate(() => globalThis.performance.timeOrigin),
    origin,
  );
  await page.reload();
  await view("session-conversation");
  await page.evaluate(() => {
    globalThis.location.hash = "unknown";
  });
  await view("overview");
  assert.equal(
    await page
      .getByRole("group", { name: "Overview metrics" })
      .getByRole("link")
      .count(),
    6,
  );
  assert.equal(new Set(screens).size, 41);
  const preference = await page.evaluate(() =>
    globalThis.document.documentElement.dataset.theme === "dark"
      ? "light"
      : "dark",
  );
  await click("#theme");
  await page.locator('html[data-theme="' + preference + '"]').waitFor();
  await page.getByRole("link", { name: "Exit Console" }).click();
  await page.getByRole("heading", { name: /Agent memory/ }).waitFor();
  assert.equal(
    await page.evaluate(
      () => globalThis.document.documentElement.dataset.theme,
    ),
    preference,
  );
  const hero = page.locator(".summit");
  await hero.getByRole("button", { name: /Source turn/ }).click();
  assert.equal(await hero.getByRole("button", { name: /Source turn/ }).getAttribute("aria-pressed"), "true");
  assert.match(await text("#memory-insight"), /Turn 3/);
  assert.equal(await hero.locator("#memory-insight a").getAttribute("href"), "/demo/#session-conversation/7c3f9e21/turn-3");
  await hero.getByRole("button", { name: /Packed into context/ }).click();
  assert.match(await text("#memory-insight"), /0\.82/);
  assert.equal(await hero.locator("#memory-insight a").getAttribute("href"), "/demo/#memory-retrievals/8e2c4a1f");
  await hero.getByRole("link", { name: "Explore the Console ↓" }).click();
  await page.waitForURL("**/#tour");
  assert.match(await text("#tour-title"), /Follow a request/);
  await page.keyboard.press("Control+k");
  await page
    .getByRole("searchbox", { name: "Search the site" })
    .fill("Community");
  await page.keyboard.press("Enter");
  await page.getByRole("heading", { name: "Build with IBEX." }).waitFor();
  await page.goto(url + "/product");
  await page.getByRole("tab", { name: "Context", exact: true }).click();
  assert.match(await text("#stage-detail"), /14 Pine St, Floor 3/);
  await click("#stage-detail a");
  await view("memory-lineage");
  assert.match(await text(".view"), /2b70d9e3/);
  await click('.inspector a[href="#session-conversation/7c3f9e21/turn-2"]');
  await view("session-conversation");
  assert.match(await text(".inspector"), /Turn 2/);
  const fixtures = JSON.parse(
    readFileSync(new URL("../app/data/tables.json", import.meta.url), "utf8"),
  );
  for (const session of fixtures.sessions.rows) {
    await go("session-conversation/" + session.id);
    await page
      .getByRole("heading", { name: session.fields.Conversation })
      .waitFor();
    assert.equal(
      await page.locator(".transcript").count(),
      Number(session.fields.Turns),
      session.id,
    );
  }
  await go("session-timeline/7c3f9e21");
  assert.equal(await page.locator(".lanes-grid button").count(), 4);
  await page
    .locator(".lanes-grid button")
    .filter({ hasText: "Turn 3" })
    .click();
  assert.match(await text(".inspector"), /10,218/);
  await go("session-memories/7c3f9e21");
  await press("Excluded");
  assert.equal(await page.locator(".touch").count(), 2);
  await go("run-detail/06d85c52");
  assert.equal(await page.locator(".span-row").count(), 4);
  await go("drift");
  await page.locator(".trend").waitFor();
  await go("analytics");
  assert.equal(await page.locator(".trend").count(), 2);
  for (const width of [320, 390, 768, 1024, 1280, 1440, 2560]) {
    const desktopImage = width <= 1100 ? 768 : 1200;
    await page.setViewportSize({ width, height: 940 });
    await page.goto(url + "/");
    await page.locator("#tour img").scrollIntoViewIfNeeded();
    assert.equal(
      await page.locator("#tour img").evaluate(async (img) => {
        await img.decode();
        return img.naturalWidth;
      }),
      2 * (width <= 600 ? 390 : desktopImage),
    );
    assert.equal(
      await page.evaluate(
        () => globalThis.document.documentElement.scrollWidth,
      ),
      width,
    );
  }
  await page.goto(url + "/demo/#overview");
  await view("overview");
  await go("settings");
  await page.getByLabel("Compact display").check();
  assert.equal(
    await page.evaluate(() => globalThis.localStorage.getItem("ibex-density")),
    "compact",
  );
  await page.getByRole("button", { name: "Privacy & browser storage" }).click();
  await click("#decline-settings");
  await page.getByLabel("Compact display").uncheck();
  assert.equal(
    await page.evaluate(() => globalThis.localStorage.getItem("ibex-density")),
    null,
  );
  await page.getByRole("button", { name: "Privacy & browser storage" }).click();
  await click("#allow-settings");
  const capture = process.argv.includes("--capture");
  async function snapshot(id, width, theme) {
    await page.evaluate(() => globalThis.document.fonts.ready);
    await page.screenshot({
      path: new URL(
        "../test-results/tour/" + id + "-" + width + "-" + theme + ".png",
        import.meta.url,
      ).pathname,
    });
  }
  for (const width of [1440, 390, 320, 768, 1024, 1200, 1280, 2560]) {
    const desktopHeight = width === 2560 ? 1360 : 960;
    await page.setViewportSize({
      width,
      height: width < 500 ? 844 : desktopHeight,
    });
    for (const theme of ["dark", "light"]) {
      if (
        (await page.evaluate(
          () => globalThis.document.documentElement.dataset.theme,
        )) !== theme
      )
        await click("#theme");
      await page.locator('html[data-theme="' + theme + '"]').waitFor();
      for (const id of screens) {
        await go(id);
        if (id === "agent-detail") {
          const metrics = page.locator(".agent-kpis strong");
          assert.equal(await metrics.count(), 6);
          const wrapped = await metrics.evaluateAll((values) =>
            values.some((value) =>
              value.offsetHeight > Math.ceil(Number.parseFloat(globalThis.getComputedStyle(value).lineHeight))
            ),
          );
          assert.equal(wrapped, false, "Wrapped agent metric at " + width);
        }
        if (id === "session-timeline" && width === 1200) {
          const clipped = await page.locator(".lane-scroll").evaluate(
            (lane) => lane.scrollWidth > lane.clientWidth,
          );
          assert.equal(clipped, false, "Clipped desktop timeline preview");
        }
        const issue = await page.evaluate(() => {
          if (
            globalThis.document.documentElement.scrollWidth >
            globalThis.innerWidth
          )
            return "overflow";
          const body = globalThis.document.body.innerText;
          if (
            !body.includes("Illustrative demo · sample data") ||
            body.includes("Sample unavailable")
          )
            return "missing sample";
          if (
            /Design system|Platform tier|PREVIEW|LOCAL · READ-ONLY CONSOLE/.test(
              body,
            )
          )
            return "internal labels";
          if (globalThis.document.querySelector("form,input[type=password]"))
            return "credential input";
          if (
            !globalThis
              .getComputedStyle(globalThis.document.querySelector(".logo i"))
              .backgroundImage.includes("ibex-mark")
          )
            return "logo";
          return "";
        });
        assert.equal(issue, "", [width, theme, id, issue].join(" "));
        if (
          capture &&
          width === 768 &&
          [
            "session-conversation",
            "session-timeline",
            "memory-lineage",
            "agent-detail",
            "run-detail",
            "evidence",
          ].includes(id)
        )
          await snapshot(id, width, theme);
        if (
          capture &&
          [1440, 390].includes(width) &&
          [
            "agents",
            "agent-detail",
            "session-timeline",
            "session-memories",
            "memory-lineage",
            "drift",
            "audit-log",
            "analytics",
            "evidence",
            "login",
            "memory-detail",
            "overview",
            "policies",
            "run-detail",
            "session-conversation",
            "sessions",
            "memories",
            "agent-sessions",
          ].includes(id)
        )
          await snapshot(id, width, theme);
      }
      if ([390, 1440].includes(width)) {
        for (const id of ["home", "product"]) {
          await page.goto(url + (id === "home" ? "/" : "/product"));
          await page.locator('html[data-theme="' + theme + '"]').waitFor();
          if (capture) await snapshot(id, width, theme);
          if (width === 390) {
            await click("#menu");
            await page.keyboard.press("Escape");
            assert.equal(
              await page
                .getByRole("button", { name: "Menu" })
                .getAttribute("aria-expanded"),
              "false",
            );
          }
        }
        await page.goto(url + "/demo/#memories");
        await view("memories");
      }
    }
    console.log("Checked 41 screens in both themes at", width);
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
