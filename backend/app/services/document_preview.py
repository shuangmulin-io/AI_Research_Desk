import json
import re
from typing import Any, Dict, List, Optional

from app.models.entities import ChunkEntity, DocumentEntity


_PAGE_RE = re.compile(r"\bPage\s+(\d+)\b", re.IGNORECASE)
_SECTION_QUOTED_RE = re.compile(r"Section\s+'([^']+)'", re.IGNORECASE)


def _merge_overlapping_texts(texts: List[str], max_overlap_words: int = 45) -> str:
    """Stitches ordered overlapping child chunks into clean, deduplicated text."""
    cleaned = [t.strip() for t in texts if t and t.strip()]
    if not cleaned:
        return ""
    merged = cleaned[0]
    for nxt in cleaned[1:]:
        prev_words = merged.split()
        next_words = nxt.split()
        max_k = min(max_overlap_words, len(prev_words), len(next_words))
        overlap_k = 0
        # Exact suffix/prefix match first, then case-insensitive fallback
        for k in range(max_k, 2, -1):
            if prev_words[-k:] == next_words[:k]:
                overlap_k = k
                break
        if overlap_k == 0:
            prev_lower = [w.lower() for w in prev_words[-max_k:]] if max_k > 0 else []
            next_lower = [w.lower() for w in next_words[:max_k]] if max_k > 0 else []
            for k in range(max_k, 2, -1):
                if prev_lower[-k:] == next_lower[:k]:
                    overlap_k = k
                    break
        if overlap_k > 0:
            tail = " ".join(next_words[overlap_k:])
            if tail:
                merged = f"{merged} {tail}"
        else:
            merged = f"{merged}\n\n{nxt}"
    return merged


def _safe_parse_meta(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _extract_heading_from_locator(locator: str) -> str:
    if not locator:
        return ""
    m = _SECTION_QUOTED_RE.search(locator)
    if m:
        return m.group(1).strip()
    if ">" in locator:
        part = locator.rsplit(">", 1)[-1].strip()
        # Strip trailing [Table N] / [OCR] / (Part N) annotations
        part = re.sub(r"\s*\[[^\]]+\]\s*$", "", part).strip()
        part = re.sub(r"\s*\)$", "", part).strip()
        return part
    return ""


def _resolve_matched_section_index(
    sections: List[Dict[str, Any]], locator: Optional[str]
) -> Optional[int]:
    if not locator or not sections:
        return None
    target = locator.strip()
    if not target:
        return None
    target_lower = target.lower()

    # 1. Exact locator match
    for sec in sections:
        for sec_loc in sec["_locators"]:
            if sec_loc == target:
                return sec["index"]

    # 2. Substring locator match
    for sec in sections:
        for sec_loc in sec["_locators"]:
            sl = sec_loc.lower()
            if target_lower in sl or sl in target_lower:
                return sec["index"]

    # 3. Page number match for PDFs
    page_match = _PAGE_RE.search(target)
    if page_match:
        target_page = int(page_match.group(1))
        for sec in sections:
            if sec["page"] == target_page:
                return sec["index"]

    # 4. Heading match
    target_heading = _extract_heading_from_locator(target).lower()
    if target_heading:
        for sec in sections:
            sh = (sec["heading"] or "").strip().lower()
            if sh and (target_heading == sh or target_heading in sh or sh in target_heading):
                return sec["index"]

    return None


def build_document_preview(
    doc: DocumentEntity,
    chunks: List[ChunkEntity],
    locator: Optional[str] = None,
    section_offset: int = 0,
    section_limit: int = 100,
) -> Dict[str, Any]:
    """Reconstructs read-only ordered sections and blocks from stored ChunkEntity rows."""
    sorted_chunks = sorted(chunks, key=lambda c: c.chunk_index)
    parsed_items: List[Dict[str, Any]] = []
    source_url = ""
    has_pages = False

    for c in sorted_chunks:
        meta = _safe_parse_meta(c.metadata_json)
        if not source_url and isinstance(meta.get("url"), str) and meta["url"].strip():
            source_url = meta["url"].strip()
        raw_page = meta.get("page")
        page_num = int(raw_page) if isinstance(raw_page, int) and not isinstance(raw_page, bool) else None
        if page_num is not None:
            has_pages = True
        heading = str(meta.get("heading") or "").strip()
        content_type = str(meta.get("content_type") or "text").strip()
        if content_type not in ("text", "table", "ocr_text"):
            content_type = "text"
        ocr = bool(meta.get("ocr")) or content_type == "ocr_text"
        parent_id = str(meta.get("parent_id") or "").strip()
        parsed_items.append({
            "chunk_index": c.chunk_index,
            "locator": c.locator or "",
            "text": c.text or "",
            "page": page_num,
            "heading": heading,
            "content_type": content_type,
            "ocr": ocr,
            "parent_id": parent_id,
        })

    # Group items into ordered sections
    raw_sections: List[Dict[str, Any]] = []
    if has_pages:
        page_groups: Dict[int, List[Dict[str, Any]]] = {}
        page_order: List[int] = []
        for item in parsed_items:
            p = item["page"] if item["page"] is not None else 0
            if p not in page_groups:
                page_groups[p] = []
                page_order.append(p)
            page_groups[p].append(item)
        for p in sorted(page_order):
            items = page_groups[p]
            first_heading = next((it["heading"] for it in items if it["heading"]), "")
            label = f"Page {p}" if p > 0 else (first_heading or "Document Content")
            raw_sections.append({
                "page": p if p > 0 else None,
                "heading": first_heading,
                "label": label,
                "items": items,
            })
    else:
        for item in parsed_items:
            heading = item["heading"] or "Document Content"
            if raw_sections and raw_sections[-1]["heading"] == heading:
                raw_sections[-1]["items"].append(item)
            else:
                raw_sections.append({
                    "page": None,
                    "heading": heading,
                    "label": heading,
                    "items": [item],
                })

    # Build stitched blocks per section
    all_sections: List[Dict[str, Any]] = []
    for sec_idx, raw_sec in enumerate(raw_sections):
        items = raw_sec["items"]
        blocks: List[Dict[str, Any]] = []
        locators: List[str] = []

        i = 0
        while i < len(items):
            cur = items[i]
            if cur["locator"] and cur["locator"] not in locators:
                locators.append(cur["locator"])

            if cur["parent_id"] and cur["content_type"] != "table":
                group = [cur]
                j = i + 1
                while j < len(items):
                    nxt = items[j]
                    if (
                        nxt["parent_id"] == cur["parent_id"]
                        and nxt["content_type"] == cur["content_type"]
                        and nxt["heading"] == cur["heading"]
                    ):
                        if nxt["locator"] and nxt["locator"] not in locators:
                            locators.append(nxt["locator"])
                        group.append(nxt)
                        j += 1
                    else:
                        break
                merged_text = _merge_overlapping_texts([g["text"] for g in group])
                blocks.append({
                    "block_id": f"sec_{sec_idx}_blk_{len(blocks)}",
                    "heading": cur["heading"],
                    "locator": cur["locator"],
                    "content_type": cur["content_type"],
                    "ocr": any(g["ocr"] for g in group),
                    "text": merged_text,
                    "chunk_indices": [g["chunk_index"] for g in group],
                })
                i = j
            else:
                blocks.append({
                    "block_id": f"sec_{sec_idx}_blk_{len(blocks)}",
                    "heading": cur["heading"],
                    "locator": cur["locator"],
                    "content_type": cur["content_type"],
                    "ocr": cur["ocr"],
                    "text": cur["text"],
                    "chunk_indices": [cur["chunk_index"]],
                })
                i += 1

        all_sections.append({
            "index": sec_idx,
            "label": raw_sec["label"],
            "page": raw_sec["page"],
            "heading": raw_sec["heading"],
            "blocks": blocks,
            "_locators": locators,
        })

    toc = [
        {
            "index": s["index"],
            "label": s["label"],
            "page": s["page"],
            "heading": s["heading"],
            "block_count": len(s["blocks"]),
        }
        for s in all_sections
    ]

    total_sections = len(all_sections)
    matched_section_index = _resolve_matched_section_index(all_sections, locator)

    effective_offset = max(0, section_offset)
    effective_limit = max(1, section_limit)
    if (
        matched_section_index is not None
        and section_offset == 0
        and matched_section_index >= effective_limit
    ):
        effective_offset = max(0, matched_section_index - (effective_limit // 2))
        if effective_offset + effective_limit > total_sections:
            effective_offset = max(0, total_sections - effective_limit)

    window_sections = [
        {
            "index": s["index"],
            "label": s["label"],
            "page": s["page"],
            "heading": s["heading"],
            "blocks": s["blocks"],
        }
        for s in all_sections[effective_offset : effective_offset + effective_limit]
    ]

    return {
        "document_id": doc.id,
        "collection_id": doc.collection_id,
        "filename": doc.filename,
        "mime_type": doc.mime_type or "text/plain",
        "source_url": source_url,
        "word_count": doc.word_count or 0,
        "chunk_count": doc.chunk_count or len(sorted_chunks),
        "total_sections": total_sections,
        "section_offset": effective_offset,
        "section_limit": effective_limit,
        "matched_section_index": matched_section_index,
        "toc": toc,
        "sections": window_sections,
    }
