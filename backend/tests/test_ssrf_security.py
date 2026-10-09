import pytest
from app.services.web_search import WebSearchService, is_safe_public_url

def test_block_loopback_urls():
    assert is_safe_public_url("http://localhost:8000") is False
    assert is_safe_public_url("http://127.0.0.1:8000") is False
    assert is_safe_public_url("http://127.0.0.2:8000") is False
    assert is_safe_public_url("http://0.0.0.0:8000") is False
    assert is_safe_public_url("http://service.localhost") is False

def test_block_cloud_metadata_urls():
    assert is_safe_public_url("http://169.254.169.254/latest/meta-data/") is False

def test_block_private_subnets():
    assert is_safe_public_url("http://192.168.1.1") is False
    assert is_safe_public_url("http://10.0.0.1") is False
    assert is_safe_public_url("http://172.16.0.1") is False

def test_block_non_http_schemes():
    assert is_safe_public_url("file:///etc/passwd") is False
    assert is_safe_public_url("ftp://example.com") is False
    assert is_safe_public_url("gopher://example.com") is False
    assert is_safe_public_url("javascript:alert(1)") is False

def test_allow_valid_public_domain():
    assert is_safe_public_url("https://en.wikipedia.org") is True
    assert is_safe_public_url("https://github.com") is True

@pytest.mark.asyncio
async def test_verify_url_blocks_internal():
    assert await WebSearchService.verify_url("http://127.0.0.1:8000/api/health") is False
