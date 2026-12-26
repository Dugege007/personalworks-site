import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { toListedMedia } from "../src/content/listedMedia.ts";
import { legacyKeys, mediaKeys, readMediaKeys, snapshotDifferences, validateBatch } from "./initialProjects.mjs";

const contentDir = new URL("../src/content/", import.meta.url);
const { records } = JSON.parse(fs.readFileSync(new URL("media-ledger.json", contentDir), "utf8"));
const ledger = new Map(records.map(({ object, status }) => [object, status]));

function assertPublished(keys, statuses) {
  assert.ok(keys.size > 0, "未提取到媒体引用");
  function check(key) {
    const status = statuses.get(key);
    assert.equal(status, "published", `${key}：${status ?? "未登记"}`);
  }
  for (const key of keys) {
    if (key.includes("/stock/")) continue; // 常驻占位图不入媒体台账。
    check(key);
    const { poster } = toListedMedia(key, "");
    if (poster) check(poster);
  }
}

test("当前作品、游戏和首页的正式媒体引用均已登记且未撤下", () => {
  assert.equal(ledger.size, records.length, "台账存在重复对象键");
  assertPublished(readMediaKeys(fileURLToPath(contentDir), ["works.ts"]), ledger);
});

test("既有景观对象键在台账中保持不变，允许页面只选用其中部分", () => {
  for (const key of legacyKeys) assert.ok(ledger.has(key), key);
});

test("识别元组、显式引用和动态相册，拒绝未登记或已撤下的键", () => {
  const keys = mediaKeys(`
    const media = [["game-dev/sample/01.webp", "截图"], { src: 'game-dev/sample/02.mp4' }];
    const photos = album("landscape-photo", "sample", 2);
    const external = { src: "https://example.org/cover.jpg" };
    // "game-dev/sample/old.webp"
  `, "sample.ts");
  assert.deepEqual(keys, new Set([
    "game-dev/sample/01.webp", "game-dev/sample/02.mp4",
    "landscape-photo/sample/01.jpg", "landscape-photo/sample/02.jpg",
  ]));
  const statuses = new Map([...keys].map((key) => [key, "published"]));
  statuses.set("game-dev/sample/old.webp", "withdrawn");
  assert.throws(() => assertPublished(keys, statuses), /02\.poster\.webp：未登记/);
  statuses.set("game-dev/sample/02.poster.webp", "published");
  assertPublished(keys, statuses);
  statuses.delete("landscape-photo/sample/02.jpg");
  assert.throws(() => assertPublished(keys, statuses), /02\.jpg：未登记/);
  statuses.set("landscape-photo/sample/02.jpg", "withdrawn");
  assert.throws(() => assertPublished(keys, statuses), /02\.jpg：withdrawn/);
});

// 批次清单和中转站原片不入库。用固定样例覆盖同一套快照检查。
function sampleBatch() {
  return {
    projects: [{
      id: "sample",
      channel: "game-dev",
      media: [{
        action: "ingest", skipReason: "",
        stageRel: "sample/.site-ready/sample/01.webp", object: "game-dev/sample/01.webp",
        sourceStageRel: "sample/01.png", sourceObject: "game-dev/sample/01.png",
        prepared: { format: "webp", metadataStripped: true, width: 2560, height: 1440, outputBytes: 120 },
      }, {
        action: "existing", skipReason: "", stageRel: "sample/02.jpg", object: "game-dev/sample/02.jpg",
      }, { action: "skip", skipReason: "重复" }],
    }],
    excludedProjects: [{ channel: "portrait-photo", media: [{ action: "skip", skipReason: "未授权" }] }],
    excludedMedia: [{ action: "skip", skipReason: "排除" }],
  };
}

test("首轮每项选 1 至 8 张，拒绝重复键、超规格和未去元数据的成片", () => {
  const batch = sampleBatch();
  const project = batch.projects[0];
  const [first, existing] = project.media;
  project.media = [];
  assert.throws(() => validateBatch(batch), /选片数量/);
  project.media = [first, existing, existing];
  assert.throws(() => validateBatch(batch), /重复对象键/);
  project.media = [first, ...Array.from({ length: 7 }, (_, i) => ({
    ...existing, object: `game-dev/sample/extra-${i}.jpg`,
  }))];
  assert.equal(validateBatch(batch).length, 8);
  project.media.push(existing);
  assert.throws(() => validateBatch(batch), /选片数量/);
  project.media = [first];
  first.prepared.width = 2561;
  assert.throws(() => validateBatch(batch), /尺寸异常/);
  first.prepared.width = 2560;
  first.prepared.metadataStripped = false;
  assert.throws(() => validateBatch(batch), /未去元数据/);
});

test("未授权人像和排除媒体只能跳过", () => {
  const batch = sampleBatch();
  const portrait = batch.excludedProjects[0].media[0];
  portrait.action = "ingest";
  assert.throws(() => validateBatch(batch), /未授权人像/);
  portrait.action = "skip";
  batch.excludedMedia[0].action = "existing";
  assert.throws(() => validateBatch(batch), /排除媒体/);
});

test("首轮快照严格核对原片、成片字节、正式引用和原片误用", () => {
  const selected = validateBatch(sampleBatch());
  const [first, existing] = selected;
  const files = new Map([[first.sourceStageRel, 500], [first.stageRel, 120], [existing.stageRel, 80]]);
  const refs = new Set([first.object, existing.object]);
  const compare = () => snapshotDifferences(selected, refs, (rel) => files.get(rel));
  assert.deepEqual(compare(), []);
  files.delete(first.sourceStageRel);
  files.delete(existing.stageRel);
  files.set(first.stageRel, 121);
  refs.delete(first.object);
  refs.add(first.sourceObject);
  assert.deepEqual(compare().sort(), [
    `缺少原片：${first.object}`, `缺少中转文件：${existing.object}`, `成片大小不符：${first.object}`,
    `缺少首轮引用：${first.object}`, `误引原片：${first.sourceObject}`,
  ].sort());
});
