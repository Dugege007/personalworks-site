import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";
import { extractExpandedReferences } from "../../工具/站点媒体生命周期/content-refs.mjs";

const allowed = new Set([
  "digital-twin", "game-dev", "landscape-rendering", "landscape-photo", "humanist-photo",
]);

// 首轮选片规则仅适用于当时的批次，当前项目可以增减、换图或撤下。
export function validateBatch(manifest) {
  const selected = [];
  const objects = new Set();
  assert.ok(manifest.projects.length > 0);
  for (const project of manifest.projects) {
    assert.ok(allowed.has(project.channel), project.channel);
    const items = project.media.filter((item) => item.action !== "skip");
    assert.ok(items.length > 0 && items.length <= 8, `首轮选片数量异常：${project.id}`);
    for (const item of items) {
      assert.ok(["existing", "ingest"].includes(item.action), item.action);
      assert.ok(item.stageRel);
      assert.ok(item.object.startsWith(`${project.channel}/`), item.object);
      assert.equal(item.skipReason, "");
      assert.ok(!objects.has(item.object), `重复对象键：${item.object}`);
      objects.add(item.object);
      selected.push(item);
      if (item.action === "existing") continue;

      assert.equal(path.extname(item.stageRel).toLowerCase(), ".webp");
      assert.equal(path.extname(item.object).toLowerCase(), ".webp");
      assert.ok(item.stageRel.includes(`/.site-ready/${project.id}/`), item.stageRel);
      assert.ok(item.sourceStageRel && item.sourceObject, item.object);
      const { format, metadataStripped, width, height, outputBytes } = item.prepared;
      assert.equal(format, "webp");
      assert.equal(metadataStripped, true, `未去元数据：${item.object}`);
      for (const side of [width, height]) {
        assert.ok(Number.isInteger(side) && side > 0 && side <= 2560, `尺寸异常：${item.object}`);
      }
      assert.ok(Number.isSafeInteger(outputBytes) && outputBytes > 0, item.object);
    }
  }
  for (const project of manifest.excludedProjects) {
    assert.equal(project.channel, "portrait-photo");
    for (const item of project.media) {
      assert.equal(item.action, "skip", "未授权人像须跳过");
      assert.match(item.skipReason, /授权/);
    }
  }
  for (const item of manifest.excludedMedia) {
    assert.equal(item.action, "skip", "排除媒体须跳过");
  }
  return selected;
}

export const legacyKeys = Array.from({ length: 8 }, (_, index) =>
  `landscape-rendering/xiaowayao/${String(index + 1).padStart(2, "0")}.jpg`,
);

export function mediaKeys(text, file) {
  const keys = new Set();
  for (const { object } of extractExpandedReferences(ts, text, file)) {
    if (/^[a-z][\w-]*\//i.test(object)) keys.add(object);
  }
  // 首轮数组还包含 [对象键, 标题]、首页封面等独立字面量。忽略注释和外链。
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest);
  function visit(node) {
    if (ts.isStringLiteralLike(node) && /^[a-z][\w-]*\/.+\.(?:webp|jpe?g|png|gif|mp4)$/i.test(node.text)) {
      keys.add(node.text);
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
  return keys;
}

export function readMediaKeys(contentDir, extraFiles = []) {
  const keys = new Set();
  const files = ["initialWorkProjects.ts", "initialGameProjects.ts", "site.ts", "stockMedia.ts"];
  for (const file of [...files, ...extraFiles]) {
    const text = fs.readFileSync(path.join(contentDir, file), "utf8");
    for (const key of mediaKeys(text, file)) keys.add(key);
  }
  return keys;
}

export function snapshotDifferences(selected, keys, sizeOf) {
  const errors = [];
  for (const item of selected) {
    const size = sizeOf(item.stageRel);
    if (size === undefined) errors.push(`缺少中转文件：${item.object}`);
    if (!keys.has(item.object)) errors.push(`缺少首轮引用：${item.object}`);
    if (item.action !== "ingest") continue;
    if (size !== undefined && size !== item.prepared.outputBytes) {
      errors.push(`成片大小不符：${item.object}`);
    }
    if (sizeOf(item.sourceStageRel) === undefined) errors.push(`缺少原片：${item.object}`);
    if (keys.has(item.sourceObject)) errors.push(`误引原片：${item.sourceObject}`);
  }
  return errors;
}
