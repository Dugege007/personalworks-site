// 用首轮的完整工作区运行。新旧文件混用时应报告差异，不能据此恢复已撤下的素材。
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { legacyKeys, readMediaKeys, snapshotDifferences, validateBatch } from "./initialProjects.mjs";

const root = process.argv[2];
assert.ok(root, "用法：node tests/initialProjects.audit.mjs <首轮工作区根目录>");
const batch = path.join(root, "工具", "站点媒体生命周期", "batches", "initial-projects.json");
const manifest = JSON.parse(fs.readFileSync(batch, "utf8"));
const selected = validateBatch(manifest);
const xiaowayao = manifest.projects.find((project) => project.id === "xiaowayao");
assert.deepEqual(
  xiaowayao.media.filter((item) => item.action === "existing").map((item) => item.object),
  legacyKeys,
);

const keys = readMediaKeys(path.join(root, "PersonalSite", "src", "content"));
const differences = snapshotDifferences(selected, keys, (rel) => {
  const stat = fs.statSync(path.join(root, "作品中转站", rel), { throwIfNoEntry: false });
  return stat?.isFile() ? stat.size : undefined;
});
console.log(`首轮清单校验通过，已选 ${selected.length} 项，快照差异 ${differences.length} 条`);
if (differences.length) {
  console.error(differences.join("\n"));
  process.exitCode = 1;
}
