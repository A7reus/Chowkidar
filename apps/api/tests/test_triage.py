from __future__ import annotations

from typing import Any

import pytest
from app.agents.mock import map_mock
from app.agents.triage import CompanyProfile, triage_rules

PROFILE = CompanyProfile(
    name="Padma Apparel Ltd.",
    country="Bangladesh",
    sector="Ready-made garments",
    supplier_names=["Sunrise Cotton Growers", "SinoFab Chemicals", "Dhaka Knit Composite"],
    trade_countries=["Bangladesh", "China", "India", "Germany", "United States"],
)


def _signal(title: str, summary: str = "", **extra: Any) -> dict[str, Any]:
    return {
        "id": "00000000-0000-0000-0000-000000000001",
        "external_id": "x",
        "title": title,
        "summary": summary,
        "raw_text": summary,
        "signal_type": "regulatory",
        **extra,
    }


# Titles taken from live US Federal Register ingestion on the hosted pilot.
OFF_PROFILE_TITLES = [
    "Schedules of Controlled Substances: Temporary Placement of MGM-15 and MGM-16 in Schedule I",
    "Cut Flowers Regulations; Removal of Chrysanthemum White Rust-Related Provisions",
    "Addressing Remote Access to Advanced Semiconductors",
    "Revisions to Syria's Country Group Status Under the Export Administration Regulations",
    "Cuba Sanctions Regulations",
    "Publication of Venezuela Sanctions Regulations Web General Licenses 46C, 47A, 48B",
    "Significant New Use Rules on Certain Chemical Substances (26-1)",
]

ON_PROFILE_TITLES = [
    "DHS expands UFLPA Entity List to 187 entities, including cotton and apparel",
    "Fire reported at a Gazipur garment factory",
    "Bangladesh Bank tightens export-proceeds reporting",
    "EU CSDDD transposition deadline: due diligence now in scope",
    "Chattogram port workers announce 48-hour strike",
    "CBP requests batch-level chemical traceability for dye inputs",
]


@pytest.mark.parametrize("title", OFF_PROFILE_TITLES)
def test_off_profile_federal_register_documents_are_set_aside(title: str) -> None:
    result = triage_rules(_signal(title), PROFILE)
    assert result.relevant is False, (title, result.reasons)
    assert result.reasons


@pytest.mark.parametrize("title", ON_PROFILE_TITLES)
def test_company_relevant_signals_pass(title: str) -> None:
    result = triage_rules(_signal(title), PROFILE)
    assert result.relevant is True, (title, result.reasons)


def test_supplier_link_makes_a_signal_relevant() -> None:
    result = triage_rules(
        _signal("Generic notice", supplier_id="abc", supplier_name="SinoFab Chemicals"),
        PROFILE,
    )
    assert result.relevant is True
    assert any("SinoFab" in reason for reason in result.reasons)


def test_named_supplier_in_text_makes_a_signal_relevant() -> None:
    result = triage_rules(
        _signal("Ownership update", "Sunrise Cotton Growers was acquired."), PROFILE
    )
    assert result.relevant is True


def test_sanctions_programme_counts_when_company_trades_there() -> None:
    profile = CompanyProfile(
        name="X", country="Bangladesh", sector="RMG", trade_countries=["Bangladesh", "Iran"]
    )
    result = triage_rules(_signal("Iran sanctions update for textile importers"), profile)
    assert not any("outside the company's trade countries" in r for r in result.reasons)


def test_borderline_signal_is_flagged_for_model_review() -> None:
    result = triage_rules(
        _signal("Heightened Requirements for Foreign Importers of Record"), PROFILE
    )
    assert result.borderline is True


def test_metadata_is_serialisable_and_rounded() -> None:
    metadata = triage_rules(_signal("Cuba Sanctions Regulations"), PROFILE).as_metadata()
    assert set(metadata) == {"relevant", "score", "reasons", "method", "borderline"}
    assert metadata["method"] == "rules"


def test_unclassified_risks_are_named_after_their_source() -> None:
    signal = _signal("Additions to the Entity List", "BIS adds entities to the Entity List.")
    signal.update({"source_name": "US Federal Register", "url": "https://example.gov/x"})
    obligation = {
        "title": "Review potential obligation: Additions to the Entity List",
        "description": "d",
        "citation_quote": "BIS adds entities to the Entity List.",
        "citation_url": "https://example.gov/x",
    }
    risk = map_mock(signal, obligation)
    assert risk.title == "Review applicability: Additions to the Entity List"


def test_fallback_title_is_truncated() -> None:
    long_title = "Regulation " + "word " * 60
    signal = _signal(long_title, "Some text here for the quote.")
    signal.update({"source_name": "S", "url": "https://example.gov/x"})
    risk = map_mock(signal, {"title": "t", "description": "d", "citation_quote": "Some text"})
    assert len(risk.title) <= len("Review applicability: ") + 110
    assert risk.title.endswith("…")


def test_gdelt_query_text_does_not_count_as_relevance() -> None:
    signal = _signal(
        "Taylor Swift announces new tour dates",
        "example.com · United States · English",
        raw_text=(
            "Taylor Swift announces new tour dates. Reported by example.com (United States). "
            'Retrieved from GDELT DOC 2.0 for the query: "forced labour" OR "supply chain".'
        ),
        signal_type="news",
    )
    result = triage_rules(signal, PROFILE)
    assert not result.relevant
    assert not any("forced labour" in reason for reason in result.reasons)


@pytest.mark.parametrize(
    ("title", "off_profile"),
    [
        ("Schedules of controlled substances: placement of a drug in schedule I", True),
        ("Placement in Schedule IV of the Controlled Substances Act", True),
        ("Customs rate schedule includes new apparel tariff lines", False),
        ("Harmonized tariff schedule implementation for textiles", False),
    ],
)
def test_short_schedule_terms_match_whole_words(title: str, off_profile: bool) -> None:
    result = triage_rules(_signal(title), PROFILE)
    assert any("off-profile" in reason or "schedule" in reason for reason in result.reasons) == off_profile
