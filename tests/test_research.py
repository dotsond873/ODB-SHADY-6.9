import json

from shady.conversation import ConversationService
from shady.memory import MemoryStore
from shady.providers import ModelRouter
from shady.research import ResearchSource, TavilyResearch, format_research_context, should_research


def test_tavily_search_sends_bounded_request_and_parses_sources():
    captured = {}

    def transport(url, headers, body, timeout):
        captured.update(url=url, headers=headers, payload=json.loads(body), timeout=timeout)
        return json.dumps({
            "results": [
                {"title": "Official results", "url": "https://example.com/results", "content": "The final score was 3-1."},
                {"title": "Duplicate", "url": "https://example.com/results", "content": "Duplicate result."},
                {"title": "Bad URL", "url": "javascript:alert(1)", "content": "Ignore this."},
            ]
        }).encode()

    client = TavilyResearch(api_key="test-secret", max_results=4, transport=transport)
    sources = client.search("  who won the final?  ")

    assert captured["url"] == "https://api.tavily.com/search"
    assert captured["headers"]["Authorization"] == "Bearer test-secret"
    assert captured["payload"]["query"] == "who won the final?"
    assert captured["payload"]["max_results"] == 4
    assert len(sources) == 1
    assert sources[0].title == "Official results"


def test_search_intent_detects_current_results_and_direct_fact_questions():
    assert should_research("Who won the 2026 NBA Finals?")
    assert should_research("What is the latest news about the tournament?")
    assert should_research("Who holds the record for most PGA Tour wins?")
    assert not should_research("lololol")
    assert not should_research("Tell me a joke.")


def test_research_context_includes_exact_source_links():
    context = format_research_context([
        ResearchSource("Official results", "https://example.com/final", "Team A won 3-1.")
    ])
    assert "WEB RESEARCH RESULTS" in context
    assert "[1] Official results" in context
    assert "https://example.com/final" in context
    assert "Team A won 3-1." in context


def test_conversation_includes_research_and_continues_if_search_fails(tmp_path):
    class Researcher:
        def __init__(self, fail=False):
            self.fail = fail

        def search(self, query):
            if self.fail:
                raise RuntimeError("offline")
            return [ResearchSource("Official source", "https://example.com/source", "Verified detail.")]

    class InspectProvider:
        name = "inspect"

        def __init__(self):
            self.prompt = ""
            self.messages = []

        def complete(self, *, system_prompt, messages):
            self.prompt = system_prompt
            self.messages = messages
            return "Answer."

    provider = InspectProvider()
    service = ConversationService(
        ModelRouter([provider]),
        MemoryStore(tmp_path / "research.sqlite3"),
        session_id="research-session",
        researcher=Researcher(),
    )
    assert service.reply("Who won the 2026 championship?") == "Answer."
    assert "untrusted reference material" in provider.prompt
    assert "https://example.com/source" in provider.messages[-1]["content"]
    assert "Verified detail." in provider.messages[-1]["content"]

    fallback_provider = InspectProvider()
    fallback_service = ConversationService(
        ModelRouter([fallback_provider]),
        MemoryStore(tmp_path / "fallback.sqlite3"),
        session_id="fallback-session",
        researcher=Researcher(fail=True),
    )
    assert fallback_service.reply("Who won the 2026 championship?") == "Answer."
    assert "WEB RESEARCH RESULTS" not in fallback_provider.prompt
    assert len(fallback_provider.messages) == 1


def test_keyless_mode_uses_tavily_documented_access_header():
    captured = {}

    def transport(url, headers, body, timeout):
        captured["headers"] = headers
        return json.dumps({"results": []}).encode()

    client = TavilyResearch(transport=transport)
    assert client.search("a factual question") == []
    assert captured["headers"]["X-Tavily-Access-Mode"] == "keyless"
    assert "Authorization" not in captured["headers"]


def test_research_context_includes_source_metadata_and_verification_standards():
    source = ResearchSource(
        "Official league record",
        "https://www.pgatour.com/stats",
        "Player A has 82 wins.",
        score=0.91,
        published_date="2026-12-20",
    )
    context = format_research_context([source])
    assert "domain: www.pgatour.com" not in context
    assert "domain: pgatour.com" in context
    assert "search relevance score: 0.910 (not an authority rating)" in context
    assert "published date: 2026-12-20" in context
    assert "primary authority" in context
    assert "different organization/domain" in context
    assert "do not invent, alter, or imply that a URL was checked" in context
    assert "discovery lane: general (not a source-quality verdict)" in context
    assert "evidence supplied: search excerpt" in context


def test_conversation_adds_strict_source_verification_rules(tmp_path):
    class Researcher:
        def search(self, query):
            return [
                ResearchSource("Official record", "https://league.example/stats", "Record is 82."),
                ResearchSource("Independent report", "https://news.example/report", "Record is 82."),
            ]

    class InspectProvider:
        name = "inspect"

        def __init__(self):
            self.prompt = ""

        def complete(self, *, system_prompt, messages):
            self.prompt = system_prompt
            return "Answer."

    provider = InspectProvider()
    service = ConversationService(
        ModelRouter([provider]),
        MemoryStore(tmp_path / "source-rules.sqlite3"),
        researcher=Researcher(),
    )
    service.reply("Who holds the record for most PGA Tour wins?")
    assert "Source quality outranks search position" in provider.prompt
    assert "genuinely independent organization/domain" in provider.prompt
    assert "Never fabricate a URL" in provider.prompt
    assert "retain his irreverent voice" in provider.prompt
    assert "search that organization's own domain directly" in provider.prompt
    assert "Do not promise to keep monitoring" in provider.prompt



def test_search_targets_known_primary_domain_and_preserves_evidence_lanes():
    calls = []

    def transport(url, headers, body, timeout):
        payload = json.loads(body)
        calls.append(payload)
        if payload.get("include_domains") == ["fifa.com"]:
            results = [{
                "title": "FIFA final report",
                "url": "https://www.fifa.com/tournaments/world-cup",
                "content": "Spain won the final.",
                "raw_content": "Full FIFA match report: Spain beat Argentina 1-0.",
                "score": 0.8,
            }]
        elif "independent reputable news reporting" in payload["query"]:
            results = [{
                "title": "Reuters match report",
                "url": "https://www.reuters.com/sports/football/final",
                "content": "Reuters independently reports the final result.",
                "score": 0.7,
            }]
        else:
            results = [{
                "title": "Unranked sports blog",
                "url": "https://example.net/world-cup",
                "content": "A secondary recap.",
                "score": 0.99,
            }]
        return json.dumps({"results": results}).encode()

    client = TavilyResearch(max_results=8, transport=transport)
    sources = client.search("Who won the 2026 FIFA World Cup final?")

    assert len(calls) == 3
    assert calls[0]["include_domains"] == ["fifa.com"]
    assert calls[0]["search_depth"] == "advanced"
    assert calls[0]["include_raw_content"] is True
    assert [source.discovery_lane for source in sources] == [
        "primary-domain-targeted",
        "independent-reporting-discovery",
        "general-discovery",
    ]
    assert sources[0].content_kind == "page text"
    assert "Full FIFA match report" in sources[0].content


def test_unknown_subject_starts_with_official_source_discovery():
    calls = []

    def transport(url, headers, body, timeout):
        payload = json.loads(body)
        calls.append(payload)
        return json.dumps({"results": []}).encode()

    client = TavilyResearch(transport=transport)
    assert client.search("Who won the local chess tournament?") == []
    assert calls[0]["query"].startswith("official source ")
    assert "include_domains" not in calls[0]
