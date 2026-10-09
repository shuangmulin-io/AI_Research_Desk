import pytest
from pathlib import Path
from app.services.ingestion import DocumentIngestionService

def test_markdown_chunking(tmp_path: Path):
    md_file = tmp_path / "sample.md"
    content = """# Section 1: Overview
This is the first overview paragraph with important information about the system.

## Section 1.1: Architecture
The architecture is divided into multi-crews with distinct responsibilities.
"""
    md_file.write_text(content, encoding="utf-8")

    chunks, words = DocumentIngestionService.parse_and_chunk(md_file, "sample.md")
    assert len(chunks) >= 1
    assert words > 10
    assert any("Architecture" in c.locator for c in chunks)
