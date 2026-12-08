"""The grounding validator: every number in a draft must be a supplied fact.

Pure. `validate(draft, facts)` returns every failure it finds (not just the
first), so a retry can name them all; an empty list means the draft passed.

1. Shape: list lengths, prose length, no links or markup.
2. The prose (headline, summary, strengths, concerns): numbers written as
   words and dates or seasons are failures; every number written in digits is
   extracted.
3. The prose numbers and the claims must agree one for one: each number
   written in the prose has a claim with exactly that text (and the same
   count), and each claim's quote is in the prose and contains its number.
4. Each claim must be grounded: its field is a supplied numeric fact, its text
   parses to its value, the unit and scale are allowed for that field, the
   precision is no finer than the fact's (nor more than one place coarser),
   any written sign matches, and the value is the fact's value within the
   rounding tolerance of what was written. A claim about the subject player
   must not name the style match instead, and vice versa.

Tolerance: a written number passes if it is the fact correctly rounded to the
decimals written: |written - fact| <= 0.5 x 10^-decimals (in the fact's own
unit, after scaling €m/€k and %), plus a tiny float epsilon. Integers
(ranks, counts, minutes, ages) must therefore be exact.

What it can't check: qualitative statements, and whether a number is attached
to the right words beyond its quote and the names in the facts.
"""

import re
from collections import Counter
from dataclasses import dataclass

from app.reports.schemas import ReportDraft

EPSILON = 1e-9
PROSE_MAX = 600
STRENGTHS = (1, 3)
CONCERNS = (0, 3)
CLAIMS_MAX = 40
FEEDBACK_MAX = 20  # failures named in a retry

# Units a fact may have (app.reports.facts) and the forms each may be written in.
SCALES = {"m": 1e6, "k": 1e3, "bn": 1e9}
ORDINALS = ("st", "nd", "rd", "th")


@dataclass(frozen=True)
class Failure:
    code: str  # one of app.models.REJECTION_CODES
    detail: str
    offending_text: str
    field: str | None = None
    written_text: str | None = None
    claimed_value: float | None = None
    expected_value: float | None = None

    def feedback(self) -> str:
        where = f" field {self.field}," if self.field else ""
        wrote = f' wrote "{self.written_text}",' if self.written_text else ""
        return f'- {self.code}:{where}{wrote} {self.detail} (in: "{self.offending_text}")'


# ---------- Reading numbers ----------

_NUMBER = re.compile(
    r"(?<![\w.,#€])"
    r"(?P<sign>[+\-−–])?"
    r"(?P<hash>#)?"
    r"(?P<eur>€)?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d+)"
    r"(?:\.(?P<dec>\d+))?"
    r"(?:\s?(?P<scale>bn|m|k)(?![A-Za-z]))?"
    r"(?P<suffix>%|st|nd|rd|th)?"
    r"(?![\w])"
)
_PER90 = re.compile(r"\bper[\s-]?90\b|\bp90\b", re.I)  # a unit, not a number
_MONTHS = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_DATES = re.compile(
    rf"\b(?:19|20)\d{{2}}\s?[-–/]\s?\d{{2,4}}\b"  # seasons: 2026-27, 2026/2027
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTHS}\b(?:\s+\d{{4}})?"  # 3 June (2026)
    rf"|\b{_MONTHS}\s+\d{{1,4}}\b"  # June 2026, June 3
    r"|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"  # 3/6/2026
)
_WORDS = re.compile(
    r"\b(?:zero|one(?!\s+of\b)|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty"
    r"|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|dozen|half"
    r"|quarter|twice|double|triple|second|third|fourth|fifth|sixth|seventh|eighth"
    r"|ninth|tenth)\b",
    re.I,
)
_MARKUP = re.compile(r"https?://|www\.|[<>`{}]|\*\*|\]\(")


@dataclass(frozen=True)
class Written:
    """A number as written: its text and what it means in the fact's unit."""

    text: str
    magnitude: float  # in written units, without sign or scale
    decimals: int
    sign: int  # +1, -1, or 0 if no sign was written
    has_hash: bool
    has_eur: bool
    scale: str | None
    suffix: str | None

    def key(self) -> str:
        return normalise(self.text)


def normalise(text: str) -> str:
    return re.sub(r"\s+", "", text).replace("−", "-").replace("–", "-").lower()


def _written(m: re.Match) -> Written:
    sign = {"+": 1, "-": -1, "−": -1, "–": -1}.get(m["sign"] or "", 0)
    dec = m["dec"] or ""
    return Written(
        text=m.group(0),
        magnitude=float(m["int"].replace(",", "") + ("." + dec if dec else "")),
        decimals=len(dec),
        sign=sign,
        has_hash=bool(m["hash"]),
        has_eur=bool(m["eur"]),
        scale=m["scale"],
        suffix=m["suffix"],
    )


def parse_number(text: str) -> Written | None:
    """A claim's text, which must be exactly one number."""
    m = _NUMBER.fullmatch(text.strip())
    return _written(m) if m else None


def _around(text: str, start: int, end: int, width: int = 40) -> str:
    return text[max(0, start - width) : end + width].strip()


# ---------- Units ----------


def to_fact_units(w: Written, unit: str) -> tuple[float, float] | str:
    """(value, precision step) in the fact's own unit, or why the form is wrong."""
    step = 10.0**-w.decimals
    value = w.magnitude
    ordinal = w.suffix in ORDINALS
    pct = w.suffix == "%"
    if w.has_hash and unit != "rank":
        return "only a rank may be written with #"
    if w.has_eur != (unit == "eur"):
        return "euro values, and only euro values, are written with €"
    if w.scale and unit != "eur":
        return "only euro values take m, k or bn"
    if ordinal and unit not in ("percentile", "rank"):
        return "only percentiles and ranks may be ordinals"
    if pct and unit != "fraction":
        return "only fractions (weights, value gaps) may be written as %"
    if unit == "eur" and w.scale:
        value, step = value * SCALES[w.scale], step * SCALES[w.scale]
    if pct:
        value, step = value / 100, step / 100
    return value, step


# ---------- The checks ----------


def _prose(draft: ReportDraft) -> list[tuple[str, str]]:
    parts = [("headline", draft.headline), ("summary", draft.summary)]
    parts += [(f"strengths[{i}]", s) for i, s in enumerate(draft.strengths)]
    parts += [(f"concerns[{i}]", s) for i, s in enumerate(draft.concerns)]
    return parts


def _shape(draft: ReportDraft) -> list[Failure]:
    out = []

    def bad(detail: str, text: str) -> None:
        out.append(Failure("bad_shape", detail, text[:600]))

    lo, hi = STRENGTHS
    if not lo <= len(draft.strengths) <= hi:
        bad(f"{len(draft.strengths)} strengths; {lo} to {hi} allowed", "; ".join(draft.strengths))
    lo, hi = CONCERNS
    if not lo <= len(draft.concerns) <= hi:
        bad(f"{len(draft.concerns)} concerns; {lo} to {hi} allowed", "; ".join(draft.concerns))
    if len(draft.claims) > CLAIMS_MAX:
        bad(f"{len(draft.claims)} claims; at most {CLAIMS_MAX}", "")
    for name, text in _prose(draft):
        if not text.strip():
            bad(f"{name} is empty", text)
        elif len(text) > PROSE_MAX:
            bad(f"{name} is longer than {PROSE_MAX} characters", text)
        if m := _MARKUP.search(text):
            bad(f"{name} contains a link or markup", _around(text, m.start(), m.end()))
    return out


def _prose_numbers(draft: ReportDraft) -> tuple[list[Failure], list[tuple[Written, str]]]:
    failures, numbers = [], []
    for _, text in _prose(draft):
        scan = _PER90.sub(lambda m: " " * len(m.group(0)), text)
        for m in _DATES.finditer(scan):
            failures.append(
                Failure(
                    "date_in_prose",
                    "dates and seasons are shown by the app, never written in the report",
                    _around(text, m.start(), m.end()),
                    written_text=m.group(0)[:64],
                )
            )
        scan = _DATES.sub(lambda m: " " * len(m.group(0)), scan)
        for m in _WORDS.finditer(scan):
            failures.append(
                Failure(
                    "number_in_words",
                    "write every number in digits and list it in claims",
                    _around(text, m.start(), m.end()),
                    written_text=m.group(0),
                )
            )
        for m in _NUMBER.finditer(scan):
            numbers.append((_written(m), _around(text, m.start(), m.end())))
        # Any digit the pattern couldn't read ("2x", "U21") still fails.
        rest = _NUMBER.sub(lambda m: " " * len(m.group(0)), scan)
        for m in re.finditer(r"\S*\d\S*", rest):
            failures.append(
                Failure(
                    "unclaimed_number",
                    "a number the checker can't read; write plain digits",
                    _around(text, m.start(), m.end()),
                    written_text=m.group(0)[:64],
                )
            )
    return failures, numbers


def _people(facts: dict) -> dict[str, list[str]]:
    """The people the facts name, with the ways the prose may refer to them."""
    values = facts["values"]
    people = {}
    for who, field in (("player", "player.name"), ("match", "components.style.best_match.name")):
        name = values.get(field)
        if name:
            words = [w for w in name.split() if len(w) >= 3]
            people[who] = [name] + ([words[-1]] if words else [])
    return people


def _owner(field: str) -> str | None:
    if field.startswith("components.style.best_match."):
        return "match"
    if field.startswith(("player.", "decision.", "components.", "derived.")):
        return "player"
    return None  # need.*: about the club, not a person


def _mentions(text: str, forms: list[str]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(f)}(?!\w)", text) for f in forms)


def _claim(claim, facts: dict, prose: str, people: dict[str, list[str]]) -> list[Failure]:
    values, units = facts["values"], facts["units"]
    out = []

    def fail(code: str, detail: str, expected: float | None = None) -> None:
        out.append(
            Failure(
                code,
                detail,
                claim.quote[:600],
                field=claim.field[:128],
                written_text=claim.text[:64],
                claimed_value=claim.value,
                expected_value=expected,
            )
        )

    quote = " ".join(claim.quote.split())
    if not quote or quote not in prose:
        fail("quote_not_found", "the quote isn't in the report")
    elif normalise(claim.text) not in normalise(quote):
        fail("quote_not_found", "the quote doesn't contain the number")

    if claim.field not in units:
        fail("unknown_field", "no numeric fact has this id")
        return out
    fact, spec = values[claim.field], units[claim.field]

    w = parse_number(claim.text)
    if w is None:
        fail("text_value_mismatch", "the text isn't a single number", fact)
        return out
    converted = to_fact_units(w, spec["unit"])
    if isinstance(converted, str):
        fail("wrong_scale", converted, fact)
        return out
    written, step = converted
    signed = written * (w.sign or 1)

    # With no sign written ("7% below"), the claim may state the signed value.
    stated = claim.value if w.sign else abs(claim.value)
    if abs(signed - stated) > step / 2 + EPSILON * max(1.0, abs(signed)):
        fail("text_value_mismatch", f"the text means {signed:g}, the claim says {claim.value:g}")
    fact_step = 10.0 ** -spec["places"]
    if step < fact_step - EPSILON:
        fail("too_precise", f"more decimals than the fact has ({spec['places']})", fact)
    elif spec["places"] > 0 and spec["unit"] != "eur" and step > fact_step * 10 + EPSILON:
        fail("too_coarse", f"fewer than {spec['places'] - 1} decimals", fact)
    if w.sign and fact != 0 and (w.sign > 0) != (fact > 0):
        fail("wrong_sign", f"the fact is {fact:g}", fact)
    # A sign may be written in words ("46 points below"): compare magnitudes then.
    compared = signed if w.sign else (written if fact >= 0 else -written)
    if abs(compared - fact) > step / 2 + EPSILON * max(1.0, abs(fact)):
        fail("value_mismatch", f"the fact is {fact:g}", fact)

    owner = _owner(claim.field)
    if owner in people:
        others = [who for who in people if who != owner]
        if any(_mentions(quote, people[o]) for o in others) and not _mentions(quote, people[owner]):
            fail("wrong_subject", f"this number is {people[owner][0]}'s", fact)
    return out


def validate(draft: ReportDraft, facts: dict) -> list[Failure]:
    failures = _shape(draft)
    word_failures, numbers = _prose_numbers(draft)
    failures += word_failures

    prose = " ".join(" ".join(text.split()) for _, text in _prose(draft))
    written = Counter(w.key() for w, _ in numbers)
    claimed = Counter(normalise(c.text) for c in draft.claims)
    context = {w.key(): where for w, where in numbers}
    for key, count in written.items():
        if claimed[key] < count:
            failures.append(
                Failure(
                    "unclaimed_number",
                    "a number in the report with no matching claim",
                    context[key],
                    written_text=key[:64],
                )
            )
    reported = set()
    for claim in draft.claims:
        key = normalise(claim.text)
        if written[key] < claimed[key] and key not in reported:
            reported.add(key)
            failures.append(
                Failure(
                    "claim_not_in_prose",
                    "this claim's number isn't written in the report (as often)",
                    claim.quote[:600],
                    field=claim.field[:128],
                    written_text=claim.text[:64],
                    claimed_value=claim.value,
                )
            )

    people = _people(facts)
    for claim in draft.claims:
        failures += _claim(claim, facts, prose, people)
    return failures


def feedback(failures: list[Failure]) -> str:
    """The retry message naming each failure (the facts are resent with it)."""
    lines = [f.feedback() for f in failures[:FEEDBACK_MAX]]
    more = len(failures) - FEEDBACK_MAX
    if more > 0:
        lines.append(f"- and {more} more.")
    return "these numbers failed the check against the facts:\n" + "\n".join(lines)
