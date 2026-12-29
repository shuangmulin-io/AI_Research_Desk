import hashlib
import logging
import re
import statistics
import zipfile
from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

logger = logging.getLogger(__name__)

_DOCX_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
_W_TAG_P = f"{{{_DOCX_NS['w']}}}p"
_W_TAG_TBL = f"{{{_DOCX_NS['w']}}}tbl"
MAX_PDF_PAGES = 500
MAX_OCR_PAGES = 25
MAX_OCR_IMAGE_PIXELS = 25_000_000
MAX_CHUNKS_PER_DOC = 2000
MAX_DOCX_ENTRIES = 500
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024  # 20 MB uncompressed cap
MAX_DOCX_COMPRESSION_RATIO = 100
MAX_UNIT_CHARS = 2500

CHILD_MAX_WORDS = 180
CHILD_OVERLAP_WORDS = 30
PARENT_MAX_WORDS = 550
MAX_PARENT_CHARS = 2400
MIN_PAGE_TEXT_CHARS_FOR_SKIP_OCR = 20


def _format_markdown_table(rows: List[List[Any]]) -> str:
    """Formats extracted 2D cell rows into a clean GitHub-Flavored Markdown table."""
    cleaned_rows: List[List[str]] = []
    for row in rows or []:
        if not row:
            continue
        cells = [
            re.sub(r"\s+", " ", str(cell or "").strip()).replace("|", r"\|")
            for cell in row
        ]
        if any(cells):
            cleaned_rows.append(cells)

    if len(cleaned_rows) < 2:
        return ""

    col_count = max(len(r) for r in cleaned_rows)
    if col_count < 2:
        return ""

    padded = [r + [""] * (col_count - len(r)) for r in cleaned_rows]
    non_empty_cols = [c for c in range(col_count) if any(r[c] for r in padded)]
    if len(non_empty_cols) < 2:
        return ""
    trimmed = [[r[c] for c in non_empty_cols] for r in padded]
    header = "| " + " | ".join(trimmed[0]) + " |"
    sep = "| " + " | ".join(["---"] * len(non_empty_cols)) + " |"
    body = ["| " + " | ".join(r) + " |" for r in trimmed[1:]]
    return "\n".join([header, sep, *body])


def _block_inside_any_bbox(
    block_bbox: Any,
    table_bboxes: List[Tuple[float, float, float, float]],
    tol: float = 2.0,
) -> bool:
    if not block_bbox or not table_bboxes or len(block_bbox) < 4:
        return False
    bx0, by0, bx1, by1 = float(block_bbox[0]), float(block_bbox[1]), float(block_bbox[2]), float(block_bbox[3])
    cx = (bx0 + bx1) / 2.0
    cy = (by0 + by1) / 2.0
    for tx0, ty0, tx1, ty1 in table_bboxes:
        if (tx0 - tol) <= cx <= (tx1 + tol) and (ty0 - tol) <= cy <= (ty1 + tol):
            return True
    return False


class ParsedChunk:
    def __init__(self, text: str, locator: str, chunk_index: int, metadata: Dict[str, Any] = None):
        self.text = text
        self.locator = locator
        self.chunk_index = chunk_index
        self.metadata = metadata or {}


class DocumentIngestionService:
    _ocr_unavailable_warned: bool = False

    @staticmethod
    def compute_hash(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    @classmethod
    def parse_and_chunk(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        suffix = file_path.suffix.lower()
        if suffix == ".pdf":
            chunks, total_words = cls._parse_pdf(file_path, filename)
        elif suffix in [".md", ".markdown"]:
            chunks, total_words = cls._parse_markdown(file_path, filename)
        elif suffix == ".docx":
            chunks, total_words = cls._parse_docx(file_path, filename)
        else:
            chunks, total_words = cls._parse_plain_text(file_path, filename)
        return chunks[:MAX_CHUNKS_PER_DOC], total_words

    @classmethod
    def _extract_pdf_tables(
        cls, page: Any
    ) -> Tuple[List[str], List[Tuple[float, float, float, float]]]:
        if not hasattr(page, "find_tables"):
            return [], []
        try:
            finder = page.find_tables()
            tables = getattr(finder, "tables", None) or []
        except Exception as exc:
            logger.debug("PyMuPDF find_tables failed: %s", exc)
            return [], []

        md_tables: List[str] = []
        bboxes: List[Tuple[float, float, float, float]] = []
        for tbl in tables:
            try:
                rows = tbl.extract()
                md = _format_markdown_table(rows)
                if md:
                    md_tables.append(md)
                    raw_bbox = getattr(tbl, "bbox", None)
                    if raw_bbox and len(raw_bbox) >= 4:
                        bboxes.append(
                            (float(raw_bbox[0]), float(raw_bbox[1]), float(raw_bbox[2]), float(raw_bbox[3]))
                        )
            except Exception as exc:
                logger.debug("Failed extracting individual PDF table: %s", exc)
        return md_tables, bboxes

    @classmethod
    def _ocr_pdf_page(cls, page: Any) -> str:
        """Runs PyMuPDF OCR fallback on a scanned page; degrades gracefully if Tesseract is absent."""
        if not hasattr(page, "get_textpage_ocr"):
            return ""
        try:
            tp = page.get_textpage_ocr(flags=0, dpi=200, full=True)
            return (page.get_text("text", textpage=tp) or "").strip()
        except Exception as exc:
            if not cls._ocr_unavailable_warned:
                logger.warning(
                    "PDF OCR fallback unavailable on this host (%s); skipping scanned page OCR.",
                    exc,
                )
                cls._ocr_unavailable_warned = True
            return ""

    @classmethod
    def _build_parent_child_chunks(
        cls,
        paragraphs: List[str],
        parent_prefix: str,
        child_max_words: int = CHILD_MAX_WORDS,
        child_overlap: int = CHILD_OVERLAP_WORDS,
        parent_max_words: int = PARENT_MAX_WORDS,
        max_parent_chars: int = MAX_PARENT_CHARS,
    ) -> List[Tuple[str, Optional[str], Optional[str]]]:
        """Returns (child_text, parent_id, parent_text) tuples; omits parent_text if single-child."""
        parents = cls._chunk_paragraphs(
            paragraphs, max_words=parent_max_words, overlap_words=0
        )
        results: List[Tuple[str, Optional[str], Optional[str]]] = []
        for p_idx, parent_str in enumerate(parents):
            children = cls._chunk_paragraphs(
                [parent_str], max_words=child_max_words, overlap_words=child_overlap
            )
            if not children:
                continue
            if len(children) <= 1:
                results.append((children[0], None, None))
            else:
                parent_id = f"{parent_prefix}_p{p_idx}"
                bounded_parent = parent_str[:max_parent_chars]
                for child_str in children:
                    results.append((child_str, parent_id, bounded_parent))
        return results

    @classmethod
    def _parse_pdf(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        chunks: List[ParsedChunk] = []
        total_words = 0
        chunk_idx = 0
        ocr_pages_done = 0
        current_heading: Optional[str] = None

        if fitz is None:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            return cls._chunk_plain_text(text, filename, "Page 1")

        with fitz.open(file_path) as doc:
            page_limit = min(len(doc), MAX_PDF_PAGES)
            for page_num in range(page_limit):
                if len(chunks) >= MAX_CHUNKS_PER_DOC:
                    break
                page = doc[page_num]
                md_tables, table_bboxes = cls._extract_pdf_tables(page)

                page_dict = page.get_text("dict")
                blocks = page_dict.get("blocks", []) if isinstance(page_dict, dict) else []

                # Gather span font sizes to determine typical body text size on this page
                font_sizes: List[float] = []
                for block in blocks:
                    if block.get("type") != 0:
                        continue
                    if _block_inside_any_bbox(block.get("bbox"), table_bboxes):
                        continue
                    for line in block.get("lines", []):
                        for span in line.get("spans", []):
                            txt = (span.get("text") or "").strip()
                            if txt:
                                font_sizes.append(float(span.get("size", 11.0)))

                body_size = statistics.median(font_sizes) if font_sizes else 11.0

                # Group text into (heading, paragraphs) segments on this page
                segments: List[Tuple[Optional[str], List[str]]] = []
                active_heading = current_heading
                active_paragraphs: List[str] = []

                for block in blocks:
                    if block.get("type") != 0:
                        continue
                    if _block_inside_any_bbox(block.get("bbox"), table_bboxes):
                        continue
                    para_lines: List[str] = []
                    for line in block.get("lines", []):
                        spans = line.get("spans", [])
                        line_text = "".join(span.get("text", "") for span in spans).strip()
                        if not line_text:
                            continue
                        max_size = max((float(span.get("size", 0.0)) for span in spans), default=0.0)
                        is_bold = any(bool(span.get("flags", 0) & 16) for span in spans)
                        word_count_line = len(line_text.split())
                        looks_like_heading = (
                            len(line_text) <= 120
                            and word_count_line <= 14
                            and not line_text.endswith(".")
                            and (
                                max_size >= body_size * 1.18
                                or (is_bold and max_size >= body_size * 1.05 and len(line_text) <= 80)
                            )
                        )
                        if looks_like_heading:
                            if para_lines:
                                active_paragraphs.append(" ".join(para_lines))
                                para_lines = []
                            if active_paragraphs:
                                segments.append((active_heading, active_paragraphs))
                                active_paragraphs = []
                            active_heading = line_text
                            current_heading = line_text
                        else:
                            para_lines.append(line_text)

                    if para_lines:
                        active_paragraphs.append(" ".join(para_lines))

                if active_paragraphs:
                    segments.append((active_heading, active_paragraphs))

                # Fallback if structured dict returned nothing useful (and no tables extracted)
                if not segments and not md_tables:
                    page_text = (page.get_text("text") or "").strip()
                    if page_text:
                        raw_paras = [p.strip() for p in re.split(r"\n\s*\n", page_text) if p.strip()]
                        if not raw_paras:
                            raw_paras = [page_text]
                        segments = [(current_heading, raw_paras)]

                page_non_ws_chars = sum(
                    len("".join(p.split())) for _, paras in segments for p in paras
                ) + sum(len("".join(t.split())) for t in md_tables)

                # Emit structured prose segments with parent-child chunking
                for seg_idx, (seg_heading, seg_paras) in enumerate(segments):
                    seg_text_words = sum(len(p.split()) for p in seg_paras)
                    total_words += seg_text_words
                    locator = (
                        f"{filename} (Page {page_num + 1} > {seg_heading})"
                        if seg_heading
                        else f"{filename} (Page {page_num + 1})"
                    )
                    pc_items = cls._build_parent_child_chunks(
                        seg_paras, parent_prefix=f"pdf_p{page_num + 1}_s{seg_idx}"
                    )
                    for child_str, parent_id, parent_text in pc_items:
                        meta: Dict[str, Any] = {
                            "page": page_num + 1,
                            "heading": seg_heading,
                            "filename": filename,
                        }
                        if parent_id and parent_text:
                            meta["parent_id"] = parent_id
                            meta["parent_text"] = parent_text
                        chunks.append(
                            ParsedChunk(
                                text=child_str,
                                locator=locator,
                                chunk_index=chunk_idx,
                                metadata=meta,
                            )
                        )
                        chunk_idx += 1

                # Emit extracted PDF tables as structured Markdown table chunks
                for t_idx, md_table in enumerate(md_tables, start=1):
                    total_words += len(md_table.split())
                    base_loc = (
                        f"{filename} (Page {page_num + 1} > {current_heading} [Table {t_idx}])"
                        if current_heading
                        else f"{filename} (Page {page_num + 1} [Table {t_idx}])"
                    )
                    chunks.append(
                        ParsedChunk(
                            text=md_table,
                            locator=base_loc,
                            chunk_index=chunk_idx,
                            metadata={
                                "page": page_num + 1,
                                "heading": current_heading,
                                "filename": filename,
                                "content_type": "table",
                                "table_index": t_idx,
                            },
                        )
                    )
                    chunk_idx += 1

                # Optional OCR fallback for scanned / image-only PDF pages
                if (
                    page_non_ws_chars < MIN_PAGE_TEXT_CHARS_FOR_SKIP_OCR
                    and settings.enable_pdf_ocr
                    and ocr_pages_done < MAX_OCR_PAGES
                    and len(chunks) < MAX_CHUNKS_PER_DOC
                ):
                    try:
                        has_images = bool(page.get_images())
                        rect = page.rect
                        est_pixels = (rect.width * 200.0 / 72.0) * (rect.height * 200.0 / 72.0)
                    except Exception:
                        has_images = False
                        est_pixels = 0.0
                    if has_images and est_pixels <= MAX_OCR_IMAGE_PIXELS:
                        ocr_pages_done += 1
                        ocr_text = cls._ocr_pdf_page(page)
                        if ocr_text:
                            ocr_paras = [p.strip() for p in re.split(r"\n\s*\n", ocr_text) if p.strip()]
                            if not ocr_paras:
                                ocr_paras = [ocr_text]
                            total_words += sum(len(p.split()) for p in ocr_paras)
                            ocr_locator = f"{filename} (Page {page_num + 1} [OCR])"
                            pc_items = cls._build_parent_child_chunks(
                                ocr_paras, parent_prefix=f"ocr_p{page_num + 1}"
                            )
                            for child_str, parent_id, parent_text in pc_items:
                                meta = {
                                    "page": page_num + 1,
                                    "heading": current_heading,
                                    "filename": filename,
                                    "ocr": True,
                                    "content_type": "ocr_text",
                                }
                                if parent_id and parent_text:
                                    meta["parent_id"] = parent_id
                                    meta["parent_text"] = parent_text
                                chunks.append(
                                    ParsedChunk(
                                        text=child_str,
                                        locator=ocr_locator,
                                        chunk_index=chunk_idx,
                                        metadata=meta,
                                    )
                                )
                                chunk_idx += 1

        return chunks, total_words

    @classmethod
    def _parse_docx(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        items: List[Tuple[str, str, Any]] = []  # ("prose", heading, paras) or ("table", heading, md)
        current_heading = "Overview"
        current_paras: List[str] = []
        total_words = 0

        with zipfile.ZipFile(file_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                raise ValueError("DOCX archive contains too many entries.")
            if "word/document.xml" not in zf.namelist():
                return [], 0
            info = zf.getinfo("word/document.xml")
            if info.file_size > MAX_DOCX_XML_BYTES:
                raise ValueError("DOCX document.xml exceeds uncompressed size limit.")
            if info.file_size > max(info.compress_size, 1) * MAX_DOCX_COMPRESSION_RATIO:
                raise ValueError("DOCX document.xml exceeds safe compression ratio.")
            with zf.open(info, "r") as fh:
                xml_bytes = fh.read(MAX_DOCX_XML_BYTES + 1)
            if len(xml_bytes) > MAX_DOCX_XML_BYTES:
                raise ValueError("DOCX document.xml exceeded decompressed byte limit.")

        upper_head = xml_bytes[:65536].upper()
        if b"<!DOCTYPE" in upper_head or b"<!ENTITY" in upper_head:
            raise ValueError("DOCX XML contains disallowed DTD or ENTITY declaration.")

        try:
            root = ET.fromstring(xml_bytes)
        except DefusedXmlException as exc:
            raise ValueError(f"DOCX XML contains disallowed DTD or ENTITY declaration: {exc}") from exc
        body = root.find("./w:body", _DOCX_NS)
        if body is None:
            return [], 0

        for child in body:
            if child.tag == _W_TAG_P:
                texts = [t.text for t in child.findall(".//w:t", _DOCX_NS) if t.text]
                para_text = "".join(texts).strip()
                if not para_text:
                    continue

                p_style = child.find("./w:pPr/w:pStyle", _DOCX_NS)
                style_val = (
                    p_style.attrib.get(f"{{{_DOCX_NS['w']}}}val", "")
                    if p_style is not None
                    else ""
                )
                if style_val.lower().startswith("heading") or style_val.lower() == "title":
                    if current_paras:
                        items.append(("prose", current_heading, current_paras))
                        current_paras = []
                    current_heading = para_text[:160]
                else:
                    current_paras.append(para_text)
                    total_words += len(para_text.split())
            elif child.tag == _W_TAG_TBL:
                if current_paras:
                    items.append(("prose", current_heading, current_paras))
                    current_paras = []
                rows: List[List[str]] = []
                for tr in child.findall("./w:tr", _DOCX_NS):
                    row_cells: List[str] = []
                    for tc in tr.findall("./w:tc", _DOCX_NS):
                        cell_parts = [
                            t.text for t in tc.findall(".//w:t", _DOCX_NS) if t.text
                        ]
                        row_cells.append("".join(cell_parts).strip())
                    if row_cells:
                        rows.append(row_cells)
                md_table = _format_markdown_table(rows)
                if md_table:
                    total_words += len(md_table.split())
                    items.append(("table", current_heading, md_table))

        if current_paras:
            items.append(("prose", current_heading, current_paras))

        chunks: List[ParsedChunk] = []
        chunk_idx = 0
        table_counter = 0
        for item_idx, (kind, heading, payload) in enumerate(items):
            if kind == "table":
                table_counter += 1
                chunks.append(
                    ParsedChunk(
                        text=payload,
                        locator=f"{filename} > Section '{heading}' [Table {table_counter}]",
                        chunk_index=chunk_idx,
                        metadata={
                            "heading": heading,
                            "filename": filename,
                            "content_type": "table",
                            "table_index": table_counter,
                        },
                    )
                )
                chunk_idx += 1
            else:
                pc_items = cls._build_parent_child_chunks(
                    payload, parent_prefix=f"docx_s{item_idx}"
                )
                for child_str, parent_id, parent_text in pc_items:
                    meta: Dict[str, Any] = {"heading": heading, "filename": filename}
                    if parent_id and parent_text:
                        meta["parent_id"] = parent_id
                        meta["parent_text"] = parent_text
                    chunks.append(
                        ParsedChunk(
                            text=child_str,
                            locator=f"{filename} > Section '{heading}'",
                            chunk_index=chunk_idx,
                            metadata=meta,
                        )
                    )
                    chunk_idx += 1

        return chunks, total_words

    @classmethod
    def _parse_markdown(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        content = file_path.read_text(encoding="utf-8", errors="ignore")
        lines = content.splitlines()
        total_words = len(content.split())

        sections: List[Tuple[str, List[str]]] = []
        current_heading = "Overview"
        current_lines: List[str] = []

        for line in lines:
            header_match = re.match(r"^(#{1,4})\s+(.+)$", line)
            if header_match:
                if current_lines:
                    sections.append((current_heading, current_lines))
                    current_lines = []
                current_heading = header_match.group(2).strip()[:160]
            else:
                current_lines.append(line)

        if current_lines:
            sections.append((current_heading, current_lines))

        chunks: List[ParsedChunk] = []
        chunk_idx = 0

        for sec_idx, (heading, sec_lines) in enumerate(sections):
            sec_text = "\n".join(sec_lines).strip()
            if not sec_text:
                continue
            paragraphs = [p.strip() for p in re.split(r"\n\s*\n", sec_text) if p.strip()]
            pc_items = cls._build_parent_child_chunks(
                paragraphs, parent_prefix=f"md_s{sec_idx}"
            )
            for child_str, parent_id, parent_text in pc_items:
                meta: Dict[str, Any] = {"heading": heading, "filename": filename}
                if parent_id and parent_text:
                    meta["parent_id"] = parent_id
                    meta["parent_text"] = parent_text
                chunks.append(
                    ParsedChunk(
                        text=child_str,
                        locator=f"{filename} > Section '{heading}'",
                        chunk_index=chunk_idx,
                        metadata=meta,
                    )
                )
                chunk_idx += 1

        return chunks, total_words

    @classmethod
    def _parse_plain_text(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        content = file_path.read_text(encoding="utf-8", errors="ignore")
        return cls._chunk_plain_text(content, filename, "Document Body")

    @classmethod
    def chunk_web_text(cls, text: str, title: str, url: str) -> Tuple[List[ParsedChunk], int]:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
        total_words = sum(len(p.split()) for p in paragraphs)
        chunks: List[ParsedChunk] = []
        pc_items = cls._build_parent_child_chunks(paragraphs, parent_prefix="web")
        for idx, (child_str, parent_id, parent_text) in enumerate(pc_items):
            meta: Dict[str, Any] = {"url": url, "title": title, "part": idx + 1}
            if parent_id and parent_text:
                meta["parent_id"] = parent_id
                meta["parent_text"] = parent_text
            chunks.append(
                ParsedChunk(
                    text=child_str,
                    locator=f"{title} ({url}) [Part {idx + 1}]",
                    chunk_index=idx,
                    metadata=meta,
                )
            )
            if len(chunks) >= MAX_CHUNKS_PER_DOC:
                break
        return chunks, total_words

    @classmethod
    def _chunk_plain_text(cls, text: str, filename: str, default_locator: str) -> Tuple[List[ParsedChunk], int]:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        if not paragraphs and text.strip():
            paragraphs = [text.strip()]
        total_words = sum(len(p.split()) for p in paragraphs)
        chunks: List[ParsedChunk] = []
        pc_items = cls._build_parent_child_chunks(paragraphs, parent_prefix="txt")
        for idx, (child_str, parent_id, parent_text) in enumerate(pc_items):
            meta: Dict[str, Any] = {"filename": filename, "part": idx + 1}
            if parent_id and parent_text:
                meta["parent_id"] = parent_id
                meta["parent_text"] = parent_text
            chunks.append(
                ParsedChunk(
                    text=child_str,
                    locator=f"{filename} > {default_locator} (Part {idx + 1})",
                    chunk_index=idx,
                    metadata=meta,
                )
            )
        return chunks, total_words

    @classmethod
    def _chunk_paragraphs(
        cls,
        paragraphs: List[str],
        max_words: int = 350,
        overlap_words: int = 50,
    ) -> List[str]:
        units: List[str] = []
        for para in paragraphs:
            para = para.strip()
            if not para:
                continue
            if len(para) > MAX_UNIT_CHARS and " " not in para[:MAX_UNIT_CHARS]:
                units.extend(
                    para[i : i + MAX_UNIT_CHARS]
                    for i in range(0, len(para), MAX_UNIT_CHARS)
                )
            elif len(para.split()) <= max_words:
                units.append(para)
            else:
                sentences = re.split(r"(?<=[.!?])\s+", para)
                for sent in sentences:
                    sent = sent.strip()
                    if not sent:
                        continue
                    if len(sent) > MAX_UNIT_CHARS and " " not in sent[:MAX_UNIT_CHARS]:
                        units.extend(
                            sent[i : i + MAX_UNIT_CHARS]
                            for i in range(0, len(sent), MAX_UNIT_CHARS)
                        )
                    elif len(sent.split()) <= max_words:
                        units.append(sent)
                    else:
                        units.extend(
                            " ".join(wc)
                            for wc in cls._split_words(sent.split(), max_words=max_words, overlap=overlap_words)
                        )

        if not units:
            return []

        chunks: List[str] = []
        current_units: List[str] = []
        current_words = 0

        for unit in units:
            unit_words = len(unit.split())
            if current_units and current_words + unit_words > max_words:
                chunk_text = " ".join(current_units)
                chunks.append(chunk_text)
                if overlap_words > 0:
                    tail_words = chunk_text.split()[-overlap_words:]
                    overlap_text = " ".join(tail_words)
                    current_units = [overlap_text, unit]
                    current_words = len(tail_words) + unit_words
                else:
                    current_units = [unit]
                    current_words = unit_words
            else:
                current_units.append(unit)
                current_words += unit_words

        if current_units:
            chunks.append(" ".join(current_units))
        return chunks

    @staticmethod
    def _split_words(words: List[str], max_words: int = 350, overlap: int = 50) -> List[List[str]]:
        if not words:
            return []
        if len(words) <= max_words:
            return [words]

        result = []
        start = 0
        while start < len(words):
            end = min(start + max_words, len(words))
            result.append(words[start:end])
            if end >= len(words):
                break
            start += max_words - overlap
        return result
