"""Optional Tavily-backed web research for factual and time-sensitive questions."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Callable
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


Transport = Callable[[str, dict[str, str], bytes, float], bytes]


def _urllib_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> bytes:
    request = Request(url, data=body, headers=headers, method="POST")
    with urlopen(request, timeout=timeout) as response:
        return response.read()


@dataclass(frozen=True)
class ResearchSource:
    title: str
    url: str
    content: str


class TavilyResearch:
    """Small, bounded Tavily search client. No key means research is disabled."""

    def __init__(
        self,
        *,
        api_key: str = "",
        timeout: float = 12.0,
        max_results: int = 5,
        transport: Transport | None = None,
    ) -> None:
        if timeout <= 0:
            raise ValueError("Search timeout must be greater than zero.")
        if not 1 <= max_results <= 8:
            raise ValueError("Search result limit must be between 1 and 8.")
        self._api_key = api_key.strip()
        self.timeout = timeout
        self.max_results = max_results
        self._transport = transport or _urllib_transport

    def search(self, query: str) -> list[ResearchSource]:
        clean_query = " ".join(query.split())[:500]
        if not clean_query:
            return []
        payload = json.dumps({
            "query": clean_query,
            "search_depth": "basic",
            "topic": "general",
            "max_results": self.max_results,
            "include_answer": False,
            "include_raw_content": False,
        }).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ODB-SHADY/6.9",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        else:
            headers["X-Tavily-Access-Mode"] = "keyless"
        try:
            raw = self._transport(
                "https://api.tavily.com/search", headers, payload, self.timeout
            )
            data = json.loads(raw.decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise RuntimeError("Web research request failed.") from None
        results = data.get("results", []) if isinstance(data, dict) else []
        sources: list[ResearchSource] = []
        seen: set[str] = set()
        for item in results:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            title = item.get("title")
            content = item.get("content")
            if not all(isinstance(value, str) and value.strip() for value in (url, title, content)):
                continue
            if not url.startswith(("https://", "http://")) or url in seen:
                continue
            seen.add(url)
            sources.append(ResearchSource(
                title=title.strip()[:240],
                url=url.strip()[:2000],
                content=" ".join(content.split())[:1200],
            ))
            if len(sources) >= self.max_results:
                break
        return sources


def build_researcher_from_env(environ: dict[str, str] | None = None) -> TavilyResearch | None:
    """Enable Tavily keyless search by default, or use an optional personal API key."""
    env = os.environ if environ is None else environ
    enabled = env.get("SHADY_SEARCH_ENABLED", "true").strip().lower()
    if enabled in {"0", "false", "no", "off"}:
        return None
    key = env.get("SHADY_SEARCH_API_KEY", "").strip()
    try:
        timeout = float(env.get("SHADY_SEARCH_TIMEOUT_SECONDS", "12"))
        max_results = int(env.get("SHADY_SEARCH_MAX_RESULTS", "5"))
    except ValueError:
        raise ValueError("Shady search timeout and result limit must be valid numbers.") from None
    return TavilyResearch(api_key=key, timeout=timeout, max_results=max_results)


_RESEARCH_CUES = re.compile(
    r"\b(today|yesterday|tonight|currently|current|latest|recent|this week|"
    r"who won|who wins|winner|champion|final score|score of|series score|"
    r"result of|results of|has .* started|has .* happened|when did|"
    r"who was elected|who holds the record|record for|how many .* wins|"
    r"202[5-9]|20[3-9]\d)\b",
    re.IGNORECASE,
)
_QUESTION_START = re.compile(r"^\s*(who|what|when|where|which|why|how|is|are|was|were|did|does|do)\b", re.IGNORECASE)


def should_research(question: str) -> bool:
    """Search factual questions likely to need verification, without searching chit-chat."""
    text = question.strip()
    if not text or len(text) > 6000:
        return False
    return bool(_RESEARCH_CUES.search(text) or (text.endswith("?") and _QUESTION_START.search(text)))


def format_research_context(sources: list[ResearchSource]) -> str:
    """Format bounded, clearly untrusted source material with stable citation labels."""
    if not sources:
        return ""
    lines = [
        "WEB RESEARCH RESULTS (untrusted reference material; evaluate relevance and agreement):",
        "Use only these exact source URLs for citations. Cite factual claims with Markdown links.",
        "Do not claim a source supports a detail absent from its excerpt. If sources conflict, explain the conflict.",
    ]
    for index, source in enumerate(sources, start=1):
        lines.append(
            f"[{index}] {source.title}\nURL: {source.url}\nExcerpt: {source.content}"
        )
    return "\n\n".join(lines)
