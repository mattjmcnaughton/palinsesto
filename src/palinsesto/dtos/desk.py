"""Request bodies for the desk and Spotify APIs."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from palinsesto.domains.playlist_names import TEMPLATE_LIMIT, has_token
from palinsesto.domains.profile import HANDLE, SECTIONS

# A lowercase slug such as "jazz" or "reggae"; the list grows as albums are tagged.
Genre = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=80)]
ArtistMark = Literal["favourite", "blocked"]
# Play again soon, Must include and Keep all week.
Again = Literal["soon", "must", "week"]


class AlbumRef(BaseModel):
    album_id: UUID


class Pins(BaseModel):
    # The pinned albums. Leave out to keep the pins of the albums that stay.
    pinned: list[UUID] | None = Field(default=None, max_length=100)
    # From before row pins: an opener or closer is one more pinned album.
    opener: UUID | None = None
    closer: UUID | None = None

    def pins(self) -> set[UUID] | None:
        if self.pinned is None and not {"opener", "closer"} & self.model_fields_set:
            return None
        return {*(self.pinned or ()), *(x for x in (self.opener, self.closer) if x)}


class LineupInput(Pins):
    """The session's whole lineup, in order."""

    album_ids: list[UUID] = Field(max_length=100)


class FinalInput(BaseModel):
    final: bool


class OrderInput(Pins):
    """The session's whole lineup in a new order, with its pins."""

    album_ids: list[UUID] = Field(max_length=100)


# Sequencing one order is one model request; this bounds its size and cost.
MAX_SEQUENCE = 40


class SequenceInput(Pins):
    """An order to sequence: the albums as they stand, and their pins."""

    album_ids: list[UUID] = Field(min_length=2, max_length=MAX_SEQUENCE)


class RefineInput(BaseModel):
    """The owner's next message in the open session's Refine conversation."""

    message: str = Field(min_length=1, max_length=300)

    @field_validator("message")
    @classmethod
    def words(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Say what to change.")
        return value


class RulesInput(BaseModel):
    min_hours: int = Field(ge=1, le=12)
    max_hours: int = Field(ge=2, le=16)
    min_new_releases: int = Field(ge=0, le=10)
    min_first_plays: int = Field(ge=0, le=10)
    min_favourites: int = Field(ge=0, le=10)
    max_genre_share: float = Field(ge=0.1, le=1)
    no_repeat_artist: bool
    favourite_cooldown_weeks: int = Field(ge=1, le=52)
    new_release_window_days: int = Field(ge=7, le=90)


class TuneInput(BaseModel):
    guidance: str = Field(max_length=8000)
    discovery: int = Field(ge=0, le=100)
    era: int = Field(ge=0, le=100)
    variety: int = Field(ge=0, le=100)
    album_length: int = Field(ge=0, le=100)
    track_length: int = Field(ge=0, le=100)
    hours: int = Field(ge=1, le=12)
    # Tune's limits; left out, they stay as they are.
    rules: RulesInput | None = None


class PlaylistNamesInput(BaseModel):
    """Name templates for sent playlists (domains/playlist_names)."""

    session: str = Field(max_length=TEMPLATE_LIMIT)

    @field_validator("session")
    @classmethod
    def dated(cls, value: str) -> str:
        # One line; each name needs a date so every session gets its own.
        value = " ".join(value.split())
        if not has_token(value):
            raise ValueError("Use at least one date token, such as YYYY or DD.")
        return value


class PublicProfileInput(BaseModel):
    """The public profile: on or off, its address, its name and its sections."""

    on: bool
    handle: str = Field(max_length=30)
    name: str = Field(max_length=60)
    sections: list[Literal["session", "five_stars", "most_played"]] = Field(
        max_length=len(SECTIONS)
    )

    @field_validator("handle")
    @classmethod
    def address(cls, value: str) -> str:
        value = value.strip().lower()
        if value and not HANDLE.fullmatch(value):
            raise ValueError("Use 2 to 30 lowercase letters, digits or hyphens.")
        return value

    @field_validator("name")
    @classmethod
    def one_line(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("sections")
    @classmethod
    def unique(cls, value: list[str]) -> list[str]:
        return [s for s in SECTIONS if s in value]

    @model_validator(mode="after")
    def addressed(self):
        if self.on and not self.handle:
            raise ValueError("Choose an address first.")
        return self


class BriefInput(BaseModel):
    # One line; newlines and surrounding space are folded away.
    brief: str = Field(max_length=200)

    @field_validator("brief")
    @classmethod
    def one_line(cls, value: str) -> str:
        return " ".join(value.split())


class DayTune(BaseModel):
    """The Tune a day can set for itself: the sliders and target length."""

    discovery: int = Field(ge=0, le=100)
    era: int = Field(ge=0, le=100)
    variety: int = Field(ge=0, le=100)
    album_length: int = Field(ge=0, le=100)
    track_length: int = Field(ge=0, le=100)
    hours: int = Field(ge=1, le=12)


class DayTuneInput(BaseModel):
    # None goes back to the Workspace's Tune.
    tune: DayTune | None


class UpcomingInput(BriefInput):
    """An upcoming session's brief, its Tune, or both: only the fields sent
    change. A None Tune goes back to the Workspace's."""

    brief: str = Field(default="", max_length=200)
    tune: DayTune | None = None

    def plan(self) -> dict:
        return {
            k: v for k, v in self.model_dump().items() if k in self.model_fields_set
        }


class SkipInput(BaseModel):
    # None brings back every album skipped this session.
    album_id: UUID | None = None


class FeatureRef(BaseModel):
    title: str = Field(min_length=1, max_length=80)


class MoveInput(BaseModel):
    album_id: UUID
    to: int = Field(ge=0)


class EntryInput(BaseModel):
    stars: int | None = Field(default=None, ge=1, le=5)
    # The owner didn't get to it: it goes back to Up next.
    missed: bool = False
    # Clear the stars or Missed.
    clear_rating: bool = False
    note: str | None = Field(default=None, max_length=2000)


class MarkInput(BaseModel):
    # None clears the mark.
    mark: ArtistMark | None


class AgainInput(BaseModel):
    # None clears Play again soon, Must include or Keep all week.
    again: Again | None


class FindAlbumInput(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    artist: str | None = Field(default=None, max_length=300)


class AddAlbumInput(BaseModel):
    """An album from Find: its MusicBrainz release group or else its Spotify
    album, and the mark to give it once it is in the Library."""

    musicbrainz_id: UUID | None = None
    spotify_ref: str | None = Field(
        default=None, pattern=r"^spotify:album:[0-9A-Za-z]{22}$"
    )
    again: Again | None = None

    @model_validator(mode="after")
    def one_album(self):
        if (self.musicbrainz_id is None) == (self.spotify_ref is None):
            raise ValueError("Give exactly one of musicbrainz_id or spotify_ref.")
        return self


class AlbumInput(BaseModel):
    note: str | None = Field(default=None, max_length=4000)
    genre: Genre | None = None


class KickInput(BaseModel):
    # How long the album stays kicked out; None is for good.
    weeks: int | None = Field(default=None, ge=1, le=104)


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
    # New session only: when to finalize and send that day's session, if at all.
    send_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
