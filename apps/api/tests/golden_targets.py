"""The league and the rankings behind tests/golden/targets_flag_off.json.

The JSON holds a SHA-256 of each ranking's full output, captured from the
engine at commit 885dfab, before playstyle archetypes existed (2026-12-09), so
test_engine_flag_off can prove that, with
TACTICAL_FIT_ENABLED off, every club's every slot ranks exactly as before.
Every non-goalkeeper gets a fixed style vector so `style` is really scored,
not neutral. Regenerate only for an intended, approved ranking change:

    uv run python -m tests.golden_targets
"""

import hashlib
import json
from datetime import date
from pathlib import Path

from app.engines.config import CONFIG_VERSION, SLOTS
from app.engines.inputs import StyleIn
from app.engines.targets import club_targets
from tests.test_engine_needs import AS_OF, CLUBS
from tests.test_engine_targets import target_league

GOLDEN = Path(__file__).parent / "golden" / "targets_flag_off.json"


def golden_league():
    league = target_league()
    league.style = {
        p.player_id: StyleIn(
            p.group, tuple(float((p.player_id * (i + 3)) % 7 - 3) for i in range(5))
        )
        for p in league.players
        if p.group != "GK"
    }
    return league


def _default(v):
    if isinstance(v, date):
        return v.isoformat()
    raise TypeError(type(v))


def rankings() -> dict:
    league = golden_league()
    return {
        f"{club}:{slot}": club_targets(league, club, slot, AS_OF)
        for club in range(1, len(CLUBS) + 1)
        for slot in SLOTS
    }


def digest(ranking: dict) -> str:
    """SHA-256 of one ranking's canonical JSON: every candidate, score,
    component, weight, raw number, reason and note."""
    text = json.dumps(ranking, default=_default, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def digests() -> dict[str, str]:
    return {key: digest(r) for key, r in rankings().items()}


if __name__ == "__main__":
    out = {"config_version": CONFIG_VERSION, "rankings": digests()}
    GOLDEN.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(GOLDEN, CONFIG_VERSION)
