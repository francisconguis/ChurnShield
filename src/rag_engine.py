"""Lightweight hybrid RAG engine (TF-IDF + cosine similarity + keyword boost).

Parses either the bundled Markdown SaaS retention playbook or a user-uploaded
company policy handbook (.md / .txt) into policy-coded chunks and retrieves
the most relevant sections with zero heavy Torch/C++ dependencies.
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

# General retention domain keywords used to auto-tag custom company playbooks
GENERIC_DOMAIN_TERMS: set[str] = set().union(*POLICY_INTENT_KEYWORDS.values())


class PolicyRAGEngine:
    """Markdown / plain-text policy handbook chunker and local hybrid retriever."""

    def __init__(
        self,
        playbook_path: str | Path = DEFAULT_PLAYBOOK_PATH,
        raw_text: Optional[str] = None,
        source_name: Optional[str] = None,
    ) -> None:
        self.playbook_path = Path(playbook_path)
        self.source_name = source_name or self.playbook_path.name
        self.is_custom = raw_text is not None
        self.chunks: list[PolicyChunk] = []
        self._vectorizer: Optional[TfidfVectorizer] = None
        self._matrix = None
        self._load_and_index(raw_text=raw_text)

    @classmethod
    def from_text(cls, raw_text: str, source_name: str = "custom_playbook.md") -> "PolicyRAGEngine":
        """Build a PolicyRAGEngine directly from an uploaded Markdown or text string."""
        return cls(raw_text=raw_text, source_name=source_name)

    def _load_and_index(self, raw_text: Optional[str] = None) -> None:
        if raw_text is None:
            if not self.playbook_path.exists():
                raise FileNotFoundError(f"Playbook not found at: {self.playbook_path}")
            raw_md = self.playbook_path.read_text(encoding="utf-8")
        else:
            raw_md = raw_text

        self.chunks = self._parse_document(raw_md)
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

    def _parse_document(self, raw_md: str) -> list[PolicyChunk]:
        """Parse policy sections from structured [POL-XXX] markdown, standard markdown, or plain text."""
        text = raw_md.strip()
        if not text:
            return []

        # 1. Preferred format: level-2 headings with explicit [POL-XXX] codes
        sections = re.split(r"(?m)^##\s+", text)
        coded_chunks: list[PolicyChunk] = []
        for idx, block in enumerate(sections):
            block = block.strip()
            if not block:
                continue
            lines = block.splitlines()
            heading = lines[0].strip()
            body = "\n".join(lines[1:]).strip()

            code_match = re.search(r"\[([A-Z]+-\d+)\]", heading)
            if not code_match:
                continue

            policy_code = code_match.group(1)
            title = re.sub(r"\[[A-Z]+-\d+\]\s*", "", heading).strip()
            subsections = re.findall(r"(?m)^###\s+(.+)$", body)
            keywords = sorted(
                POLICY_INTENT_KEYWORDS.get(policy_code, set())
                | (set(re.findall(r"[a-z0-9\-]+", f"{title} {body}".lower())) & GENERIC_DOMAIN_TERMS)
            )
            coded_chunks.append(
                PolicyChunk(
                    chunk_id=f"{policy_code.lower()}-{idx}",
                    policy_code=policy_code,
                    title=title or policy_code,
                    section=", ".join(subsections[:3]),
                    content=body or heading,
                    keywords=keywords,
                )
            )
        if coded_chunks:
            return coded_chunks

        # 2. Custom company Markdown with standard # / ## headings (no [POL-XXX] tags)
        md_sections = re.split(r"(?m)^#{1,3}\s+", text)
        md_chunks: list[PolicyChunk] = []
        seq = 1
        for block in md_sections:
            block = block.strip()
            if not block:
                continue
            lines = block.splitlines()
            heading = lines[0].strip()
            body = "\n".join(lines[1:]).strip()
            if not body and len(lines) == 1 and len(md_sections) > 2:
                # Skip bare document title line when followed by real sections
                continue
            policy_code = f"CUSTOM-{seq:03d}"
            content = body or heading
            tokens = set(re.findall(r"[a-z0-9\-]+", f"{heading} {content}".lower()))
            keywords = sorted(tokens & GENERIC_DOMAIN_TERMS)
            md_chunks.append(
                PolicyChunk(
                    chunk_id=f"custom-{seq}",
                    policy_code=policy_code,
                    title=heading[:100],
                    section=self.source_name,
                    content=content,
                    keywords=keywords,
                )
            )
            seq += 1
        if md_chunks:
            return md_chunks

        # 3. Plain-text fallback: chunk by paragraphs (double newline)
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if len(p.strip()) >= 15]
        if not paragraphs:
            paragraphs = [text]

        plain_chunks: list[PolicyChunk] = []
        for idx, para in enumerate(paragraphs, 1):
            first_line = para.splitlines()[0].strip()
            title = first_line[:80] + ("..." if len(first_line) > 80 else "")
            tokens = set(re.findall(r"[a-z0-9\-]+", para.lower()))
            plain_chunks.append(
                PolicyChunk(
                    chunk_id=f"custom-{idx}",
                    policy_code=f"CUSTOM-{idx:03d}",
                    title=title,
                    section=self.source_name,
                    content=para,
                    keywords=sorted(tokens & GENERIC_DOMAIN_TERMS),
                )
            )
        return plain_chunks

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
            intent_terms = POLICY_INTENT_KEYWORDS.get(chunk.policy_code) or set(chunk.keywords)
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
