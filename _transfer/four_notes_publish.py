# -*- coding: utf-8 -*-
"""Land four recent algorithm notes on MSI, publish each with the existing
EloNotePublish / NotePublisher harness, then commit, push, and deploy.

Notes: shadow mapping n-20261208-205600, Dixon-Coles n-20261210-205600,
bootstrap confidence intervals n-20261215-205600, BVH n-20261217-205600.
Each note has two PNG images. Derived from the critical path method
publisher (cpm_publish.py); site source logic is not changed.
If git pull --ff-only or git push fails, it stops immediately.
It only appends these four notes to the notes index and never overwrites
the index with a pack snapshot.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

os.environ["PYTHONIOENCODING"] = "utf-8"
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
os.environ["PYTHONUTF8"] = "1"

WORK = Path(r"C:/Users/win10/four-notes-publish")
LOG = WORK / "log.txt"
RESULT = WORK / "result.json"
PACK_ROOT = WORK / "pack"
PACK_TAR = WORK / "four-notes-staging.tar.gz"
MANIFEST = PACK_ROOT / "manifest-sha256.json"
ENTRIES = PACK_ROOT / "entries"
BUNDLE_OUT = WORK / "personalworks-site-four-notes-push.bundle"

NOTES = [
    {
        "folder": "20261208_205600",
        "slug": "n-20261208-205600",
        "mainTitle": "阴影映射",
        "subtitle": "用光源深度图做两遍比较画出实时影子，并看清偏移在阴影粉刺和彼得潘之间的取舍",
        "images": ["shadow_mapping_demo", "shadow_mapping_bias_compare"],
    },
    {
        "folder": "20261210_205600",
        "slug": "n-20261210-205600",
        "mainTitle": "Dixon–Coles 模型",
        "subtitle": "在独立泊松比分矩阵上修正 0-0、1-0、0-1、1-1 四个低比分格子，并用指数时间衰减降低旧比赛的权重",
        "images": ["dixon_coles_demo", "dixon_coles_time_decay"],
    },
    {
        "folder": "20261215_205600",
        "slug": "n-20261215-205600",
        "mainTitle": "自助法置信区间",
        "subtitle": "用有放回重抽样估计中位数、分位数的不确定性，并核对百分位区间的实际覆盖率",
        "images": ["bootstrap_ci_demo", "bootstrap_ci_groups_coverage"],
    },
    {
        "folder": "20261217_205600",
        "slug": "n-20261217-205600",
        "mainTitle": "层次包围盒（BVH）",
        "subtitle": "先测包围盒，整棵子树不相交就跳过，减少射线拾取和碰撞粗检的逐个测试",
        "images": ["bvh_toy_tree", "bvh_scene_compare"],
    },
]
PROTECTED = "n-20261005-021341"
COMMIT_MESSAGE = (
    "心得上页：发布阴影映射（n-20261208-205600）、Dixon–Coles 模型（n-20261210-205600）、"
    "自助法置信区间（n-20261215-205600）和层次包围盒（BVH）（n-20261217-205600）四篇笔记，"
    "每篇两张配图写入各自的 notes/<slug>/images/，索引只追加这四篇。"
)
EXPECTED_INDEX_BEFORE = 40
BASE_TIP = "80d23d36b61ce73fb6d82e7f00f5eaa8af666123"
REQUIRED_HISTORICAL_SLUGS = (
    "n-20261005-021341",
    "n-20261027-010100",
    "n-20261124-205600",
    "n-20261126-205600",
    "n-20261201-205600",
    "n-20261203-205600",
)

BASE = Path(r"D:/Du_Work/PersonalWorks")
STAGE_NOTES = BASE / "作品中转站" / "心得（notes）"
SITE = BASE / "PersonalSite"
NOTES_DIR = SITE / "src" / "content" / "notes"
INDEX = NOTES_DIR / "index.json"
PROFILE = BASE / "工具" / "网站资源编辑工具" / "profiles" / "personalworks.json"
HARNESS = Path(r"C:/Users/win10/Downloads/elo-note-publish/EloNotePublish.csproj")
TOOL_ROOT = BASE / "工具" / "网站资源编辑工具"
OUT_DIR = TOOL_ROOT / "_elo_out"


def dest_of(note):
    return STAGE_NOTES / note["folder"]


def object_keys(note):
    return [f"notes/{note['slug']}/images/{stem}.webp" for stem in note["images"]]


def allowed_commit_rels():
    rels = {
        "PersonalSite/src/content/media-ledger.json",
        "PersonalSite/src/content/notes/index.json",
    }
    for note in NOTES:
        f = note["folder"]
        rels.add(f"PersonalSite/src/content/notes/{note['slug']}.md")
        rels.add(f"作品中转站/心得（notes）/{f}/心得.json")
        rels.add(f"作品中转站/心得（notes）/{f}/正文.md")
        for stem in note["images"]:
            rels.add(f"作品中转站/心得（notes）/{f}/images/{stem}.png")
    return rels


SECRET_LINE_RE = re.compile(
    r"(?i)(authorization|api[_-]?key|access[_-]?key|secret|token|password|passwd|credential|aws_|\.env)"
)
SECRET_VALUE_RE = re.compile(
    r"(?i)((?:authorization|api[_-]?key|access[_-]?key|secret|token|password|passwd)\s*[=:]\s*)\S+"
)
SCRIPT_SRC_RE = re.compile(
    r"""<(?:script|link)[^>]+(?:src|href)\s*=\s*["']([^"']+\.js[^"']*)["']""",
    re.I,
)

HTTP_BODY_HARD_CAP = 20_000_000


def redact(text: str) -> str:
    if not text:
        return text
    out_lines = []
    for line in text.splitlines():
        if SECRET_LINE_RE.search(line):
            out_lines.append(SECRET_VALUE_RE.sub(r"\1[REDACTED]", line))
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


def log(*a):
    s = " ".join(str(x) for x in a)
    s = redact(s)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(s + "\n")
    try:
        print(s, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        sys.stdout.buffer.write((s + "\n").encode(enc, "replace"))
        sys.stdout.buffer.flush()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_png_ihdr(path: Path) -> tuple[int, int, int, int]:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError(f"not a PNG signature: {path}")
    length, chunk = struct.unpack(">I4s", data[8:16])
    if chunk != b"IHDR" or length < 13:
        raise RuntimeError(f"missing PNG IHDR: {path}")
    width, height, bit_depth, color_type = struct.unpack(">IIBB", data[16:26])
    return width, height, bit_depth, color_type


def checks_ok(checks) -> bool:
    """Return True only when checks is a non-empty dict and every value is true.

    The previous publish script used ``all(checks).values()``, which does not
    validate values and is always truthy. Do not repeat that mistake.
    """
    if not isinstance(checks, dict) or not checks:
        return False
    return all(bool(value) for value in checks.values())


def run(cmd, cwd=None, check=True, timeout=180, log_output=True):
    log("RUN", " ".join(str(x) for x in cmd), "cwd=", cwd or "")
    try:
        r = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or "") if isinstance(e.stdout, str) else (e.stdout or b"").decode("utf-8", "replace")
        err = (e.stderr or "") if isinstance(e.stderr, str) else (e.stderr or b"").decode("utf-8", "replace")
        if log_output:
            log("TIMEOUT", timeout, "stdout", redact(out)[-4000:], "stderr", redact(err)[-4000:])
        else:
            log("TIMEOUT", timeout, "output suppressed")
        raise RuntimeError(f"command timed out after {timeout}s: {cmd}") from e
    if log_output:
        if r.stdout:
            log("stdout", redact(r.stdout)[-8000:])
        if r.stderr:
            log("stderr", redact(r.stderr)[-8000:])
    else:
        log("output suppressed for this command; exit follows")
    log("exit", r.returncode)
    if check and r.returncode != 0:
        raise RuntimeError(f"command failed ({r.returncode}): {cmd}")
    return r


def git_tip(repo: Path) -> tuple[str, str]:
    full = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    short = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=repo, text=True).strip()
    return full, short


def porcelain(repo: Path) -> str:
    return run(["git", "status", "--porcelain"], cwd=repo, timeout=60).stdout


def assert_tree_clean_enough(status: str, allow_staging: bool = True) -> None:
    leftover = []
    for line in status.splitlines():
        text = line.strip()
        if not text:
            continue
        path = text[3:] if len(text) >= 4 else text
        if allow_staging and any(
            f"心得（notes）/{note['folder']}" in path for note in NOTES
        ):
            continue
        leftover.append(line)
    if leftover:
        log("DIRTY_TREE", status)
        raise RuntimeError("working tree is not clean; stop before changes")
    if status.strip():
        log("DIRTY_ONLY_STAGING", status)


def snapshot_index() -> dict:
    data = json.loads(INDEX.read_text(encoding="utf-8"))
    notes = data["notes"]
    slugs = [n.get("slug") for n in notes]
    return {
        "count": len(notes),
        "slugs": slugs,
        "present_new_slugs": [n["slug"] for n in NOTES if n["slug"] in slugs],
        "has_protected": PROTECTED in slugs,
        "missing_required": [s for s in REQUIRED_HISTORICAL_SLUGS if s not in slugs],
    }


def expected_files(note) -> dict:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    files = manifest[note["folder"]]
    want = {"正文.md", "心得.json"} | {f"images/{s}.png" for s in note["images"]}
    if set(files) != want:
        raise RuntimeError(f"manifest for {note['folder']} lists unexpected files: {sorted(files)}")
    return files


def verify_folder_files(note, folder: Path, label: str) -> None:
    if not folder.is_dir():
        raise RuntimeError(f"{label} folder missing: {folder}")
    for found in folder.rglob("PUBLIC_REWRITE_RULES.md"):
        raise RuntimeError(f"PUBLIC_REWRITE_RULES.md found in {label} folder {folder}")
    want = expected_files(note)
    present = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    extra = present - set(want)
    missing = set(want) - present
    if extra or missing:
        raise RuntimeError(f"{label} {folder}: extra={sorted(extra)} missing={sorted(missing)}")
    for rel, digest in want.items():
        got = sha256_file(folder / rel)
        if got != digest:
            raise RuntimeError(f"{label} sha256 mismatch for {note['folder']}/{rel}: {got}")
    for stem in note["images"]:
        png = folder / "images" / f"{stem}.png"
        width, height, bit_depth, color_type = read_png_ihdr(png)
        log("png ihdr", note["folder"], stem, width, height, "bit_depth", bit_depth, "color_type", color_type)
    cfg = json.loads((folder / "心得.json").read_text(encoding="utf-8"))
    for key in ("mainTitle", "subtitle", "slug"):
        if cfg.get(key) != note[key]:
            raise RuntimeError(f"{label} 心得.json {key} mismatch: {cfg.get(key)!r}")
    if not cfg.get("summary"):
        raise RuntimeError(f"{label} 心得.json has no summary")
    text = (folder / "正文.md").read_text(encoding="utf-8")
    slug = note["slug"]
    if "notes-assets" in text:
        raise RuntimeError(f"{label} markdown contains notes-assets")
    if f"notes/{slug}/notes/" in text:
        raise RuntimeError(f"{label} markdown has nested notes/slug path")
    if f"notes/{slug}/images/" in text:
        raise RuntimeError(f"{label} staging body already has a site object-key path; refuse to ingest")
    for stem in note["images"]:
        if f"](images/{stem}.png)" not in text:
            raise RuntimeError(f"{label} staging markdown missing relative image path images/{stem}.png")
    refs = re.findall(r"\]\((images/[^)]+)\)", text)
    if sorted(refs) != sorted(f"images/{s}.png" for s in note["images"]):
        raise RuntimeError(f"{label} staging markdown image refs unexpected: {refs}")
    log(label, "ok", folder, "files", len(want))


def unpack_pack() -> None:
    if PACK_ROOT.exists():
        shutil.rmtree(PACK_ROOT)
    if not PACK_TAR.exists():
        raise RuntimeError("pack tarball missing: " + str(PACK_TAR))
    PACK_ROOT.mkdir(parents=True)
    with tarfile.open(PACK_TAR, "r:gz") as tf:
        names = tf.getnames()
        if any("PUBLIC_REWRITE_RULES" in n for n in names):
            raise RuntimeError("tarball unexpectedly contains PUBLIC_REWRITE_RULES.md")
        try:
            tf.extractall(PACK_ROOT, filter="data")
        except TypeError:
            tf.extractall(PACK_ROOT)
    log("unpacked pack", PACK_TAR, "names", len(names))


def record_cfg_hashes(note, when: str) -> dict:
    cfg = dest_of(note) / "心得.json"
    data = json.loads(cfg.read_text(encoding="utf-8"))
    payload = {
        "when": when,
        "bytes": cfg.stat().st_size,
        "sha256": sha256_file(cfg),
        "has_revisions": "revisions" in data,
        "mainTitle": data.get("mainTitle"),
        "subtitle": data.get("subtitle"),
        "slug": data.get("slug"),
        "summary_present": bool(data.get("summary")),
    }
    log("CFG_HASH", note["folder"], payload)
    return payload


def pull_before_changes() -> dict:
    status = porcelain(BASE)
    assert_tree_clean_enough(status, allow_staging=True)
    before_full, before_short = git_tip(BASE)
    log("BEFORE_TIP", before_full, before_short)
    try:
        direct = run(
            ["git", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20", "pull", "--ff-only"],
            cwd=BASE,
            check=False,
            timeout=90,
        )
    except RuntimeError as e:
        raise RuntimeError(f"git pull --ff-only failed or timed out; stop: {e}") from e
    if direct.returncode != 0:
        raise RuntimeError(
            "git pull --ff-only failed; stop without merging or changing scope: "
            + ((direct.stderr or direct.stdout or "")[-800:])
        )
    after_full, after_short = git_tip(BASE)
    origin_full = subprocess.check_output(
        ["git", "rev-parse", "origin/main"], cwd=BASE, text=True
    ).strip()
    log("PULL_DIRECT_OK", after_full, after_short, "origin/main", origin_full)
    if after_full != origin_full:
        raise RuntimeError(
            f"after pull, HEAD {after_full} does not match origin/main {origin_full}; stop"
        )
    return {
        "how": "direct",
        "before_full": before_full,
        "after_full": after_full,
        "origin_main": origin_full,
        "stdout": redact(direct.stdout or "").strip(),
    }


def land_staging(note) -> None:
    dest = dest_of(note)
    STAGE_NOTES.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise RuntimeError("staging destination already exists; stop instead of overwriting: " + str(dest))
    src = PACK_ROOT / note["folder"]
    verify_folder_files(note, src, "pack")
    shutil.copytree(src, dest)
    log("landed staging", src, "->", dest)
    verify_folder_files(note, dest, "staging")


def cleanup_harness_output() -> None:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
        log("removed harness output", OUT_DIR)


def build_harness() -> Path:
    assert HARNESS.exists(), HARNESS
    assert PROFILE.exists(), PROFILE
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    b = run(["dotnet", "build", str(HARNESS), "-c", "Release", "-o", str(OUT_DIR)], cwd=str(HARNESS.parent), check=False, timeout=300)
    if b.returncode != 0:
        raise RuntimeError(f"EloNotePublish build failed: {b.returncode}")
    exe = OUT_DIR / "EloNotePublish.exe"
    if not exe.exists():
        raise RuntimeError("EloNotePublish.exe missing after build: " + str(exe))
    return exe


def publish_with_elo_harness(exe: Path, note) -> list[str]:
    if SITE.name != "PersonalSite" or SITE.parent != BASE:
        raise RuntimeError("refusing to publish outside the existing PersonalSite path")
    dest = dest_of(note)
    r = run([str(exe), str(PROFILE), str(dest)], cwd=str(OUT_DIR), check=False, timeout=300)
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0 or "FAIL:" in out:
        raise RuntimeError(f"EloNotePublish failed for {note['folder']}: {r.returncode}")
    ingested = []
    for line in out.splitlines():
        if line.startswith("OK ingested="):
            ingested = [x for x in line[len("OK ingested="):].split(",") if x]
    want = object_keys(note)
    if sorted(ingested) != sorted(want):
        raise RuntimeError(f"EloNotePublish ingested unexpected objects for {note['folder']}: {ingested}; expected {want}")
    log("PUBLISH_OK", note["folder"], ingested)
    return ingested


def verify_note(note, before_slugs: list[str], expected_count: int) -> dict:
    slug = note["slug"]
    md = NOTES_DIR / f"{slug}.md"
    assert md.exists(), md
    text = md.read_text(encoding="utf-8")
    keys = object_keys(note)
    refs = re.findall(r"\]\(([^)]*images/[^)]+)\)", text)
    log("md image refs", slug, refs)
    for key, stem in zip(keys, note["images"]):
        if key not in text:
            raise RuntimeError("published markdown missing site object key " + key)
        if f"notes/{slug}/images/{stem}.png" in text:
            raise RuntimeError("published markdown still points at png instead of webp: " + stem)
        if f"images/{stem}.png" in text and f"](images/{stem}.png)" in text:
            raise RuntimeError("published markdown still has staging-relative image path: " + stem)
    if sorted(refs) != sorted(keys):
        raise RuntimeError(f"published markdown image refs unexpected for {slug}: {refs}")
    if "notes-assets" in text:
        raise RuntimeError("published markdown still contains notes-assets")
    if f"notes/{slug}/notes/" in text:
        raise RuntimeError("published markdown has nested notes/slug path")
    if f"notes/{slug}/images/notes/" in text:
        raise RuntimeError("published markdown has stacked image prefix")

    data = json.loads(INDEX.read_text(encoding="utf-8"))
    notes = data["notes"]
    prot = [n for n in notes if n.get("slug") == PROTECTED]
    assert len(prot) == 1, "protected slug missing or duplicated"
    hits = [n for n in notes if n.get("slug") == slug or n.get("folder") == note["folder"]]
    assert len(hits) == 1, "expected exactly one index entry for " + slug
    entry = hits[0]
    assert entry.get("slug") == slug
    assert entry.get("folder") == note["folder"]
    if entry.get("mainTitle") != note["mainTitle"] or entry.get("subtitle") != note["subtitle"]:
        raise RuntimeError(f"index entry titles mismatch for {slug}: {entry.get('mainTitle')!r} | {entry.get('subtitle')!r}")
    previews = entry.get("previewObjects") or []
    images = entry.get("images") or []
    image_keys = [im.get("objectKey") for im in images]
    if not previews or previews[0] not in keys:
        raise RuntimeError(f"previewObjects unexpected for {slug}: {previews}")
    if sorted(image_keys) != sorted(keys):
        raise RuntimeError(f"index images unexpected for {slug}: {image_keys}")
    dumped = json.dumps(entry, ensure_ascii=False)
    if "notes-assets" in dumped or f"notes/{slug}/notes/" in dumped:
        raise RuntimeError("index entry has bad image path for " + slug)

    after_slugs = [n.get("slug") for n in notes]
    missing = [s for s in before_slugs if s not in after_slugs]
    if missing:
        raise RuntimeError("historical index slugs missing after ingest: " + ", ".join(missing))
    if len(notes) != expected_count:
        raise RuntimeError(f"index count unexpected after {slug}: {len(notes)} expected {expected_count}")

    placeholders = {}
    for key in keys:
        ph = SITE / "public" / "placeholders" / Path(key)
        size = ph.stat().st_size if ph.exists() else 0
        placeholders[key] = size
        if size < 500:
            raise RuntimeError("placeholder webp missing or too small: " + str(ph))
        bad = SITE / "public" / "notes-assets" / Path(key).name
        if bad.exists():
            log("WARN notes-assets contains", bad)

    body = entry.get("body") or {}
    tags = body.get("tags") or []
    pack_path = ENTRIES / f"{note['folder']}.json"
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
    assert pack.get("slug") == slug
    pack_tags = (pack.get("body") or {}).get("tags") or []
    if not tags and pack_tags:
        body = dict(body)
        body["tags"] = pack_tags
        if not body.get("description"):
            body["description"] = (pack.get("body") or {}).get("description") or entry.get("summary") or ""
        entry["body"] = body
        INDEX.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        tags = pack_tags
        log("merged pack tags", slug, pack_tags)
    elif tags != pack_tags:
        log("WARN tags differ from pack", slug, tags, pack_tags)
    else:
        log("tags already present", slug, tags)
    log("VERIFY_OK", slug, "index_count", len(notes))
    return {
        "slug": slug,
        "md": str(md),
        "objectKeys": keys,
        "previewObjects": previews,
        "indexImages": image_keys,
        "placeholders": placeholders,
        "tags": tags,
        "index_count": len(notes),
    }


def save_result(payload: dict) -> None:
    existing = {}
    if RESULT.exists():
        try:
            existing = json.loads(RESULT.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = {}
    existing.update(payload)
    if "fail" not in payload:
        existing.pop("fail", None)
    RESULT.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def phase_preflight() -> dict:
    log("START four-notes preflight")
    missing = []
    for label, path in [
        ("base", BASE),
        ("site", SITE),
        ("index", INDEX),
        ("profile", PROFILE),
        ("harness", HARNESS),
        ("pack_tar", PACK_TAR),
    ]:
        if not path.exists():
            missing.append(f"{label}:{path}")
    if missing:
        raise RuntimeError("preflight missing paths: " + ", ".join(missing))
    if SITE.name != "PersonalSite" or not (SITE / "package.json").exists():
        raise RuntimeError("PersonalSite path is not the existing production tree")
    unpack_pack()
    for note in NOTES:
        verify_folder_files(note, PACK_ROOT / note["folder"], "pack")
        entry = json.loads((ENTRIES / f"{note['folder']}.json").read_text(encoding="utf-8"))
        assert entry.get("slug") == note["slug"]
    status = porcelain(BASE)
    branch = run(["git", "status", "-sb"], cwd=BASE, timeout=60).stdout.strip()
    tip, _ = git_tip(BASE)
    origin_full = subprocess.check_output(["git", "rev-parse", "origin/main"], cwd=BASE, text=True).strip()
    index_info = snapshot_index()
    payload = {
        "branch_status": branch,
        "tip": tip,
        "origin_main": origin_full,
        "dirty": status,
        "index_count": index_info["count"],
        "present_new_slugs": index_info["present_new_slugs"],
        "missing_required": index_info["missing_required"],
        "staging_dest_exists": {n["folder"]: dest_of(n).exists() for n in NOTES},
        "site_md_exists": {n["slug"]: (NOTES_DIR / f"{n['slug']}.md").exists() for n in NOTES},
        "index_slugs": index_info["slugs"],
    }
    log("PREFLIGHT", payload)
    assert_tree_clean_enough(status, allow_staging=False)
    save_result({"preflight": payload})
    return payload


def phase_land_publish() -> dict:
    log("-----")
    log("START four-notes land-publish")
    pull_info = pull_before_changes()
    if pull_info["after_full"] != BASE_TIP:
        raise RuntimeError(f"tip after pull is {pull_info['after_full']}, expected {BASE_TIP}; stop and re-check scope")
    before_index = snapshot_index()
    log("INDEX_BEFORE", before_index["count"], "present_new", before_index["present_new_slugs"])
    if before_index["count"] != EXPECTED_INDEX_BEFORE:
        raise RuntimeError(
            f"expected index count {EXPECTED_INDEX_BEFORE} before ingest, got {before_index['count']}; stop without overwriting"
        )
    if before_index["present_new_slugs"]:
        raise RuntimeError("some new slugs already in index: " + ", ".join(before_index["present_new_slugs"]))
    if before_index["missing_required"]:
        raise RuntimeError("required historical slugs missing before ingest: " + ", ".join(before_index["missing_required"]))
    for note in NOTES:
        if (NOTES_DIR / f"{note['slug']}.md").exists():
            raise RuntimeError("site markdown already exists: " + note["slug"])
    if not MANIFEST.exists():
        unpack_pack()
    for note in NOTES:
        land_staging(note)
    exe = build_harness()
    results = []
    known_slugs = list(before_index["slugs"])
    publish_ok = False
    try:
        for i, note in enumerate(NOTES):
            cfg_before = record_cfg_hashes(note, "before_elo")
            ingested = publish_with_elo_harness(exe, note)
            cfg_after = record_cfg_hashes(note, "after_elo")
            if cfg_after["mainTitle"] != note["mainTitle"] or cfg_after["subtitle"] != note["subtitle"] or cfg_after["slug"] != note["slug"]:
                raise RuntimeError("心得.json lost mainTitle, subtitle, or slug after EloNotePublish: " + note["folder"])
            if not cfg_after["summary_present"]:
                raise RuntimeError("心得.json lost summary after EloNotePublish: " + note["folder"])
            info = verify_note(note, known_slugs, EXPECTED_INDEX_BEFORE + i + 1)
            info["ingested"] = ingested
            info["cfg_normalized"] = cfg_before["sha256"] != cfg_after["sha256"]
            results.append(info)
            known_slugs.append(note["slug"])
        after = snapshot_index()
        if after["count"] != EXPECTED_INDEX_BEFORE + len(NOTES):
            raise RuntimeError(f"expected index count {EXPECTED_INDEX_BEFORE + len(NOTES)} after ingest, got {after['count']}")
        lost = [s for s in before_index["slugs"] if s not in after["slugs"]]
        if lost:
            raise RuntimeError("historical slugs lost: " + ", ".join(lost))
        added = [s for s in after["slugs"] if s not in before_index["slugs"]]
        if sorted(added) != sorted(n["slug"] for n in NOTES):
            raise RuntimeError("index added unexpected slugs: " + ", ".join(added))
        publish_ok = True
    finally:
        if publish_ok:
            cleanup_harness_output()
        else:
            log("keeping harness output for diagnosis", OUT_DIR)
    payload = {
        "pull": pull_info,
        "notes": results,
        "index_before": {"count": before_index["count"], "slugs": before_index["slugs"]},
        "index_after": {"count": after["count"], "slugs": after["slugs"], "added": added},
    }
    log("ALL_OK_LAND_PUBLISH", json.dumps({"index_before": before_index["count"], "index_after": after["count"], "added": added}, ensure_ascii=False))
    save_result({"land_publish": payload})
    return payload


def list_changed_paths() -> list[str]:
    r = run(["git", "-c", "core.quotepath=false", "status", "--porcelain", "-uall"], cwd=BASE, timeout=60)
    paths = []
    for line in r.stdout.splitlines():
        if not line.strip():
            continue
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        paths.append(path.strip('"').replace("\\", "/"))
    return paths


def phase_commit_push() -> dict:
    log("START four-notes commit-push")
    if OUT_DIR.exists():
        cleanup_harness_output()
    status = porcelain(BASE)
    if not status.strip():
        raise RuntimeError("working tree is clean; nothing to commit")
    allowed = allowed_commit_rels()
    changed = list_changed_paths()
    log("changed paths", changed)
    unexpected = [p for p in changed if p not in allowed]
    if unexpected:
        raise RuntimeError("unexpected changed paths; stop: " + ", ".join(unexpected))
    if any("PUBLIC_REWRITE_RULES" in p for p in changed):
        raise RuntimeError("refusing to touch PUBLIC_REWRITE_RULES.md")
    for rel in sorted(allowed):
        flag = ["-f"] if rel.endswith(".png") else []
        run(["git", "add", *flag, "--", rel], cwd=BASE, timeout=60)
    staged = run(["git", "-c", "core.quotepath=false", "diff", "--cached", "--name-only"], cwd=BASE, timeout=60).stdout.splitlines()
    staged_norm = [p.strip().strip('"').replace("\\", "/") for p in staged if p.strip()]
    log("staged", staged_norm)
    bad = [p for p in staged_norm if p not in allowed]
    missing = [p for p in allowed if p not in staged_norm]
    if bad or missing:
        run(["git", "reset", "HEAD"], cwd=BASE, timeout=60, check=False)
        raise RuntimeError(f"staged paths mismatch; bad={bad} missing={missing}")
    run(["git", "commit", "-m", COMMIT_MESSAGE], cwd=BASE, timeout=60)
    commit_full, commit_short = git_tip(BASE)
    log("COMMIT_OK", commit_full, commit_short)
    parent = subprocess.check_output(["git", "rev-parse", "HEAD^"], cwd=BASE, text=True).strip()
    pushed = run(
        ["git", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20", "push", "origin", "main"],
        cwd=BASE,
        check=False,
        timeout=120,
    )
    payload = {
        "commit_full": commit_full,
        "commit_short": commit_short,
        "parent": parent,
        "commit_message": COMMIT_MESSAGE,
        "staged": staged_norm,
    }
    if pushed.returncode != 0:
        payload["push_how"] = "failed-stopped"
        payload["push_error"] = redact((pushed.stderr or pushed.stdout or "push failed")[-800:])
        save_result({"commit": payload})
        raise RuntimeError("git push failed; stopped without deploying: " + payload["push_error"])
    payload["push_how"] = "direct"
    payload["push_output"] = redact(pushed.stderr or pushed.stdout or "").strip()
    save_result({"commit": payload})
    log("ALL_OK_COMMIT_PUSH", payload)
    return payload


def summarize_deploy_output(text: str) -> str:
    kept = []
    for line in redact(text or "").splitlines():
        if SECRET_LINE_RE.search(line) and "备份" not in line:
            continue
        if re.search(r"(备份|deploy|success|FAIL|error|Error|npm|built|upload|CDN|完成|失败|OK)", line, re.I):
            kept.append(line)
    return "\n".join(kept[-80:])


def phase_pull_and_deploy() -> dict:
    log("START four-notes deploy")
    if SITE.name != "PersonalSite" or not (SITE / "package.json").exists():
        raise RuntimeError("refusing to deploy: PersonalSite path is not the existing production tree")
    before_full, _ = git_tip(BASE)
    log("DEPLOY_PRE_TIP", before_full)
    try:
        pulled = run(
            ["git", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=20", "pull", "--ff-only"],
            cwd=BASE,
            check=False,
            timeout=90,
        )
    except RuntimeError as e:
        raise RuntimeError(f"pre-deploy git pull --ff-only failed or timed out; stop: {e}") from e
    if pulled.returncode != 0:
        raise RuntimeError("pre-deploy git pull --ff-only failed; stop: " + ((pulled.stderr or pulled.stdout or "")[-800:]))
    after_full, after_short = git_tip(BASE)
    origin_full = subprocess.check_output(["git", "rev-parse", "origin/main"], cwd=BASE, text=True).strip()
    log("DEPLOY_PULL_OK", after_full, after_short, "origin/main", origin_full)
    if after_full != before_full:
        raise RuntimeError(f"deploy pull moved tip unexpectedly {before_full} -> {after_full}; stop")
    if after_full != origin_full:
        raise RuntimeError(f"after pre-deploy pull, HEAD {after_full} does not match origin/main {origin_full}; stop")
    status = porcelain(BASE)
    if status.strip():
        raise RuntimeError("working tree not clean before deploy; stop: " + status)
    npm = "npm.cmd" if os.name == "nt" else "npm"
    deploy = run([npm, "run", "deploy"], cwd=str(SITE), check=False, timeout=900, log_output=False)
    combined = (deploy.stdout or "") + "\n" + (deploy.stderr or "")
    summary = summarize_deploy_output(combined)
    log("DEPLOY_SUMMARY", summary)
    if deploy.returncode != 0:
        raise RuntimeError(f"npm run deploy failed: {deploy.returncode}")
    m = re.search(r"(/www/backup/duhongbo.com/\d{8}-\d{6})", combined)
    backup = m.group(1) if m else ""
    if not backup:
        log("WARN_NO_BACKUP_PATH")
    log("DEPLOY_OK", backup)
    payload = {
        "tip_full": after_full,
        "backup": backup,
        "deploy_ok": True,
        "deploy_exit": deploy.returncode,
        "deploy_summary": summary,
    }
    save_result({"deploy": payload})
    return payload


def http_fetch(url: str, timeout: int = 30, read_body: bool = False, read_complete: bool = False) -> dict:
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(url + f"{sep}cb={int(time.time())}", method="GET", headers={"User-Agent": "four-notes-publish-check/1.0", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            length = resp.headers.get("Content-Length")
            body = b""
            if read_body:
                body = resp.read(HTTP_BODY_HARD_CAP + 1)[:HTTP_BODY_HARD_CAP] if read_complete else resp.read(2_000_000)
            else:
                body = resp.read()
            return {
                "url": url,
                "status": resp.getcode(),
                "content_type": resp.headers.get("Content-Type"),
                "content_length": length,
                "bytes": len(body),
                "body": body,
            }
    except urllib.error.HTTPError as e:
        return {"url": url, "status": e.code, "content_type": e.headers.get("Content-Type") if e.headers else None, "bytes": 0, "body": b"", "error": str(e)}
    except Exception as e:
        return {"url": url, "status": 0, "bytes": 0, "body": b"", "error": type(e).__name__ + ": " + str(e)}


def phase_http_check() -> dict:
    log("START four-notes http")
    home = http_fetch("https://duhongbo.com/", read_body=True)
    html = home["body"].decode("utf-8", "replace")
    srcs = []
    for s in SCRIPT_SRC_RE.findall(html):
        if s not in srcs:
            srcs.append(s)
    bundles = {}
    for s in srcs:
        url = urllib.parse.urljoin("https://duhongbo.com/", s)
        raw = http_fetch(url, timeout=60, read_body=True, read_complete=True)
        bundles[url] = raw["body"].decode("utf-8", "replace")
    bundle_text = "\n".join(bundles.values())
    bundle_slugs = sorted(set(re.findall(r"n-\d{8}-\d{6}", bundle_text)))
    out = {"home_status": home.get("status"), "bundle_urls": list(bundles), "bundle_slug_count": len(bundle_slugs), "bundle_slugs": bundle_slugs, "notes": {}}
    all_ok = home.get("status") == 200 and bool(bundles)
    for note in NOTES:
        slug = note["slug"]
        page_url = f"https://duhongbo.com/notes/{slug}"
        page = http_fetch(page_url, read_body=True)
        checks = {
            "page_status_200": page.get("status") == 200,
            "bundle_has_slug": slug in bundle_text,
            "bundle_has_main_title": note["mainTitle"] in bundle_text,
            "bundle_has_subtitle": note["subtitle"] in bundle_text,
            "bundle_no_notes_assets": not re.search(rf"notes-assets[^\"']*{re.escape(slug)}", bundle_text),
            "bundle_no_nested_path": f"notes/{slug}/notes/" not in bundle_text,
        }
        cdn = {}
        for key in object_keys(note):
            checks["bundle_has_" + key] = key in bundle_text
            url = "https://cdn.duhongbo.com/" + key
            c = http_fetch(url)
            body = c.get("body") or b""
            ok = c.get("status") == 200 and "image/webp" in str(c.get("content_type") or "").lower() and body[:4] == b"RIFF" and body[8:12] == b"WEBP"
            cdn[url] = {"status": c.get("status"), "content_type": c.get("content_type"), "bytes": len(body), "webp_magic": body[:4] == b"RIFF" and body[8:12] == b"WEBP", "ok": ok}
        note_ok = all(checks.values()) and all(v["ok"] for v in cdn.values())
        all_ok = all_ok and note_ok
        out["notes"][slug] = {"page_url": page_url, "page_status": page.get("status"), "checks": checks, "cdn": cdn, "ok": note_ok}
        log("HTTP_NOTE", slug, note_ok, checks, cdn)
    rules = http_fetch("https://duhongbo.com/PUBLIC_REWRITE_RULES.md", read_body=True)
    rules_is_html = "text/html" in str(rules.get("content_type") or "").lower()
    out["public_rewrite_rules"] = {"status": rules.get("status"), "content_type": rules.get("content_type"), "spa_html_fallback": rules_is_html}
    all_ok = all_ok and rules_is_html
    out["overall_ok"] = all_ok
    log("HTTP_OVERALL", all_ok, "bundle_slug_count", len(bundle_slugs), out["public_rewrite_rules"])
    save_result({"http": out})
    if not all_ok:
        raise RuntimeError("HTTP checks failed")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["preflight", "land-publish", "commit-push", "deploy", "http"], required=True)
    args = parser.parse_args()
    LOG.parent.mkdir(parents=True, exist_ok=True)
    {
        "preflight": phase_preflight,
        "land-publish": phase_land_publish,
        "commit-push": phase_commit_push,
        "deploy": phase_pull_and_deploy,
        "http": phase_http_check,
    }[args.phase]()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("FAIL", type(e).__name__, e)
        save_result({"fail": {"type": type(e).__name__, "message": str(e)}})
        raise
