import socket
import ipaddress
from urllib.parse import urlparse
import httpx
from typing import List, Optional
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

def is_safe_public_url(url: str) -> bool:
    """Validates that a URL is http/https and does not resolve to private/local/reserved IP addresses (SSRF prevention)."""
    try:
        parsed = urlparse(url)
        if parsed.scheme.lower() not in ("http", "https"):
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

            if (
                ip.is_private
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

class WebSearchService:
    @classmethod
    def is_safe_public_url(cls, url: str) -> bool:
        return is_safe_public_url(url)

    @classmethod
    async def verify_url(cls, url: str) -> bool:
        if not cls.is_safe_public_url(url):
            return False
        try:
            async with httpx.AsyncClient(timeout=3.0, follow_redirects=False) as client:
                resp = await client.head(url)
                return resp.status_code < 400
        except Exception:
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
                        "include_answer": False
                    }
                )
                data = res.json()
                for idx, r in enumerate(data.get("results", [])):
                    url = r.get("url", "")
                    title = r.get("title", "Web Source")
                    content = r.get("content", "")
                    
                    evidence.append(EvidenceItem(
                        evidence_id=f"web_ev_{idx+1:03d}",
                        source_id=f"web_{idx+1}",
                        source_title=title,
                        source_url=url,
                        locator=f"{title} (Web Source)",
                        passage=content,
                        retrieval_method="web",
                        retrieval_score=0.9,
                        source_type="external_web"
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
            with DDGS() as ddgs:
                results = list(ddgs.text(query, max_results=max_results))
                
            for idx, r in enumerate(results):
                url = r.get("href", "")
                title = r.get("title", "Web Source")
                body = r.get("body", "")
                
                cleaned_text = body
                if trafilatura and cls.is_safe_public_url(url):
                    try:
                        downloaded = trafilatura.fetch_url(url)
                        if downloaded:
                            extracted = trafilatura.extract(downloaded)
                            if extracted:
                                cleaned_text = extracted[:1500]
                    except Exception:
                        pass
                
                evidence.append(EvidenceItem(
                    evidence_id=f"web_ev_{idx+1:03d}",
                    source_id=f"web_{idx+1}",
                    source_title=title,
                    source_url=url,
                    locator=f"{title} (Web Source)",
                    passage=cleaned_text,
                    retrieval_method="web",
                    retrieval_score=0.85,
                    source_type="external_web"
                ))
        except Exception:
            pass
        return evidence
