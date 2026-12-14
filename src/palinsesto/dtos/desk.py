"""Request bodies for the desk and Spotify APIs."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from palinsesto.domains.playlist_names import TEMPLATE_LIMIT, has_token

# A lowercase slug such as "jazz" or "reggae"; the list grows as albums are tagged.
Genre = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=80)]
Verdict = Literal["heavy", "keep", "neutral", "pulled"]


class AlbumRef(BaseModel):
    album_id: UUID


class DailyMixInput(BaseModel):
    album_ids: list[UUID] = Field(max_length=100)
    # The pinned opener and closer. Leave both out to keep the stored pins.
    opener: UUID | None = None
    closer: UUID | None = None

    def slots(self) -> dict | None:
        if not {"opener", "closer"} & self.model_fields_set:
            return None
        return {"opener": self.opener, "closer": self.closer}


class OrderInput(BaseModel):
    """The open week's whole log in a new air order, with its pins."""

    album_ids: list[UUID] = Field(max_length=100)
    opener: UUID | None = None
    closer: UUID | None = None


# Sequencing one order is one model request; this bounds its size and cost.
MAX_SEQUENCE = 40


class SequenceInput(BaseModel):
    """An air order to sequence: the albums as they stand, and their pins."""

    album_ids: list[UUID] = Field(min_length=2, max_length=MAX_SEQUENCE)
    opener: UUID | None = None
    closer: UUID | None = None
    # True for the open week's log, whose Features stay together.
    log: bool = False


class RefineTurn(BaseModel):
    role: Literal["owner", "producer"]
    text: str = Field(max_length=1500)


class RefineInput(BaseModel):
    """One turn of Refine: the lineup as it stands now, its pins, the earlier
    turns and the owner's new message."""

    album_ids: list[UUID] = Field(min_length=1, max_length=MAX_SEQUENCE)
    opener: UUID | None = None
    closer: UUID | None = None
    history: list[RefineTurn] = Field(default_factory=list, max_length=40)
    message: str = Field(min_length=1, max_length=300)

    @field_validator("message")
    @classmethod
    def words(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Say what to change.")
        return value


class MixSettingsInput(BaseModel):
    guidance: str = Field(max_length=8000)
    discovery: int = Field(ge=0, le=100)
    era: int = Field(ge=0, le=100)
    variety: int = Field(ge=0, le=100)
    album_length: int = Field(ge=0, le=100)
    track_length: int = Field(ge=0, le=100)
    hours: int = Field(ge=1, le=12)


class PlaylistNamesInput(BaseModel):
    """Name templates for sent playlists (domains/playlist_names)."""

    weekly: str = Field(max_length=TEMPLATE_LIMIT)
    daily: str = Field(max_length=TEMPLATE_LIMIT)

    @field_validator("weekly", "daily")
    @classmethod
    def dated(cls, value: str) -> str:
        # One line; each name needs a date so every week and day gets its own.
        value = " ".join(value.split())
        if not has_token(value):
            raise ValueError("Use at least one date token, such as YYYY or DD.")
        return value


class BriefInput(BaseModel):
    # One line; newlines and surrounding space are folded away.
    brief: str = Field(max_length=200)

    @field_validator("brief")
    @classmethod
    def one_line(cls, value: str) -> str:
        return " ".join(value.split())


class SkipInput(BaseModel):
    # None brings back every album skipped this week.
    album_id: UUID | None = None


class FeatureRef(BaseModel):
    title: str = Field(min_length=1, max_length=80)


class MoveInput(BaseModel):
    album_id: UUID
    to: int = Field(ge=0)


class EntryInput(BaseModel):
    verdict: Verdict | None = None
    note: str | None = Field(default=None, max_length=2000)
    clear_verdict: bool = False


class AlbumInput(BaseModel):
    note: str | None = Field(default=None, max_length=4000)
    genre: Genre | None = None


class KickInput(BaseModel):
    # How long the album stays out of the crate; None is for good.
    weeks: int | None = Field(default=None, ge=1, le=104)


class PolicyInput(BaseModel):
    min_hours: int = Field(ge=1, le=12)
    max_hours: int = Field(ge=2, le=16)
    min_currents: int = Field(ge=0, le=10)
    min_first_plays: int = Field(ge=0, le=10)
    min_gold: int = Field(ge=0, le=10)
    max_genre_share: float = Field(ge=0.1, le=1)
    no_repeat_artist: bool
    gold_cooldown_weeks: int = Field(ge=1, le=52)
    current_window_days: int = Field(ge=7, le=90)


class CredentialsInput(BaseModel):
    client_id: str = Field(pattern=r"^[0-9a-fA-F]{32}$")
    client_secret: str = Field(pattern=r"^[0-9a-fA-F]{32}$")


class SearchInput(BaseModel):
    q: str = Field(min_length=1, max_length=200)


class ImportInput(BaseModel):
    ref: str = Field(pattern=r"^spotify:album:[0-9A-Za-z]{22}$")
    add: bool = True


class ScheduleInput(BaseModel):
    """A schedule's days (Monday 0 to Sunday 6) and local time, on or off."""

    enabled: bool
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(max_length=7)
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
