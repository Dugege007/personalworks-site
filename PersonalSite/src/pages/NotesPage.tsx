import { useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { FilterRow } from "../components/work/FilterRow";
import { lexicon } from "../content/lexicon";
import {
  disabledNoteTagFacets,
  filterNotesByTags,
  noteTagFacetValues,
  noteUntaggedKey,
  noteUntaggedLabel,
  occupiedNoteTags,
  parseNoteTagQuery,
  selectedNoteTagFacets,
  toggleNoteTagParam,
} from "../content/notes/tagFilter";
import { archiveIndexByNavId } from "../content/site";
import { queryNotes } from "../ia/query";
import { assetUrl } from "../lib/assets";
import "../styles/placeholder.css";

const commonTagCount = 7;
// 旧分享地址可带任意标签名。仅“无标签”使用替代文案。
const tagCaptions: Record<string, string> = Object.create(null);
tagCaptions[noteUntaggedKey] = noteUntaggedLabel;

export function NotesPage() {
  const notes = useMemo(() => queryNotes({ source: "notes" }), []);
  const [params, setParams] = useSearchParams();
  const [expanded, setExpanded] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const filterSignature = params.toString();
  const query = useMemo(() => parseNoteTagQuery(new URLSearchParams(filterSignature)), [filterSignature]);
  const tagValues = useMemo(() => noteTagFacetValues(notes), [notes]);
  const visible = useMemo(() => filterNotesByTags(notes, query), [notes, query]);
  const occupied = useMemo(() => occupiedNoteTags(visible), [visible]);
  const selected = selectedNoteTagFacets(query);
  const hasFilter = selected.length > 0;
  // 常用项沿用全库篇数顺序。旧链接里的标签即使不再有稿，也要能逐项取消。
  const common = tagValues.filter((value, index) => index < commonTagCount || value === noteUntaggedKey);
  const baseOptions = expanded ? tagValues : common;
  const options = [...new Set([...baseOptions, ...selected])];

  /**
   * 点选自由标签或「无标签」。语义项不写入 tag 参数。
   */
  function handleToggle(value: string) {
    if (!baseOptions.includes(value)) toggleRef.current?.focus();
    setParams(toggleNoteTagParam(params, value));
  }

  /**
   * 去掉标签筛选，列表恢复为全部心得。
   */
  function handleClear() {
    const next = new URLSearchParams(params);
    next.delete("tag");
    next.delete("untagged");
    setExpanded(false);
    toggleRef.current?.focus();
    setParams(next);
  }

  return (
    <div className="page" data-theme={lexicon.notes.key}>
      <div className="page-kicker">
        {archiveIndexByNavId(lexicon.notes.key)} / {lexicon.notes.deco}
      </div>
      <h1>{lexicon.notes.zh}</h1>
      <p className="page-lead">
        阅读向栏目，不进入主页滚动。列表从文章图组中最多取出三张作预览。手绘作为其中一篇收录。
      </p>
      {options.length > 0 ? (
        <div
          className="filter-board note-filters"
          onKeyDown={(event) => {
            if (event.key === "Escape" && expanded) {
              setExpanded(false);
              toggleRef.current?.focus();
            }
          }}
        >
          <div className="filter-toolbar">
            <span className="filter-count" role="status">
              {visible.length} 篇{hasFilter ? ` · 已选 ${selected.length} 项` : ""}
            </span>
            {hasFilter ? (
              <button type="button" className="filter-clear" onClick={handleClear}>
                清除筛选
              </button>
            ) : null}
            {common.length < tagValues.length ? (
              <button
                ref={toggleRef}
                type="button"
                className="note-tag-toggle"
                aria-expanded={expanded}
                aria-controls="note-tag-options"
                onClick={() => setExpanded((open) => !open)}
              >
                {expanded ? "收起标签" : "全部标签"}
              </button>
            ) : null}
          </div>
          <div id="note-tag-options">
            <FilterRow
              label="标签"
              values={options}
              selected={selected}
              disabled={disabledNoteTagFacets(options, occupied, query)}
              captions={tagCaptions}
              onToggle={handleToggle}
            />
          </div>
        </div>
      ) : null}
      {visible.length === 0 && hasFilter ? (
        <p className="note">当前筛选没有心得。</p>
      ) : (
        <div className="note-list">
          {visible.map((note) => (
            <Link className="note-card" key={note.slug} to={`/${lexicon.notes.key}/${note.slug}`}>
              <small>{note.date}</small>
              <h2>{note.title}</h2>
              <p>{note.summary}</p>
              {note.previewImages.length > 0 ? (
                <div className="note-previews" aria-hidden="true">
                  {note.previewImages.map((src) =>
                    src.includes("/") ? (
                      <img key={src} src={assetUrl(src)} loading="lazy" alt="" />
                    ) : (
                      <span className="note-preview" key={src}>
                        {src}
                      </span>
                    ),
                  )}
                </div>
              ) : null}
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
