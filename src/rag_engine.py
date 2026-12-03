"""Lightweight hybrid RAG engine (TF-IDF + cosine similarity + keyword boost).

Parses the bundled Markdown SaaS retention playbook into policy-coded chunks
and retrieves the most relevant sections with zero heavy Torch/C++ dependencies.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from src.schemas import PolicyChunk

DEFAULT_PLAYBOOK_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "saas_retention_playbook.md"
)

# Domain-specific boost terms mapped to policy codes so high-signal retention
# cues reliably surface the exact governing policy even in short tickets.
POLICY_INTENT_KEYWORDS: dict[str, set[str]] = {
    "POL-001": {
        "price", "pricing", "expensive", "budget", "cost", "discount", "cut",
        "roi", "cheaper", "afford", "downgrade", "seat", "seats", "tight",
    },
    "POL-002": {
        "billing", "invoice", "refund", "double", "duplicate", "charged",
        "charge", "auto-renew", "renewal", "overcharged", "credit", "prorated",
    },
    "POL-003": {
        "feature", "integration", "snowflake", "bigquery", "salesforce", "sso",
        "saml", "rbac", "api", "webhook", "roadmap", "missing", "limitation",
    },
    "POL-004": {
        "competitor", "mixpanel", "amplitude", "looker", "tableau", "datadog",
        "hubspot", "switching", "migrate", "migration", "quote", "match",
    },
    "POL-005": {
        "support", "onboarding", "adoption", "training", "slow", "response",
        "unresponsive", "bug", "bugs", "sla", "outage", "frustrated", "csm",
    },
    "POL-006": {
        "pause", "seasonal", "hibernate", "downsizing", "freeze", "temporary",
        "slowdown", "restructuring", "layoff", "project",
    },
    "POL-007": {
        "legal", "lawsuit", "attorney", "lawyer", "gdpr", "soc2", "breach",
        "chargeback", "dispute", "enterprise", "escalation", "compliance",
    },
}


class PolicyRAGEngine:
    """Markdown policy handbook chunker and local hybrid retriever."""

    def __init__(self, playbook_path: str | Path = DEFAULT_PLAYBOOK_PATH) -> None:
        self.playbook_path = Path(playbook_path)
        self.chunks: list[PolicyChunk] = []
        self._vectorizer: Optional[TfidfVectorizer] = None
        self._matrix = None
        self._load_and_index()

    def _load_and_index(self) -> None:
        if not self.playbook_path.exists():
            raise FileNotFoundError(f"Playbook not found at: {self.playbook_path}")

        raw_md = self.playbook_path.read_text(encoding="utf-8")
        self.chunks = self._parse_markdown(raw_md)
        if not self.chunks:
            raise ValueError("No policy sections could be parsed from the playbook.")

        corpus = [
            f"{c.policy_code} {c.title} {c.section} {c.content}" for c in self.chunks
        ]
        self._vectorizer = TfidfVectorizer(
            ngram_range=(1, 2),
            stop_words="english",
            sublinear_tf=True,
        )
        self._matrix = self._vectorizer.fit_transform(corpus)

    def _parse_markdown(self, raw_md: str) -> list[PolicyChunk]:
        """Split playbook by level-2 policy sections (`## [POL-XXX] ...`)."""
        sections = re.split(r"(?m)^##\s+", raw_md)
        chunks: list[PolicyChunk] = []

        for idx, block in enumerate(sections):
            block = block.strip()
            if not block:
                continue
            lines = block.splitlines()
            heading = lines[0].strip()
            body = "\n".join(lines[1:]).strip()

            code_match = re.search(r"\[(POL-\d+)\]", heading)
            if not code_match:
                continue

            policy_code = code_match.group(1)
            title = re.sub(r"\[POL-\d+\]\s*", "", heading).strip()
            subsections = re.findall(r"(?m)^###\s+(.+)$", body)
            keywords = sorted(POLICY_INTENT_KEYWORDS.get(policy_code, set()))

            chunks.append(
                PolicyChunk(
                    chunk_id=f"{policy_code.lower()}-{idx}",
                    policy_code=policy_code,
                    title=title,
                    section=", ".join(subsections[:3]),
                    content=body,
                    keywords=keywords,
                )
            )
        return chunks

    @property
    def valid_policy_codes(self) -> set[str]:
        return {c.policy_code for c in self.chunks}

    def retrieve(self, query: str, top_k: int = 3) -> list[PolicyChunk]:
        """Retrieve top-K policy chunks using TF-IDF cosine similarity + keyword boost."""
        if not query.strip() or not self.chunks or self._vectorizer is None:
            return []

        q_vec = self._vectorizer.transform([query])
        tfidf_scores = cosine_similarity(q_vec, self._matrix).flatten()

        query_tokens = set(re.findall(r"[a-z0-9\-]+", query.lower()))
        scored_chunks: list[PolicyChunk] = []

        for chunk, base_score in zip(self.chunks, tfidf_scores):
            intent_terms = POLICY_INTENT_KEYWORDS.get(chunk.policy_code, set())
            keyword_hits = len(query_tokens & intent_terms)
            # Explicit policy code mention gives a strong direct boost
            code_boost = 0.35 if chunk.policy_code.lower() in query.lower() else 0.0
            keyword_boost = min(keyword_hits * 0.08, 0.40)
            hybrid_score = round(float(base_score) + keyword_boost + code_boost, 4)

            scored_chunks.append(chunk.model_copy(update={"score": hybrid_score}))

        scored_chunks.sort(key=lambda c: c.score, reverse=True)
        return scored_chunks[: max(1, top_k)]

    def format_context_for_llm(self, chunks: list[PolicyChunk]) -> str:
        """Render retrieved chunks into a clean grounded context block for prompting."""
        blocks = []
        for c in chunks:
            blocks.append(
                f"### [{c.policy_code}] {c.title} (relevance={c.score:.2f})\n{c.content}"
            )
        return "\n\n---\n\n".join(blocks)
