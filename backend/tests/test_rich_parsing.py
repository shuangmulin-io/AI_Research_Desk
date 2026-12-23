import io
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import fitz
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.main import app
from app.models.entities import ChunkEntity
from app.services.embeddings import EmbeddingService
from app.services.hybrid_search import HybridSearchService
from app.services.ingestion import DocumentIngestionService


def test_pdf_table_extraction_markdown_and_no_prose_duplication(tmp_path: Path):
    pdf_path = tmp_path / "pricing_table.pdf"
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 60), "Pricing Tiers", fontsize=18)

    # Draw a 3x3 ruled grid table so PyMuPDF find_tables() detects it reliably
    xs = [50, 200, 350, 500]
    ys = [90, 125, 160, 195]
    rows = [
        ["Plan", "Monthly Price", "SLA"],
        ["Starter", "$29", "99.9%"],
        ["Enterprise", "$499", "99.99%"],
    ]
    for r_idx, row in enumerate(rows):
        for c_idx, cell in enumerate(row):
            rect = fitz.Rect(xs[c_idx], ys[r_idx], xs[c_idx + 1], ys[r_idx + 1])
            page.draw_rect(rect, color=(0, 0, 0), width=1)
            page.insert_text((xs[c_idx] + 8, ys[r_idx] + 22), cell, fontsize=11)

    page.insert_text(
        (50, 260),
        "All annual contracts include a 12% renewal discount and priority support.",
        fontsize=11,
    )
    doc.save(pdf_path)
    doc.close()

    chunks, words = DocumentIngestionService.parse_and_chunk(pdf_path, "pricing_table.pdf")
    assert words > 10
    table_chunks = [c for c in chunks if c.metadata.get("content_type") == "table"]
    prose_chunks = [c for c in chunks if c.metadata.get("content_type") != "table"]

    assert len(table_chunks) == 1
    assert "[Table 1]" in table_chunks[0].locator
    assert "| Plan | Monthly Price | SLA |" in table_chunks[0].text
    assert "| Enterprise | $499 | 99.99% |" in table_chunks[0].text
    assert any("12% renewal discount" in c.text for c in prose_chunks)


def test_docx_table_extraction_preserves_heading_order(tmp_path: Path):
    docx_path = tmp_path / "pricing_table.docx"
    document_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:t>Pricing</w:t></w:r>
    </w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Tier</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Rate</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Hot Storage</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>$0.021/GB</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
    <w:p>
      <w:r><w:t>Intra-region egress is free for all customers.</w:t></w:r>
    </w:p>
  </w:body>
</w:document>"""

    with zipfile.ZipFile(docx_path, "w") as zf:
        zf.writestr("word/document.xml", document_xml)

    chunks, words = DocumentIngestionService.parse_and_chunk(docx_path, "pricing_table.docx")
    assert words > 8
    table_chunks = [c for c in chunks if c.metadata.get("content_type") == "table"]
    assert len(table_chunks) == 1
    assert "Section 'Pricing' [Table 1]" in table_chunks[0].locator
    assert "| Tier | Rate |" in table_chunks[0].text
    assert "| Hot Storage | $0.021/GB |" in table_chunks[0].text
    assert any("Intra-region egress" in c.text for c in chunks)


def test_pdf_ocr_fallback_success_and_graceful_degradation(tmp_path: Path):
    # Create a tiny valid 1x1 PNG in memory via PyMuPDF Pixmap
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 10, 10), False)
    pix.clear_with(255)
    png_bytes = pix.tobytes("png")

    pdf_path = tmp_path / "scanned.pdf"
    doc = fitz.open()
    page = doc.new_page(width=400, height=400)
    page.insert_image(fitz.Rect(20, 20, 380, 380), stream=png_bytes)
    doc.save(pdf_path)
    doc.close()

    with patch.object(
        DocumentIngestionService,
        "_ocr_pdf_page",
        return_value="Scanned compliance audit completed March 2026.",
    ):
        chunks, words = DocumentIngestionService.parse_and_chunk(pdf_path, "scanned.pdf")

    assert len(chunks) == 1
    assert "[OCR]" in chunks[0].locator
    assert chunks[0].metadata.get("ocr") is True
    assert chunks[0].metadata.get("content_type") == "ocr_text"
    assert "March 2026" in chunks[0].text
    assert words >= 5

    # Graceful skip when Tesseract/tessdata is unavailable on the host
    DocumentIngestionService._ocr_unavailable_warned = False
    with patch.object(fitz.Page, "get_textpage_ocr", side_effect=RuntimeError("tesseract not found")):
        chunks_no_ocr, _ = DocumentIngestionService.parse_and_chunk(pdf_path, "scanned.pdf")
    assert chunks_no_ocr == []


@pytest.mark.asyncio
async def test_parent_child_chunking_and_deduplicated_hybrid_search_expansion():
    prev_local = EmbeddingService._local_model
    EmbeddingService._local_model = "fallback"
    client = TestClient(app)

    try:
        p1 = "EARLY_FACT_MARKER_ALPHA: " + " ".join(["node"] * 90) + "."
        p2 = "MIDDLE_DETAIL_BETA: " + " ".join(["raft"] * 90) + "."
        p3 = "LATE_CAVEAT_GAMMA: " + " ".join(["ping"] * 90) + "."
        md_content = f"# Distributed Design\n\n{p1}\n\n{p2}\n\n{p3}\n".encode("utf-8")

        ws_id = client.post("/api/workspaces", json={"name": "PC WS"}).json()["id"]
        col_id = client.post(
            "/api/collections", json={"workspace_id": ws_id, "name": "PC Col"}
        ).json()["id"]

        up = client.post(
            f"/api/collections/{col_id}/upload",
            files={"file": ("parent_child.md", io.BytesIO(md_content), "text/markdown")},
        )
        assert up.status_code == 200
        doc_id = up.json()["document_id"]
        assert up.json()["chunk_count"] >= 2

        async with AsyncSessionLocal() as session:
            rows = (
                await session.execute(select(ChunkEntity).where(ChunkEntity.document_id == doc_id))
            ).scalars().all()
            parent_ids = set()
            for r in rows:
                meta = json.loads(r.metadata_json or "{}")
                assert meta.get("parent_id")
                assert meta.get("parent_text")
                parent_ids.add(meta["parent_id"])
            assert len(parent_ids) == 1

            # Query matching multiple child chunks collapses to 1 deduplicated parent passage
            hits = await HybridSearchService.search(
                session,
                col_id,
                "node raft ping",
                top_k=5,
                strategy="hybrid",
            )
            assert len(hits) == 1
            assert "EARLY_FACT_MARKER_ALPHA" in hits[0].passage
            assert "LATE_CAVEAT_GAMMA" in hits[0].passage
    finally:
        EmbeddingService._local_model = prev_local
