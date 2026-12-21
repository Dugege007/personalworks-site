/**
 * 在 PersonalSite 先运行 npm run build，再运行 node --test tests/siteBoot.browser.mjs。
 * 使用本地 dist 和独立浏览器上下文。图片由固定尺寸的样例代替，无需中转站或 CDN。
 */
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { chromium } from "playwright";

const origin = "http://localhost:4178";
const dist = new URL("../dist/", import.meta.url);
const sample = '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400"></svg>';

test("进站只等待可见封面，异常时仍可操作", async (t) => {
  const browser = await chromium.launch({
    channel: existsSync(chromium.executablePath()) ? undefined : "chrome",
  });
  t.after(() => browser.close());

  async function open(path, stall) {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const images = new Set();
    await page.route("**/*", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      if (request.resourceType() === "image") {
        images.add(url.href);
        if (stall === "image" && images.size === 1) return;
        return route.fulfill({ contentType: "image/svg+xml", body: sample });
      }
      if (url.origin !== origin) return route.abort();
      if (request.resourceType() === "document") {
        return route.fulfill({ path: fileURLToPath(new URL("index.html", dist)) });
      }
      if (stall === "script" && request.resourceType() === "script") return route.abort();
      if (!/^\/assets\/[\w.-]+$/.test(url.pathname)) return route.abort();
      return route.fulfill({ path: fileURLToPath(new URL(url.pathname.slice(1), dist)) });
    });
    await page.addInitScript(() => {
      const observer = new MutationObserver((changes) => {
        if (changes.some((change) => change.oldValue === "on")) {
          window.releasedAt = performance.now();
          observer.disconnect();
        }
      });
      observer.observe(document, {
        subtree: true,
        attributes: true,
        attributeOldValue: true,
        attributeFilter: ["data-boot"],
      });
    });
    await page.goto(origin + path, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => window.releasedAt > 0, null, { timeout: 5000 });
    const elapsed = await page.evaluate(() => window.releasedAt);
    assert.ok(elapsed <= 3000, `遮罩耗时 ${elapsed}ms`);
    assert.equal(await page.locator("#boot-gate").count(), 0);
    return { page, images, elapsed };
  }

  await t.test("摄影总览冷启动三次，未滚动时不预取整个图墙", async () => {
    const times = [];
    for (let run = 0; run < 3; run++) {
      const { page, images, elapsed } = await open("/photo/catalog");
      const shots = page.locator("main .project-gallery-shot img");
      await page.waitForFunction(() => document.querySelector("main img")?.naturalWidth > 0);
      assert.ok(images.size <= 40, `已请求 ${images.size} 张`);
      assert.equal(images.has(await shots.last().evaluate((img) => img.src)), false);
      times.push(Math.round(elapsed));
      await page.close();
    }
    times.sort((a, b) => a - b);
    t.diagnostic(`遮罩耗时中位数 ${times[1]}ms，最慢 ${times[2]}ms`);
  });

  await t.test("首张图在筛选区下方且挂起时仍可筛选", async () => {
    const { page, images } = await open("/photo/catalog", "image");
    const first = page.locator("main img[data-boot-first]");
    assert.equal(await first.evaluate((img) => img.src), images.values().next().value);
    assert.ok(await first.evaluate((img) => !img.complete && img.getBoundingClientRect().top >= innerHeight));
    await page.getByRole("button", { name: "风光", exact: true }).click();
    await page.waitForURL(/theme=landscape-photo/);
    await page.close();
  });

  await t.test("可见关键图挂起时由总时限放行", async () => {
    const { page, elapsed } = await open("/profile-resume", "image");
    const portrait = page.locator("main img[data-boot-first]");
    assert.ok(await portrait.evaluate((img) => !img.complete && img.getBoundingClientRect().top < innerHeight));
    assert.ok(elapsed >= 2700, "可见且未完成的主图应等待至接近截止时间");
    await page.close();
  });

  await t.test("主脚本加载失败时仍有重试入口", async () => {
    const { page } = await open("/photo/catalog", "script");
    assert.ok(await page.getByRole("link", { name: "重新加载" }).isVisible());
    await page.close();
  });
});
