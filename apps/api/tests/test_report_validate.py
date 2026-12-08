"""The grounding validator against deliberately wrong reports.

The facts are hand-made in the shape app.reports.facts builds: Diogo Dalot,
ranked #1 of 49 for Bournemouth's right-back need, with Adrien Truffert as his
closest style match. GOOD is a report whose every number is a fact; each test
breaks it in one way and checks the failure is caught and named.
"""

import re

import pytest

from app.models import REJECTION_CODES
from app.reports.schemas import ReportDraft
from app.reports.validate import feedback, validate

U = {
    "player.age": ("years", 0),
    "player.minutes": ("minutes", 0),
    "need.rank": ("rank", 0),
    "need.score": ("score", 2),
    "decision.rank": ("rank", 0),
    "decision.candidates_total": ("count", 0),
    "decision.score": ("score", 2),
    "components.performance.score": ("score", 2),
    "components.performance.weight": ("fraction", 2),
    "components.performance.candidate_percentile": ("percentile", 1),
    "components.performance.incumbent_level": ("percentile", 1),
    "components.performance.metrics.xa.per90": ("per90", 2),
    "components.style.best_match.similarity": ("similarity", 1),
    "components.value_gap.predicted_value_eur": ("eur", 0),
    "components.value_gap.current_value_eur": ("eur", 0),
    "derived.performance_gap": ("percentile_points", 1),
    "derived.value_gap_pct": ("fraction", 2),
}
FACTS = {
    "v": 1,
    "values": {
        "player.name": "Diogo Dalot",
        "player.club": "Manchester United",
        "player.age": 27,
        "player.minutes": 1260,
        "need.club": "Bournemouth",
        "need.position": "Right-back",
        "need.rank": 2,
        "need.severity": "high",
        "need.score": 0.61,
        "decision.rank": 1,
        "decision.candidates_total": 49,
        "decision.score": 0.89,
        "components.performance.score": 0.96,
        "components.performance.weight": 0.3,
        "components.performance.candidate_percentile": 63.0,
        "components.performance.incumbent_level": 18.0,
        "components.performance.metrics.xa.per90": 0.21,
        "components.style.best_match.name": "Adrien Truffert",
        "components.style.best_match.similarity": 95.2,
        "components.value_gap.predicted_value_eur": 28_000_000,
        "components.value_gap.current_value_eur": 30_000_000,
        "derived.performance_gap": 45.0,
        "derived.value_gap_pct": -0.07,
    },
    "units": {k: {"unit": u, "places": p} for k, (u, p) in U.items()},
}


def claim(field, text, value, quote):
    return {"field": field, "text": text, "value": value, "quote": quote}


GOOD = {
    "headline": "Diogo Dalot ranks #1 of 49 for Bournemouth's right-back need.",
    "summary": (
        "He scores 0.89 overall. His performance sits in the 63rd percentile, against "
        "18.0 for Bournemouth's right-backs, a gap of +45.0 points. His style is closest "
        "to Adrien Truffert, at 95.2 similarity."
    ),
    "strengths": [
        "Performance carries a 30% weight and he scores 0.96 on it, with 0.21 xA per 90."
    ],
    "concerns": ["The model values him at €28.0m against €30.0m, 7% below his market value."],
    "claims": [
        claim("decision.rank", "#1", 1, "Diogo Dalot ranks #1 of 49"),
        claim("decision.candidates_total", "49", 49, "ranks #1 of 49"),
        claim("decision.score", "0.89", 0.89, "He scores 0.89 overall"),
        claim(
            "components.performance.candidate_percentile",
            "63rd",
            63,
            "His performance sits in the 63rd percentile",
        ),
        claim("components.performance.incumbent_level", "18.0", 18.0, "against 18.0 for"),
        claim("derived.performance_gap", "+45.0", 45.0, "a gap of +45.0 points"),
        claim(
            "components.style.best_match.similarity",
            "95.2",
            95.2,
            "closest to Adrien Truffert, at 95.2 similarity",
        ),
        claim("components.performance.weight", "30%", 0.3, "carries a 30% weight"),
        claim("components.performance.score", "0.96", 0.96, "he scores 0.96 on it"),
        claim("components.performance.metrics.xa.per90", "0.21", 0.21, "with 0.21 xA per 90"),
        claim("components.value_gap.predicted_value_eur", "€28.0m", 28e6, "values him at €28.0m"),
        claim("components.value_gap.current_value_eur", "€30.0m", 30e6, "against €30.0m"),
        claim("derived.value_gap_pct", "7%", -0.07, "€30.0m, 7% below"),
    ],
}


def draft(**changes) -> ReportDraft:
    return ReportDraft.model_validate({**GOOD, **changes})


def with_claims(*extra, replace: dict | None = None, **changes) -> ReportDraft:
    claims = [replace.get(c["field"], c) if replace else c for c in GOOD["claims"]]
    return draft(claims=claims + list(extra), **changes)


def codes(d: ReportDraft) -> list[str]:
    return sorted(f.code for f in validate(d, FACTS))


def test_a_grounded_report_passes():
    assert validate(draft(), FACTS) == []


def test_correctly_rounded_numbers_pass_and_per_90_is_not_a_number():
    d = with_claims(
        summary=GOOD["summary"].replace("0.89 overall", "0.9 overall"),
        replace={"decision.score": claim("decision.score", "0.9", 0.9, "He scores 0.9 overall")},
    )
    assert validate(d, FACTS) == []


# ---------- The four required cases ----------


def test_an_invented_statistic_is_rejected():
    """A goal count the facts don't have: claimed against a field that doesn't
    exist, and (separately) written without any claim."""
    summary = GOOD["summary"] + " He has scored 12 goals."
    claimed = with_claims(
        claim("player.goals", "12", 12, "He has scored 12 goals"), summary=summary
    )
    [f] = validate(claimed, FACTS)
    assert (f.code, f.field, f.written_text) == ("unknown_field", "player.goals", "12")

    unclaimed = draft(summary=summary)
    [f] = validate(unclaimed, FACTS)
    assert f.code == "unclaimed_number" and "12 goals" in f.offending_text


def test_a_percentile_off_by_more_than_the_tolerance_is_rejected():
    d = with_claims(
        summary=GOOD["summary"].replace("63rd", "65th"),
        replace={
            "components.performance.candidate_percentile": claim(
                "components.performance.candidate_percentile",
                "65th",
                65,
                "His performance sits in the 65th percentile",
            )
        },
    )
    [f] = validate(d, FACTS)
    assert f.code == "value_mismatch"
    assert (f.written_text, f.claimed_value, f.expected_value) == ("65th", 65, 63.0)


def test_rounding_tolerance_is_what_was_written():
    """0.89 may be written 0.9 (one decimal) but not 0.88, nor 1 (too coarse),
    nor 0.893 (finer than the fact)."""

    def score(text, value):
        return with_claims(
            summary=GOOD["summary"].replace("0.89 overall", f"{text} overall"),
            replace={
                "decision.score": claim("decision.score", text, value, f"He scores {text} overall")
            },
        )

    assert codes(score("0.9", 0.9)) == []
    assert codes(score("0.88", 0.88)) == ["value_mismatch"]
    assert codes(score("1", 1)) == ["too_coarse"]
    assert "too_precise" in codes(score("0.893", 0.893))


def test_a_correct_number_attached_to_the_wrong_player_is_rejected():
    """63rd is Dalot's percentile; the report gives it to Truffert, the match."""
    summary = GOOD["summary"] + " Adrien Truffert sits in the 63rd percentile too."
    d = with_claims(
        claim(
            "components.performance.candidate_percentile",
            "63rd",
            63,
            "Adrien Truffert sits in the 63rd percentile",
        ),
        summary=summary,
    )
    [f] = validate(d, FACTS)
    assert (f.code, f.field) == ("wrong_subject", "components.performance.candidate_percentile")
    assert "Diogo Dalot's" in f.detail

    # And the other way: the match's similarity given to Dalot.
    summary = GOOD["summary"] + " Dalot has 95.2 similarity to himself."
    d = with_claims(
        claim(
            "components.style.best_match.similarity",
            "95.2",
            95.2,
            "Dalot has 95.2 similarity",
        ),
        summary=summary,
    )
    assert codes(d) == ["wrong_subject"]


def test_a_number_written_as_a_word_is_rejected():
    d = draft(concerns=[*GOOD["concerns"], "He has started three of the last five games."])
    failures = validate(d, FACTS)
    assert [f.code for f in failures] == ["number_in_words", "number_in_words"]
    assert [f.written_text for f in failures] == ["three", "five"]
    assert codes(draft(strengths=[*GOOD["strengths"], "One of the best on the list."])) == []


# ---------- The other rules ----------


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        # A date or a season.
        ({"concerns": [*GOOD["concerns"], "Valued in June 2026."]}, ["date_in_prose"]),
        ({"concerns": [*GOOD["concerns"], "Strong in 2025-26."]}, ["date_in_prose"]),
        # A number the checker can't read must not slip through.
        ({"concerns": [*GOOD["concerns"], "He is 2x better."]}, ["unclaimed_number"]),
        # Links or markup.
        ({"concerns": [*GOOD["concerns"], "See https://example.com"]}, ["bad_shape"]),
    ],
)
def test_prose_rules(change, expected):
    assert codes(draft(**change)) == expected


def test_a_report_needs_at_least_one_strength():
    assert "bad_shape" in codes(draft(strengths=[]))


def test_claims_must_match_the_prose_one_for_one():
    extra = claim("player.age", "27", 27, "He is 27")
    assert codes(with_claims(extra)) == ["claim_not_in_prose", "quote_not_found"]
    # The same number written twice needs two claims.
    twice = draft(concerns=[*GOOD["concerns"], "Ranked #1 again."])
    assert codes(twice) == ["unclaimed_number"]


def test_units_scales_signs_and_text_are_checked():
    def one(field, text, value, quote, summary_add):
        return with_claims(
            claim(field, text, value, quote), summary=GOOD["summary"] + " " + summary_add
        )

    pct = "components.performance.candidate_percentile"
    assert codes(one(pct, "63%", 63, "a 63% share", "That is a 63% share.")) == ["wrong_scale"]
    assert codes(
        one(
            "derived.performance_gap",
            "-45.0",
            -45.0,
            "a gap of -45.0 points",
            "Or a gap of -45.0 points.",
        )
    ) == ["value_mismatch", "wrong_sign"]
    assert codes(
        one(
            "components.value_gap.current_value_eur",
            "€30.0m",
            30,
            "worth €30.0m now",
            "He is worth €30.0m now.",
        )
    ) == ["text_value_mismatch"]


def test_every_failure_is_collected_and_named_for_the_retry():
    d = with_claims(
        claim("player.goals", "12", 12, "scored 12 goals"),
        summary=GOOD["summary"] + " He scored 12 goals in three games.",
    )
    failures = validate(d, FACTS)
    assert sorted(f.code for f in failures) == ["number_in_words", "unknown_field"]
    text = feedback(failures)
    assert 'unknown_field: field player.goals, wrote "12"' in text
    assert 'number_in_words: wrote "three"' in text


def test_every_code_the_validator_uses_is_allowed_by_the_database():
    from pathlib import Path

    import app.reports.validate as v

    source = Path(v.__file__).read_text(encoding="utf-8")
    used = set(re.findall(r'(?:Failure\(|fail\()\s*"([a-z_]+)"', source))
    assert used and used <= set(REJECTION_CODES)
