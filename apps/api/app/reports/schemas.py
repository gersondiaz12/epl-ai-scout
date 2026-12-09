"""The typed output Claude must return (structured outputs) and the report API.

Every field is required (structured outputs cap optional fields), there's no
free-form "reasoning" field (it can trigger a reasoning_extraction refusal),
and lengths are checked by the validator, not the schema (the API doesn't
enforce minLength/maxItems).
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 2  # 2: claim values are in the fact's own unit


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str = Field(description="The id of the fact this number comes from, exactly as given.")
    text: str = Field(description='The number exactly as written in the report, e.g. "63rd".')
    value: float = Field(
        description="The value this number states, in the fact's own unit: 28000000 for "
        '"€28.0m", 0.3 for "30%", 63 for "63rd", -4.5 for "-4.5".'
    )
    quote: str = Field(description="The short phrase of the report containing the number.")


class ReportDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headline: str = Field(description="One sentence.")
    summary: str = Field(description="Two to four sentences.")
    strengths: list[str] = Field(description="One to three short points.")
    concerns: list[str] = Field(description="Zero to three short points.")
    claims: list[Claim] = Field(description="Every number written anywhere in the report.")


# ---------- API ----------


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    player_id: int = Field(gt=0)
    club_slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    slot: str = Field(min_length=2, max_length=2)


class ReportOut(BaseModel):
    """A report answer. Only "ready" carries a report, and only a report whose
    every number passed the grounding validator (app.reports.validate).

    Without one, the lookup reports the stored state of the latest generation
    for this key: "generating" (a call is running), "retrying" (the first
    draft failed and the second is being written), "unavailable" (the last
    generation ended without a passed draft; `reason` is its stored
    validation status) or "none". No draft is ever returned in those states.
    """

    status: Literal["ready", "generating", "retrying", "unavailable", "none"]
    validated: bool
    reason: str | None = None  # why it's unavailable
    attempt_number: int | None = None  # the latest stored attempt (1 or 2), when not ready
    attempted_at: datetime | None = None  # when that attempt was stored
    cached: bool = False
    report: ReportDraft | None = None
    facts: dict | None = None  # exactly what Claude saw
    facts_hash: str | None = None
    attempt_id: int | None = None
    model_requested: str | None = None
    model_served: str | None = None
    prompt_version: str | None = None
    schema_version: int | None = None
    config_version: str | None = None
    as_of: date | None = None
    generated_at: datetime | None = None


class Subject(BaseModel):
    """Who and what a stored report or generation is about."""

    player_id: int
    player_name: str
    club_slug: str
    club_name: str
    slot: str
    need_label: str  # e.g. "Right-back"


class StoredReportOut(ReportOut):
    """One of the signed-in scout's own validated reports, as stored."""

    report_id: int
    subject: Subject


class ReportHistoryItem(BaseModel):
    """One generation the signed-in scout started: its attempts (one or two)
    and the stored validation status of the last one. `report_id` is set only
    when that status is "passed"; nothing from a draft is ever included."""

    generation_id: str
    subject: Subject
    started_at: datetime
    finished_at: datetime
    attempts: int
    validation_status: str
    report_id: int | None
    as_of: date  # the ranking date the generation used


class ReportHistory(BaseModel):
    items: list[ReportHistoryItem]
    total: int  # generations by this scout; items holds the newest `limit`
    limit: int


class SavedReport(BaseModel):
    """The newest validated report this scout generated for one player and need."""

    report_id: int
    subject: Subject
    as_of: date
    generated_at: datetime


class SavedReports(BaseModel):
    items: list[SavedReport]
