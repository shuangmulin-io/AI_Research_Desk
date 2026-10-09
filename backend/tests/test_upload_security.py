import pytest
import io
from fastapi.testclient import TestClient
from app.main import app
from app.core.config import settings

client = TestClient(app)

@pytest.fixture(autouse=True)
def ensure_default_collection():
    # Ensure workspace and collection exist
    res = client.get("/api/collections")
    assert res.status_code == 200
    cols = res.json()
    if cols:
        return cols[0]["id"]
    
    ws_res = client.post("/api/workspaces", json={"name": "Test WS", "description": "Test"})
    ws_id = ws_res.json()["id"]
    col_res = client.post("/api/collections", json={"workspace_id": ws_id, "name": "Test Col"})
    return col_res.json()["id"]

def test_reject_unsupported_file_extension(ensure_default_collection):
    col_id = ensure_default_collection
    file_content = b"echo Hacked!"
    files = {"file": ("malicious.bat", io.BytesIO(file_content), "application/x-bat")}
    response = client.post(f"/api/collections/{col_id}/upload", files=files)
    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]

def test_reject_empty_file(ensure_default_collection):
    col_id = ensure_default_collection
    files = {"file": ("empty.txt", io.BytesIO(b""), "text/plain")}
    response = client.post(f"/api/collections/{col_id}/upload", files=files)
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()

def test_sanitize_path_traversal_filename(ensure_default_collection):
    col_id = ensure_default_collection
    file_content = b"# Safe Document\nThis file had a malicious traversal name."
    # Traversal in filename header
    files = {"file": ("../../evil_traversal.txt", io.BytesIO(file_content), "text/plain")}
    response = client.post(f"/api/collections/{col_id}/upload", files=files)
    
    # Must succeed because filename was safely sanitized to base name inside uploads_dir
    assert response.status_code == 200
    data = response.json()
    assert ".." not in data["filename"]
    assert "/" not in data["filename"]
    assert "\\" not in data["filename"]
    
    # Confirm the file was saved strictly inside settings.uploads_dir
    matching_files = list(settings.uploads_dir.glob(f"{data['document_id']}_*"))
    assert len(matching_files) == 1
    assert matching_files[0].resolve().is_relative_to(settings.uploads_dir.resolve())
