/**
 * 在 PersonalSite 执行 npm run build 后运行 node --experimental-strip-types --test tests/notes.browser.mjs。
 * 读生产包和本次构建的公开索引。图片用固定样例，不访问外网或系统剪贴板。
 */
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { noteBodyTags, stripNoteFrontmatter, visibleNotes } from "../src/content/notes/select.ts";
import { PREFS_KEY } from "../src/prefs/types.ts";

const origin = "http://localhost:4178";
const dist = new URL("../dist/", import.meta.url);
const source = new URL("../src/content/notes/", import.meta.url);
const notes = visibleNotes(JSON.parse(readFileSync(new URL("index.json", source), "utf8")));
const articles = notes.filter(({ slug }) =>
  stripNoteFrontmatter(readFileSync(new URL(slug + ".md", source), "utf8")).trim(),
);
const widths = [360, 390, 430];

async function openNotes(browser, skin) {
  const page = await browser.newPage({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, reducedMotion: "reduce",
  });
  await page.addInitScript(({ key, skin }) => {
    localStorage.setItem(key, JSON.stringify({ v: 1, skin, locale: "zh-CN" }));
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: async (text) => { window.copied = text; } },
    });
  }, { key: PREFS_KEY, skin });
  await page.route("**/*", (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.resourceType() === "image") {
      return route.fulfill({
        contentType: "image/svg+xml",
        body: '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="480"></svg>',
      });
    }
    if (url.origin !== origin) return route.abort();
    const file = request.resourceType() === "document" ? "/index.html" : url.pathname;
    if (file !== "/index.html" && !/^\/assets\/[\w.-]+$/.test(file)) return route.abort();
    return route.fulfill({ path: fileURLToPath(new URL(file.slice(1), dist)) });
  });
  await page.goto(origin + "/notes");
  await page.locator(".note-card").first().waitFor();
  await page.locator("#boot-gate").waitFor({ state: "detached" });
  assert.equal(await page.locator("html").getAttribute("data-skin"), skin);
  return page;
}

async function expectCards(page, records) {
  const expected = records.map(({ slug }) => "/notes/" + slug);
  await page.waitForFunction((count) => document.querySelectorAll(".note-card").length === count, expected.length);
  assert.deepEqual(await page.locator(".note-card").evaluateAll((links) => links.map((a) => a.pathname)), expected);
}

async function checkWidths(page, name, scrollable = new Set()) {
  for (const width of widths) {
    await page.setViewportSize({ width, height: 844 });
    const metrics = await page.evaluate(async () => {
      await new Promise(requestAnimationFrame);
      await document.fonts.ready;
      const root = document.documentElement;
      const heading = document.querySelector(".note-card h2");
      const title = heading?.getBoundingClientRect();
      const wide = [];
      for (const selector of ["pre", ".archive-table-scroll", ".katex-display"]) {
        for (const el of document.querySelectorAll(".archive-body " + selector)) {
          if (el.scrollWidth <= el.clientWidth + 1) continue;
          el.scrollLeft = el.scrollWidth;
          const reachable = el.scrollLeft + el.clientWidth >= el.scrollWidth - 1;
          el.scrollLeft = 0;
          wide.push({ selector, reachable, overflowX: getComputedStyle(el).overflowX });
        }
      }
      return {
        viewport: root.clientWidth,
        overflow: Math.max(root.scrollWidth, document.body.scrollWidth) - root.clientWidth,
        list: Boolean(document.querySelector(".note-list")),
        titleVisible: Boolean(title && heading.textContent.trim() && title.height > 0 &&
          title.top >= document.querySelector("header").getBoundingClientRect().bottom && title.bottom <= innerHeight),
        wide,
      };
    });
    const label = name + " @" + width;
    assert.equal(metrics.viewport, width, label);
    assert.ok(metrics.overflow <= 1, label + " 溢出 " + metrics.overflow + "px");
    if (metrics.list) assert.ok(metrics.titleVisible, label + " 首篇标题应完整可见");
    for (const { selector, reachable, overflowX } of metrics.wide) {
      assert.match(overflowX, /^(auto|scroll)$/, label + " " + selector);
      assert.ok(reachable, label + " " + selector + " 无法横滚到底");
      scrollable.add(selector);
    }
  }
}

test("心得列表和正文在窄屏可读", async (t) => {
  const browser = await chromium.launch({
    channel: existsSync(chromium.executablePath()) ? undefined : "chrome",
  });
  t.after(() => browser.close());

  await t.test("标签开合、交集、刷新、清除、后退和旧链接", async () => {
    const page = await openNotes(browser, "develop");
    const button = (name) => page.getByRole("button", { name, exact: true });
    const toggle = button("全部标签");
    const tags = page.locator(".filter-chip");
    const compact = await tags.allTextContents();
    assert.ok(compact.length > 0 && compact.length <= 8);
    await toggle.focus();
    await page.keyboard.press("Enter");
    const all = await tags.allTextContents();
    assert.ok(all.length > compact.length);
    assert.equal(await button("收起标签").evaluate((el) => el === document.activeElement), true);
    const extra = all.find((tag) => !compact.includes(tag) && tag !== "无标签");
    await button(extra).focus();
    await page.keyboard.press("Escape");
    assert.equal(await toggle.evaluate((el) => el === document.activeElement), true);
    assert.equal(await button(extra).count(), 0);
    await page.keyboard.press("Space");
    await button(extra).click();
    await button("收起标签").click();
    assert.equal(await button(extra).getAttribute("aria-pressed"), "true");
    await button(extra).click();
    assert.equal(await toggle.evaluate((el) => el === document.activeElement), true);

    const pair = ["算法", "数字孪生"];
    const both = notes.filter((record) => pair.every((tag) => noteBodyTags(record).includes(tag)));
    assert.ok(both.length && both.length < notes.length);
    for (const tag of pair) await button(tag).click();
    await expectCards(page, both);
    assert.deepEqual(new URL(page.url()).searchParams.getAll("tag"), pair);
    await page.reload();
    await expectCards(page, both);
    await page.locator("#boot-gate").waitFor({ state: "detached" });
    assert.match(await page.getByRole("status").innerText(), /已选 2 项/);
    await button("清除筛选").click();
    await expectCards(page, notes);
    await page.goBack();
    await expectCards(page, both);
    await page.locator(".note-card").first().click();
    await page.locator(".note-sheet").waitFor();
    await page.goBack();
    await expectCards(page, both);

    await page.goto(origin + "/notes?from=share&tag=数字孪生&tag=算法&tag=算法");
    await expectCards(page, both);
    await toggle.click();
    await button("清除筛选").click();
    await expectCards(page, notes);
    assert.deepEqual(await tags.allTextContents(), compact);
    assert.equal(new URL(page.url()).search, "?from=share");
    await page.goto(origin + "/notes?untagged=1");
    await expectCards(page, notes.filter((record) => !noteBodyTags(record).length));
    assert.equal(await button("无标签").getAttribute("aria-pressed"), "true");
    assert.ok(await button("算法").isDisabled());
    await page.goto(origin + "/notes?tag=untagged&untagged=1");
    await page.locator(".note-filters").waitFor();
    assert.equal(await page.locator('.filter-chip[aria-pressed="true"]').count(), 2);
    await button("untagged").click();
    await expectCards(page, notes.filter((record) => !noteBodyTags(record).length));
    assert.equal(new URL(page.url()).search, "?untagged=1");

    const retired = "ArchivedTag".repeat(12);
    await page.goto(origin + "/notes?tag=" + retired);
    await page.getByText("当前筛选没有心得。").waitFor();
    await checkWidths(page, "旧链接长标签");
    await button(retired).click();
    await expectCards(page, notes);
    await page.close();
  });

  await t.test("威布尔分析的长摘要、目录、代码复制和无目录布局", async () => {
    const page = await openNotes(browser, "strata");
    const slug = "n-20261110-205600";
    await page.locator('.note-card[href="/notes/' + slug + '"]').click();
    const toc = page.getByRole("button", { name: "本篇目录" });
    await toc.click();
    const link = page.locator(".note-toc a").first();
    const heading = await link.getAttribute("data-toc-id");
    await link.click();
    await page.waitForFunction((id) => document.activeElement.id === id, heading);
    assert.equal(await toc.getAttribute("aria-expanded"), "false");
    assert.equal(decodeURIComponent(new URL(page.url()).hash), "#" + heading);

    const copy = page.getByRole("button", { name: "复制代码" }).first();
    await copy.click();
    await page.getByRole("button", { name: "已复制" }).waitFor();
    const markdown = readFileSync(new URL(slug + ".md", source), "utf8").replaceAll("\r\n", "\n");
    const expected = markdown.split("```python\n")[1].split("\n```")[0];
    assert.equal(await page.evaluate(() => window.copied.trimEnd()), expected);

    // 当前非空稿都有目录。仅在测试页面去掉小标题，让目录组件切回无目录布局。
    await page.evaluate(() => {
      document.querySelectorAll(".archive-body :is(h2,h3,h4)").forEach((el) => el.remove());
      document.querySelector(".note-intro h1").textContent = "LongTitle".repeat(20);
    });
    await page.locator(".note-toc").waitFor({ state: "detached" });
    await checkWidths(page, "无目录长标题");
    await page.close();
  });

  for (const skin of ["develop", "strata"]) {
    await t.test(skin + " 列表和全部非空正文", async (t) => {
      const page = await openNotes(browser, skin);
      await expectCards(page, notes);
      await checkWidths(page, skin + " /notes");
      const previews = page.locator(".note-previews img");
      assert.ok(await previews.count());
      assert.ok(await previews.evaluateAll((images) => images.every((img) =>
        img.loading === "lazy" && img.getBoundingClientRect().height > 0,
      )));
      assert.equal(await previews.last().evaluate((img) => img.complete), false);

      const scrollable = new Set();
      for (const { slug } of articles) {
        await page.locator('.note-card[href="/notes/' + slug + '"]').click();
        await page.locator(".archive-body > *").first().waitFor({ state: "attached" });
        await page.waitForFunction(() =>
          !document.querySelector(".archive-body :is(h2,h3,h4)[id]") || document.querySelector(".note-toc"),
        );
        await checkWidths(page, skin + " " + slug, scrollable);
        await page.goBack();
        await page.locator(".note-list").waitFor();
      }
      assert.deepEqual(scrollable, new Set(["pre", ".archive-table-scroll", ".katex-display"]));
      t.diagnostic(articles.length + " 篇 × " + widths.join("/") + "px");
      await page.close();
    });
  }
});
