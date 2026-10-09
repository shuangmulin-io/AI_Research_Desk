import pytest
import asyncio
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_research_run_rejects_missing_collection():
    response = client.post("/api/research/run", json={
        "collection_id": "non_existent_col_12345",
        "question": "What are the core facts?"
    })
    assert response.status_code == 404
    assert "Collection not found" in response.json()["detail"]

def test_research_run_starts_with_isolated_session():
    # First get or create collection
    cols_res = client.get("/api/collections")
    assert cols_res.status_code == 200
    cols = cols_res.json()
    if not cols:
        ws_res = client.post("/api/workspaces", json={"name": "Test WS"})
        ws_id = ws_res.json()["id"]
        col_res = client.post("/api/collections", json={"workspace_id": ws_id, "name": "Col 1"})
        col_id = col_res.json()["id"]
    else:
        col_id = cols[0]["id"]

    response = client.post("/api/research/run", json={
        "collection_id": col_id,
        "question": "Test question for session lifecycle verification."
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "running"
    assert "run_id" in data
