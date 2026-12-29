import io
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.ingestion import DocumentIngestionService
from app.services.web_search import WebSearchService


BACKEND_DIR = Path(__file__).resolve().parent.parent


def _build_docx_bytes(document_xml: bytes, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()


def test_docx_rejects_utf16_doctype_and_returns_400(tmp_path: Path):
    xml_text = (
        '<?xml version="1.0" encoding="UTF-16"?>'
        '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>&xxe;</w:t></w:r></w:p></w:body></w:document>"
    )
    docx_bytes = _build_docx_bytes(xml_text.encode("utf-16"))
    docx_path = tmp_path / "utf16_xxe.docx"
    docx_path.write_bytes(docx_bytes)

    with pytest.raises(ValueError, match="DTD or ENTITY"):
        DocumentIngestionService._parse_docx(docx_path, "utf16_xxe.docx")

    client = TestClient(app)
    ws_id = client.post("/api/workspaces", json={"name": "XML WS"}).json()["id"]
    col_id = client.post(
        "/api/collections", json={"workspace_id": ws_id, "name": "XML Col"}
    ).json()["id"]
    res = client.post(
        f"/api/collections/{col_id}/upload",
        files={
            "file": (
                "utf16_xxe.docx",
                io.BytesIO(docx_bytes),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert res.status_code == 400


def test_docx_rejects_billion_laughs_entity_expansion(tmp_path: Path):
    padding = "<!-- " + ("x" * 70_000) + " -->"
    xml_text = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        + padding
        + "<!DOCTYPE lolz ["
        '<!ENTITY lol "lol">'
        '<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">'
        '<!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">'
        "]>"
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>&lol3;</w:t></w:r></w:p></w:body></w:document>"
    )
    docx_bytes = _build_docx_bytes(xml_text.encode("utf-8"), compression=zipfile.ZIP_STORED)
    docx_path = tmp_path / "billion_laughs.docx"
    docx_path.write_bytes(docx_bytes)

    with pytest.raises(ValueError, match="DTD or ENTITY"):
        DocumentIngestionService._parse_docx(docx_path, "billion_laughs.docx")


@pytest.mark.asyncio
async def test_ddgs_search_returns_formatted_evidence():
    class FakeDDGS:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def text(self, query: str, max_results: int = 4):
            return [
                {
                    "title": "Example Result",
                    "href": "https://example.org/article",
                    "body": f"Snippet for {query}",
                }
            ][:max_results]

    with (
        patch("app.services.web_search.DDGS", FakeDDGS),
        patch("app.services.web_search.trafilatura", None),
    ):
        items = await WebSearchService._search_duckduckgo("rag evals", max_results=2)

    assert len(items) == 1
    assert items[0].source_title == "Example Result"
    assert items[0].source_url == "https://example.org/article"
    assert items[0].passage == "Snippet for rag evals"
    assert items[0].retrieval_method == "web"
    assert items[0].source_type == "external_web"


def test_requirements_and_lockfile_hygiene():
    req_text = (BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8")
    req_dev_text = (BACKEND_DIR / "requirements-dev.txt").read_text(encoding="utf-8")
    lock_text = (BACKEND_DIR / "requirements.lock").read_text(encoding="utf-8")

    # Runtime requirements must not bundle test tools or deprecated duckduckgo-search
    assert "pytest" not in req_text
    assert "duckduckgo-search" not in req_text
    for pkg in ("ddgs", "defusedxml", "numpy", "httpcore"):
        assert pkg in req_text

    # Dev requirements must include test & audit tooling
    assert "-r requirements.txt" in req_dev_text
    assert "pytest" in req_dev_text
    assert "pip-audit" in req_dev_text

    # Universal lockfile must contain SHA-256 hashes
    assert "--hash=sha256:" in lock_text
