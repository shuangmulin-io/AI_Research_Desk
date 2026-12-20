import asyncio
import hashlib
import ipaddress
import socket
from typing import List, Optional
from urllib.parse import urljoin, urlparse
import httpx
from app.core.config import settings
from app.models.schemas import EvidenceItem

try:
    from duckduckgo_search import DDGS
except ImportError:
    DDGS = None

try:
    import trafilatura
except ImportError:
    trafilatura = None

_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_ALLOWED_FETCH_PORTS = frozenset({None, 80, 443})
_ALLOWED_HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
_MAX_FETCH_BYTES = 2 * 1024 * 1024  # 2 MB cap on streamed external HTML responses


def _make_web_source_id(url: str, fallback_idx: int) -> str:
    if url:
        return f"web_{hashlib.sha256(url.encode('utf-8')).hexdigest()[:8]}"
    return f"web_{fallback_idx}"


def is_safe_public_url(url: str) -> bool:
    """Validates that a URL is http/https and does not resolve to private/local/reserved IP addresses (SSRF prevention)."""
    try:
        parsed = urlparse(url)
        if parsed.scheme.lower() not in ("http", "https"):
            return False

        if parsed.port not in _ALLOWED_FETCH_PORTS:
            return False

        hostname = parsed.hostname
        if not hostname:
            return False

        hostname_lower = hostname.lower()
        if (
            hostname_lower in ("localhost", "0.0.0.0")
            or hostname_lower.endswith(".local")
            or hostname_lower.endswith(".internal")
            or hostname_lower.endswith(".localhost")
        ):
            return False

        addr_info = socket.getaddrinfo(hostname, None)
        if not addr_info:
            return False

        for family, _, _, _, sockaddr in addr_info:
            ip_str = sockaddr[0]
            ip = ipaddress.ip_address(ip_str)
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
                ip = ip.ipv4_mapped

            if (
                not ip.is_global
                or ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
                or ip.is_unspecified
            ):
                return False

        return True
    except Exception:
        return False


async def is_safe_public_url_async(url: str) -> bool:
    """Async wrapper around is_safe_public_url to avoid blocking the event loop on DNS resolution."""
    return await asyncio.to_thread(is_safe_public_url, url)


def _ddgs_search_sync(query: str, max_results: int) -> list:
    with DDGS() as ddgs:
        return list(ddgs.text(query, max_results=max_results))


class WebSearchService:
    @classmethod
    def is_safe_public_url(cls, url: str) -> bool:
        return is_safe_public_url(url)

    @classmethod
    async def is_safe_public_url_async(cls, url: str) -> bool:
        return await is_safe_public_url_async(url)

    @classmethod
    async def _safe_fetch_html(cls, url: str, max_redirects: int = 3) -> Optional[str]:
        """Fetches HTML safely with manual SSRF-checked redirects, Content-Type check, and 2 MB stream cap."""
        current_url = url
        try:
            async with httpx.AsyncClient(
                timeout=5.0, follow_redirects=False, trust_env=False
            ) as client:
                for _ in range(max_redirects + 1):
                    if not await is_safe_public_url_async(current_url):
                        return None
                    async with client.stream("GET", current_url) as resp:
                        if resp.status_code in _REDIRECT_STATUS_CODES:
                            location = resp.headers.get("location")
                            if not location:
                                return None
                            current_url = urljoin(current_url, location)
                            continue
                        if not (200 <= resp.status_code < 400):
                            return None
                        content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                        if content_type and content_type not in _ALLOWED_HTML_CONTENT_TYPES:
                            return None
                        chunks: List[bytes] = []
                        total = 0
                        async for chunk in resp.aiter_bytes():
                            total += len(chunk)
                            if total >= _MAX_FETCH_BYTES:
                                remaining = _MAX_FETCH_BYTES - (total - len(chunk))
                                if remaining > 0:
                                    chunks.append(chunk[:remaining])
                                break
                            chunks.append(chunk)
                        raw = b"".join(chunks)
                        return raw.decode("utf-8", errors="ignore")[:200_000]
        except Exception:
            return None
        return None

    @classmethod
    async def verify_url(cls, url: str, max_redirects: int = 3) -> bool:
        current_url = url
        try:
            async with httpx.AsyncClient(
                timeout=3.0, follow_redirects=False, trust_env=False
            ) as client:
                for _ in range(max_redirects + 1):
                    if not await is_safe_public_url_async(current_url):
                        return False
                    resp = await client.head(current_url)
                    if resp.status_code in _REDIRECT_STATUS_CODES:
                        location = resp.headers.get("location")
                        if not location:
                            return False
                        current_url = urljoin(current_url, location)
                        continue
                    return resp.status_code < 400
        except Exception:
            return False
        return False

    @classmethod
    async def search(cls, query: str, max_results: int = 4) -> List[EvidenceItem]:
        if settings.tavily_api_key:
            return await cls._search_tavily(query, max_results)
        return await cls._search_duckduckgo(query, max_results)

    @classmethod
    async def _search_tavily(cls, query: str, max_results: int) -> List[EvidenceItem]:
        evidence: List[EvidenceItem] = []
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(
                    "https://api.tavily.com/search",
                    json={
                        "api_key": settings.tavily_api_key,
                        "query": query,
                        "search_depth": "basic",
                        "max_results": max_results,
                        "include_answer": False,
                    },
                )
                data = res.json()
                for idx, r in enumerate(data.get("results", [])):
                    url = r.get("url", "")
                    title = r.get("title", "Web Source")
                    content = r.get("content", "")

                    evidence.append(EvidenceItem(
                        evidence_id=f"web_ev_{idx + 1:03d}",
                        source_id=_make_web_source_id(url, idx + 1),
                        source_title=title,
                        source_url=url,
                        locator=f"{title} (Web Source)",
                        passage=content,
                        retrieval_method="web",
                        retrieval_score=0.9,
                        source_type="external_web",
                    ))
        except Exception:
            pass
        return evidence

    @classmethod
    async def _search_duckduckgo(cls, query: str, max_results: int) -> List[EvidenceItem]:
        evidence: List[EvidenceItem] = []
        if DDGS is None:
            return evidence

        try:
            results = await asyncio.to_thread(_ddgs_search_sync, query, max_results)

            for idx, r in enumerate(results):
                url = r.get("href", "")
                title = r.get("title", "Web Source")
                body = r.get("body", "")

                cleaned_text = body
                if trafilatura and url:
                    html = await cls._safe_fetch_html(url)
                    if html:
                        try:
                            extracted = await asyncio.to_thread(trafilatura.extract, html)
                            if extracted:
                                cleaned_text = extracted[:1500]
                        except Exception:
                            pass

                evidence.append(EvidenceItem(
                    evidence_id=f"web_ev_{idx + 1:03d}",
                    source_id=_make_web_source_id(url, idx + 1),
                    source_title=title,
                    source_url=url,
                    locator=f"{title} (Web Source)",
                    passage=cleaned_text,
                    retrieval_method="web",
                    retrieval_score=0.85,
                    source_type="external_web",
                ))
        except Exception:
            pass
        return evidence
