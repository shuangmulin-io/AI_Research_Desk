import hashlib
import re
import statistics
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

_DOCX_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
MAX_PDF_PAGES = 500
MAX_DOCX_ENTRIES = 500
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024  # 20 MB uncompressed cap
MAX_DOCX_COMPRESSION_RATIO = 100
MAX_UNIT_CHARS = 2500


class ParsedChunk:
    def __init__(self, text: str, locator: str, chunk_index: int, metadata: Dict[str, Any] = None):
        self.text = text
        self.locator = locator
        self.chunk_index = chunk_index
        self.metadata = metadata or {}


class DocumentIngestionService:
    @staticmethod
    def compute_hash(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    @classmethod
    def parse_and_chunk(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        suffix = file_path.suffix.lower()
        if suffix == ".pdf":
            return cls._parse_pdf(file_path, filename)
        elif suffix in [".md", ".markdown"]:
            return cls._parse_markdown(file_path, filename)
        elif suffix == ".docx":
            return cls._parse_docx(file_path, filename)
        else:
            return cls._parse_plain_text(file_path, filename)

    @classmethod
    def _parse_pdf(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        chunks: List[ParsedChunk] = []
        total_words = 0
        chunk_idx = 0
        current_heading: Optional[str] = None

        if fitz is None:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            return cls._chunk_plain_text(text, filename, "Page 1")

        with fitz.open(file_path) as doc:
            page_limit = min(len(doc), MAX_PDF_PAGES)
            for page_num in range(page_limit):
                page = doc[page_num]
                page_dict = page.get_text("dict")
                blocks = page_dict.get("blocks", []) if isinstance(page_dict, dict) else []

                # Gather span font sizes to determine typical body text size on this page
                font_sizes: List[float] = []
                for block in blocks:
                    if block.get("type") != 0:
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

                # Fallback if structured dict returned nothing useful
                if not segments:
                    page_text = page.get_text("text").strip()
                    if not page_text:
                        continue
                    raw_paras = [p.strip() for p in re.split(r"\n\s*\n", page_text) if p.strip()]
                    if not raw_paras:
                        raw_paras = [page_text]
                    segments = [(current_heading, raw_paras)]

                for seg_heading, seg_paras in segments:
                    seg_text_words = sum(len(p.split()) for p in seg_paras)
                    total_words += seg_text_words
                    locator = (
                        f"{filename} (Page {page_num + 1} > {seg_heading})"
                        if seg_heading
                        else f"{filename} (Page {page_num + 1})"
                    )
                    for chunk_str in cls._chunk_paragraphs(seg_paras, max_words=350, overlap_words=50):
                        chunks.append(
                            ParsedChunk(
                                text=chunk_str,
                                locator=locator,
                                chunk_index=chunk_idx,
                                metadata={
                                    "page": page_num + 1,
                                    "heading": seg_heading,
                                    "filename": filename,
                                },
                            )
                        )
                        chunk_idx += 1

        return chunks, total_words

    @classmethod
    def _parse_docx(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        sections: List[Tuple[str, List[str]]] = []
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

        root = ET.fromstring(xml_bytes)
        for p in root.findall(".//w:body/w:p", _DOCX_NS):
            texts = [t.text for t in p.findall(".//w:t", _DOCX_NS) if t.text]
            para_text = "".join(texts).strip()
            if not para_text:
                continue

            p_style = p.find("./w:pPr/w:pStyle", _DOCX_NS)
            style_val = (p_style.attrib.get(f"{{{_DOCX_NS['w']}}}val", "") if p_style is not None else "")
            if style_val.lower().startswith("heading") or style_val.lower() == "title":
                if current_paras:
                    sections.append((current_heading, current_paras))
                    current_paras = []
                current_heading = para_text
            else:
                current_paras.append(para_text)
                total_words += len(para_text.split())

        if current_paras:
            sections.append((current_heading, current_paras))

        chunks: List[ParsedChunk] = []
        chunk_idx = 0
        for heading, paras in sections:
            for chunk_str in cls._chunk_paragraphs(paras, max_words=350, overlap_words=50):
                chunks.append(
                    ParsedChunk(
                        text=chunk_str,
                        locator=f"{filename} > Section '{heading}'",
                        chunk_index=chunk_idx,
                        metadata={"heading": heading, "filename": filename},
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
                current_heading = header_match.group(2).strip()
            else:
                current_lines.append(line)

        if current_lines:
            sections.append((current_heading, current_lines))

        chunks: List[ParsedChunk] = []
        chunk_idx = 0

        for heading, sec_lines in sections:
            sec_text = "\n".join(sec_lines).strip()
            if not sec_text:
                continue
            paragraphs = [p.strip() for p in re.split(r"\n\s*\n", sec_text) if p.strip()]
            for chunk_str in cls._chunk_paragraphs(paragraphs, max_words=350, overlap_words=50):
                locator = f"{filename} > Section '{heading}'"
                chunks.append(
                    ParsedChunk(
                        text=chunk_str,
                        locator=locator,
                        chunk_index=chunk_idx,
                        metadata={"heading": heading, "filename": filename},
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
        for idx, chunk_str in enumerate(cls._chunk_paragraphs(paragraphs, max_words=350, overlap_words=50)):
            chunks.append(
                ParsedChunk(
                    text=chunk_str,
                    locator=f"{title} ({url}) [Part {idx + 1}]",
                    chunk_index=idx,
                    metadata={"url": url, "title": title, "part": idx + 1},
                )
            )
        return chunks, total_words

    @classmethod
    def _chunk_plain_text(cls, text: str, filename: str, default_locator: str) -> Tuple[List[ParsedChunk], int]:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        if not paragraphs and text.strip():
            paragraphs = [text.strip()]
        total_words = sum(len(p.split()) for p in paragraphs)
        chunks: List[ParsedChunk] = []
        for idx, chunk_str in enumerate(cls._chunk_paragraphs(paragraphs, max_words=350, overlap_words=50)):
            locator = f"{filename} > {default_locator} (Part {idx + 1})"
            chunks.append(
                ParsedChunk(
                    text=chunk_str,
                    locator=locator,
                    chunk_index=idx,
                    metadata={"filename": filename, "part": idx + 1},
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
