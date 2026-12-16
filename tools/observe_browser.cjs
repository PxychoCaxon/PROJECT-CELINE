// Run from the renderer image in an isolated test gateway network namespace.
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({
    executablePath: "/usr/bin/chromium",
    args: ["--no-sandbox"],
  });
  try {
    const p = await browser.newPage();
    p.setDefaultTimeout(5500);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("response", (r) => {
      if (r.status() >= 400) errors.push(r.url() + " " + r.status());
    });
    await p.goto("http://127.0.0.1:8971");
    await p.fill("input[name=key]", process.env.TEST_KEY);
    await p.click("#login button");
    await p.waitForSelector("#status .ok");
    for (const [width, height] of [
      [1440, 960],
      [390, 844],
    ]) {
      await p.setViewportSize({ width, height });
      for (const route of [
        "Overview",
        "Cognition",
        "Processes",
        "Processes/heartbeat",
        "Processes/atlas",
        "Ledger",
        "Memory",
        "Curiosity",
        "Intentions",
        "World",
        "Development",
        "Communications",
        "Artifacts",
        "Diagnostics",
        "Configuration",
      ]) {
        await p.evaluate((x) => (location.hash = x), route);
        await p.waitForTimeout(430);
        const info = await p.evaluate(() => [
          document.documentElement.scrollWidth,
          document.querySelector("#main").innerText.slice(0, 90),
        ]);
        if (info[0] > width + 1)
          errors.push("overflow " + route + " " + info[0]);
        console.log(route, ...info);
        await p.screenshot({
          path: "/tmp/shots/" + width + "-" + route.replace("/", "-") + ".png",
        });
      }
    }
    await p.setViewportSize({ width: 1440, height: 960 });
    if (process.env.TEST_ARTIFACT) {
      await p.evaluate(() => location.hash = "Artifacts/visual_revision");
      await p.waitForSelector("#results img[src]");
      await p.locator("#results .record").first().click();
      await p.waitForSelector("dialog img[src]");
      const file=p.waitForEvent("download");
      await p.click('[data-act="scene"]');
      assert.equal((await file).suggestedFilename(),"revision.excalidraw");
      await p.screenshot({path:"/tmp/shots/detail-artifact.png"});
      await p.keyboard.press("Escape");
    }
    if (process.env.TEST_HISTORY) {
      for (const route of [
        "Memory/memory",
        "Curiosity/research_question",
        "Intentions/intention",
        "Cognition/cognitive_transition",
        "Cognition/decision_trace",
      ]) {
        await p.evaluate((x) => (location.hash = x), route);
        await p.waitForTimeout(250);
        await p.locator("#results .record").first().click();
        await p.waitForSelector("dialog dl");
        await p.waitForTimeout(400);
        await p.screenshot({
          path: "/tmp/shots/detail-" + route.split("/")[1] + ".png",
        });
        await p.keyboard.press("Escape");
      }
    }
    await p.evaluate(() => (location.hash = "Processes"));
    await p.locator("#liveDetail button").first().click();
    await p.waitForSelector("#scrub");
    await p.locator("#scrub").press("End");
    await p.screenshot({ path: "/tmp/shots/replay.png" });
    await p.evaluate(() => (location.hash = "World/activity"));
    await p.locator("#results .record").first().click();
    await p.waitForSelector("dialog dl");
    await p.screenshot({ path: "/tmp/shots/inspector.png" });
    await p.keyboard.press("Escape");
    await p.keyboard.press("Control+k");
    await p.fill("#find input", "activity");
    await p.keyboard.press("Enter");
    await p.waitForSelector("#matches .record");
    await p.keyboard.press("Escape");
    await p.click("header [data-act=mask]");
    await p.waitForSelector("#activity");
    assert.equal(await p.locator("#feed .record").count(), 0);
    console.log("Errors", errors);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
