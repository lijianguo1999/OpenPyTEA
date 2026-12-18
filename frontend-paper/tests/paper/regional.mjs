import { chromium } from "playwright";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";
const b = await chromium.launch({ executablePath: process.env.CHROME });
const p = await b.newPage({ viewport: { width: 1360, height: 1000 } });
p.setDefaultTimeout(12000);
const bad = [];
p.on("pageerror", (e) => {
  console.log(e.message);
  bad.push(e.message);
});
p.on("response", (e) => {
  if (e.status() > 399) bad.push([e.status(), e.url()]);
});
const root = process.env.PAPER_URL || "http://127.0.0.1:5197/";
const base = root + "?";
const runs = await (await fetch(root + "api/regional-tea/analyses")).json();
const full = (paper, source = "regional") =>
  runs.find(
    (r) =>
      r.paper === paper &&
      r.year === 2024 &&
      r.source === source &&
      r.regions === 82,
  );
const offline = pathToFileURL(
  path.resolve(
    "outputs/regional-tea/analysis",
    full("D13").analysis_id,
    "exports/dashboard.html",
  ),
).href;
const tab = async (i) => p.locator("nav button").nth(i).click();
const button = (name) => p.getByRole("button", { name, exact: true });
const width = async () => {
  await p.waitForFunction(
    () => document.documentElement.scrollWidth <= innerWidth,
    null,
    { timeout: 3000 },
  );
};
try {
  for (const id of [
    "D04",
    "D13",
    "D12",
    "D01",
    "D05",
    "D11",
    "D02-",
    "D06",
    "D09",
    "D10",
    "D18",
    "annual",
    "offline",
  ]) {
    console.log("testing", id);
    if (id === "offline") await p.context().setOffline(true);
    await p.goto(
      id === "offline"
        ? offline
        : base +
            (id === "annual" ? "batch=D01" : "analysis=" + id) +
            "&year=2024",
    );
    await p.waitForSelector(".b-grid svg");
    assert.equal(await p.locator("nav button").count(), 7);
    if (id !== "offline")
      assert.equal(
        new URL(p.url()).searchParams.get("id"),
        (id === "annual" ? full("D01", "annual") : full(id)).analysis_id,
      );
    const paired = ["D01", "D13", "annual", "offline"].includes(id);
    assert.equal(await p.locator(".b-heat").count(), paired ? 1 : 0);
    if (id === "D13") {
      assert.equal(await p.locator('[aria-label="配对"] option').count(), 6);
      await p.locator('[aria-label="配对"]').selectOption("5");
    }
    await p.locator(".b-rank button").first().click();
    await p.locator('aside[role="dialog"]').waitFor();
    await p.keyboard.press("Escape");
    await tab(1);
    await button("小提琴").click();
    await p.locator('svg[aria-label="各组成本小提琴图"]').waitFor();
    for (let i of [2, 3, 4, 5, 6]) {
      await tab(i);
      if (i === 6) assert((await p.locator(".b-files a").count()) >= 6);
      else if (i !== 5) await p.waitForSelector("section svg");
    }
    await tab(0);
    await p.setViewportSize({ width: 390, height: 864 });

    await width();
    await p.setViewportSize({ width: 1360, height: 1000 });
    console.log(id, "ok");
  }
  await p.context().setOffline(false);
  await p.goto(base + "analysis=D04&year=2024");
  await p.waitForSelector(".b-grid svg");
  await button("2021").click();
  await p.getByText("2021 年暂无匹配", { exact: false }).waitFor();
  await button("2023").click();
  await p.waitForSelector(".b-grid svg");
  assert.equal(new URL(p.url()).searchParams.get("year"), "2023");
  await button("2024").click();
  await p.waitForSelector(".b-grid svg");
  assert.equal(
    new URL(p.url()).searchParams.get("id"),
    full("D04").analysis_id,
  );
  await p.locator('[aria-label="论文"]').selectOption("D01");
  await p.waitForSelector(".b-grid svg");
  await p
    .locator('[aria-label="批次"]')
    .selectOption(full("D01", "annual").analysis_id);
  await p.waitForSelector(".b-grid svg");
  assert.equal(
    new URL(p.url()).searchParams.get("id"),
    full("D01", "annual").analysis_id,
  );
  assert.deepEqual(bad, []);
} finally {
  await b.close();
}
