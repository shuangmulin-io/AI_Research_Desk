import hashlib
import re
from pathlib import Path
from typing import List, Dict, Any, Tuple

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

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
        else:
            return cls._parse_plain_text(file_path, filename)

    @classmethod
    def _parse_pdf(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        chunks: List[ParsedChunk] = []
        total_words = 0
        chunk_idx = 0

        if fitz is None:
            # Fallback if fitz not installed
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            return cls._chunk_plain_text(text, filename, "Page 1")

        doc = fitz.open(file_path)
        for page_num in range(len(doc)):
            page = doc[page_num]
            page_text = page.get_text("text").strip()
            if not page_text:
                continue
            
            words = page_text.split()
            total_words += len(words)
            locator = f"Page {page_num + 1}"
            
            # Split page into chunks if large
            page_chunks = cls._split_words(words, max_words=350, overlap=50)
            for chunk_words in page_chunks:
                chunk_str = " ".join(chunk_words)
                chunks.append(ParsedChunk(
                    text=chunk_str,
                    locator=f"{filename} ({locator})",
                    chunk_index=chunk_idx,
                    metadata={"page": page_num + 1, "filename": filename}
                ))
                chunk_idx += 1
        
        doc.close()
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
            header_match = re.match(r'^(#{1,4})\s+(.+)$', line)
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
            words = sec_text.split()
            word_chunks = cls._split_words(words, max_words=350, overlap=50)
            for w_chunk in word_chunks:
                chunk_str = " ".join(w_chunk)
                locator = f"{filename} > Section '{heading}'"
                chunks.append(ParsedChunk(
                    text=chunk_str,
                    locator=locator,
                    chunk_index=chunk_idx,
                    metadata={"heading": heading, "filename": filename}
                ))
                chunk_idx += 1
                
        return chunks, total_words

    @classmethod
    def _parse_plain_text(cls, file_path: Path, filename: str) -> Tuple[List[ParsedChunk], int]:
        content = file_path.read_text(encoding="utf-8", errors="ignore")
        return cls._chunk_plain_text(content, filename, "Document Body")

    @classmethod
    def _chunk_plain_text(cls, text: str, filename: str, default_locator: str) -> Tuple[List[ParsedChunk], int]:
        words = text.split()
        total_words = len(words)
        word_chunks = cls._split_words(words, max_words=350, overlap=50)
        chunks: List[ParsedChunk] = []
        for idx, w_chunk in enumerate(word_chunks):
            chunk_str = " ".join(w_chunk)
            locator = f"{filename} > {default_locator} (Part {idx + 1})"
            chunks.append(ParsedChunk(
                text=chunk_str,
                locator=locator,
                chunk_index=idx,
                metadata={"filename": filename, "part": idx + 1}
            ))
        return chunks, total_words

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
