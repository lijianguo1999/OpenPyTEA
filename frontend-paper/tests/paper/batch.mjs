import { chromium } from "playwright";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errors = [];
try {
  for (const url of [
    process.env.BATCH_URL || "http://127.0.0.1:5196/?batch=D01",
    pathToFileURL(
      path.resolve("../outputs/scenario-uq-annual/D01/2024/dashboard.html"),
    ).href,
  ]) {
    const page = await browser.newPage({
      viewport: { width: 1400, height: 940 },
    });
    page.setDefaultTimeout(16000);
    page.on("pageerror", (e) => {
      errors.push(e);
      console.error(e.message);
    });
    await page.goto(url);
    await page.waitForSelector(".b-grid svg");
    const snap = async (name) => {
      if (process.env.BATCH_QA)
        await page.screenshot({
          path: path.join(process.env.BATCH_QA, name + ".png"),
        });
    };
    await snap("summary");
    const filter = page.locator(".b-filters select");
    const tab = (i) => page.locator("nav button").nth(i).click();
    if (url.startsWith("http")) {
      for (const year of [2021, 2022, 2023, 2024]) {
        await page.locator(".b-year").getByText(String(year)).click();
        await page
          .locator(".b-title > div:first-child")
          .getByText(String(year), { exact: false })
          .waitFor();
        await tab(6);
        assert.match(
          await page.locator(".b-files a").first().getAttribute("href"),
          new RegExp("year=" + year + "$"),
        );
        await tab(0);
      }
    }
    await filter.nth(1).selectOption("exploratory");
    await page.locator('input[aria-label="搜索地区"]').fill("云南");
    await page.locator(".b-rank button").first().click();
    await page.locator("aside summary").filter({ hasText: "电力" }).click();
    assert.match(await page.locator("aside").innerText(), /gpt-6-astra/);
    assert.match(await page.locator("aside").innerText(), /CN-SC-2024/);
    await snap("source");
    await page.keyboard.press("Escape");
    await page.getByText("重置", { exact: true }).click();
    await filter.nth(1).selectOption("all");
    assert.equal(await page.locator("tbody tr").count(), 82);
    await filter.nth(1).selectOption("primary");
    await filter.nth(0).selectOption("EU");
    await filter.nth(2).selectOption("");
    await page.locator('input[aria-label="搜索地区"]').fill("德国");
    assert.equal(await page.locator("tbody tr").count(), 2);
    await snap("germany");
    await page.locator(".b-rank button").first().click();
    await page.locator("aside summary").first().click();
    assert.match(await page.locator("aside").innerText(), /L61/);
    await page.keyboard.press("Escape");
    for (const box of await page.locator("tbody input").all())
      await box.check();
    await tab(1);
    await snap("comparison");
    await page.getByText("小提琴", { exact: true }).click();
    await page.locator("svg[aria-label=各组成本小提琴图]").waitFor();
    await page.getByText("箱线", { exact: true }).click();
    for (const k of [0, 1, 2, 3, 4]) await filter.nth(3).selectOption("E" + k);
    for (const i of [2, 3, 4, 5]) await tab(i);
    const downloaded = page.waitForEvent("download");
    await page.locator(".b-primary").click();
    assert.match((await downloaded).suggestedFilename(), /E4.csv/);
    await page.getByText("重置", { exact: true }).click();
    await filter.nth(1).selectOption("missing");
    await page.getByText("无法量化的地区").waitFor();
    await filter.nth(1).selectOption("proxy");
    await tab(0);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(450);
    await snap("mobile");
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      true,
    );
    await tab(6);
    const dl = page.waitForEvent("download");
    await page.locator(".b-files a").nth(2).click();
    assert.match((await dl).suggestedFilename(), /lcop_comparison.xlsx/);
    console.log(url, await page.locator(".b-files a").count());
    await page.close();
  }
  assert.equal(errors.length, 0);
} finally {
  await browser.close();
}
