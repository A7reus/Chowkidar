"""Relevance triage: decide whether a signal concerns the monitored company.

Live feeds such as the US Federal Register return many documents that match a
broad trade query but have nothing to do with a Bangladeshi apparel exporter
(controlled substances, semiconductors, cut flowers, unrelated country
sanctions programmes). Without a gate, each of them would become a generic
"high" risk. Triage runs before extraction and records an explainable decision
on every candidate signal.

Rules always run and are deterministic. In live mode the LLM reviews only the
borderline cases the rules cannot settle; if the model is unavailable the rule
decision stands and the fallback is recorded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

TriageMethod = Literal["rules", "llm", "rules_fallback"]

# Weighted terms that tie a signal to the company's sector, geography,
# buyer markets, or compliance obligations.
SECTOR_TERMS: dict[str, float] = {
    "apparel": 3.0,
    "garment": 3.0,
    "rmg": 3.0,
    "textile": 3.0,
    "cotton": 3.0,
    "yarn": 2.5,
    "fabric": 2.5,
    "knit": 2.0,
    "dye": 2.0,
    "footwear": 1.5,
    "leather": 1.5,
    "factory": 1.5,
    "factories": 1.5,
}
GEOGRAPHY_TERMS: dict[str, float] = {
    "bangladesh": 3.0,
    "bangladeshi": 3.0,
    "dhaka": 3.0,
    "chattogram": 3.0,
    "chittagong": 3.0,
    "gazipur": 3.0,
    "narayanganj": 3.0,
    "xinjiang": 2.5,
}
OBLIGATION_TERMS: dict[str, float] = {
    "forced labour": 3.0,
    "forced labor": 3.0,
    "uflpa": 3.0,
    "csddd": 3.0,
    "due diligence": 2.5,
    "supply chain": 2.0,
    "entity list": 2.0,
    "importer of record": 2.0,
    "importers of record": 2.0,
    "customs": 1.5,
    "cbp": 1.5,
    "traceability": 2.0,
    "export proceeds": 3.0,
    "export incentive": 3.0,
    "labour inspect": 2.0,
    "labor inspect": 2.0,
    "worker safety": 2.0,
    "port strike": 2.0,
    "freight": 1.5,
    "tariff": 1.0,
}
# Topics that, on their own, indicate a document is outside the company's scope.
OFF_PROFILE_TERMS: tuple[str, ...] = (
    "controlled substances",
    "schedule i",
    "schedule ii",
    "schedule iii",
    "schedule iv",
    "schedule v",
    "semiconductor",
    "cut flowers",
    "chrysanthemum",
    "chemical substances",
    "significant new use",
    "aircraft",
    "firearms",
    "pharmaceutical",
    "tobacco",
)
# Country sanctions programmes that matter only if the company trades there.
SANCTIONS_PROGRAMMES: tuple[str, ...] = (
    "syria",
    "cuba",
    "venezuela",
    "iran",
    "north korea",
    "russia",
    "belarus",
)

RELEVANT_THRESHOLD = 3.0
BORDERLINE_FLOOR = 1.0


@dataclass
class CompanyProfile:
    name: str
    country: str
    sector: str
    supplier_names: list[str] = field(default_factory=list)
    trade_countries: list[str] = field(default_factory=list)

    def describe(self) -> str:
        suppliers = ", ".join(self.supplier_names[:12]) or "none recorded"
        countries = ", ".join(sorted(set(self.trade_countries))) or "none recorded"
        return (
            f"Company: {self.name} ({self.sector}, {self.country}).\n"
            f"Supplier and buyer countries: {countries}.\n"
            f"Named suppliers: {suppliers}."
        )


@dataclass
class TriageResult:
    relevant: bool
    score: float
    reasons: list[str]
    method: TriageMethod = "rules"
    borderline: bool = False

    def as_metadata(self) -> dict[str, Any]:
        return {
            "relevant": self.relevant,
            "score": round(self.score, 2),
            "reasons": self.reasons,
            "method": self.method,
            "borderline": self.borderline,
        }


def _contains(text: str, term: str) -> bool:
    # Terms match as word prefixes ("semiconductor" also matches
    # "semiconductors"), except that a short final word must match whole, so
    # "schedule i" does not match "schedule includes".
    tail = r"\b" if len(term.split()[-1]) <= 2 else ""
    return re.search(rf"\b{re.escape(term)}{tail}", text) is not None


# Older GDELT signals carry the connector's search query in their text; it says
# nothing about the article and would otherwise score as relevance.
_GDELT_PROVENANCE = re.compile(r"Retrieved from GDELT DOC 2\.0 for the query:.*\Z", re.S)


def triage_rules(signal: dict[str, Any], profile: CompanyProfile) -> TriageResult:
    """Score a signal against the company profile with transparent, weighted terms."""
    text = _GDELT_PROVENANCE.sub(
        "", " ".join(str(signal.get(key) or "") for key in ("title", "summary", "raw_text"))
    ).lower()
    title = str(signal.get("title") or "").lower()
    score = 0.0
    reasons: list[str] = []

    if signal.get("supplier_id"):
        name = signal.get("supplier_name") or "a recorded supplier"
        score += 5.0
        reasons.append(f"linked to supplier {name}")

    for supplier in profile.supplier_names:
        if supplier and supplier.lower() in text:
            score += 4.0
            reasons.append(f"names supplier {supplier}")
            break

    for group, terms in (
        ("sector", SECTOR_TERMS),
        ("geography", GEOGRAPHY_TERMS),
        ("obligation", OBLIGATION_TERMS),
    ):
        hits = [term for term in terms if _contains(text, term)]
        if hits:
            group_score = min(sum(terms[term] for term in hits), 6.0)
            score += group_score
            reasons.append(f"{group}: {', '.join(hits[:4])}")

    off_profile = [term for term in OFF_PROFILE_TERMS if _contains(title, term)]
    if off_profile:
        score -= 4.0
        reasons.append(f"off-profile topic: {', '.join(off_profile[:3])}")

    trade_countries = {country.lower() for country in profile.trade_countries}
    programmes = [
        term
        for term in SANCTIONS_PROGRAMMES
        if _contains(title, term) and term not in trade_countries
    ]
    if programmes:
        score -= 3.0
        reasons.append(
            f"sanctions programme outside the company's trade countries: {', '.join(programmes[:3])}"
        )

    relevant = score >= RELEVANT_THRESHOLD
    borderline = BORDERLINE_FLOOR <= score < RELEVANT_THRESHOLD + 1.0 and not off_profile
    if not reasons:
        reasons.append("no sector, geography, supplier, or obligation terms matched")
    return TriageResult(relevant=relevant, score=score, reasons=reasons, borderline=borderline)


async def build_profile(session: Any) -> CompanyProfile | None:
    """Load the company profile used for triage from the database."""
    from sqlalchemy import select

    from app.db.models import Buyer, Company, Supplier

    company = (await session.execute(select(Company).limit(1))).scalar_one_or_none()
    if company is None:
        return None
    suppliers = (
        await session.execute(
            select(Supplier.name, Supplier.country).where(Supplier.company_id == company.id)
        )
    ).all()
    buyers = (
        (await session.execute(select(Buyer.country).where(Buyer.company_id == company.id)))
        .scalars()
        .all()
    )
    countries = [company.country, *[row[1] for row in suppliers], *buyers]
    return CompanyProfile(
        name=company.name,
        country=company.country,
        sector=company.sector,
        supplier_names=[row[0] for row in suppliers],
        trade_countries=[country for country in countries if country],
    )
