from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


@dataclass
class PhotoMeta:
    path: Path
    date_taken: Optional[datetime] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_name: Optional[str] = None      # reverse-geocoded city/region
    country: Optional[str] = None
    people: list[str] = field(default_factory=list)
    scene_tags: list[str] = field(default_factory=list)  # CLIP-derived labels
    scene_scores: dict = field(default_factory=dict)     # label → confidence float
    assigned_folder: Optional[str] = None
    is_screenshot: bool = False
    is_video: bool = False
    error: Optional[str] = None
    file_hash: Optional[str] = None          # MD5 for duplicate detection
    is_duplicate: bool = False               # True if another copy was found


@dataclass
class Event:
    name: str
    start_month: int   # 1-12
    start_day: int
    end_month: int
    end_day: int
    year: Optional[int] = None   # None = repeats every year

    def matches(self, dt: datetime) -> bool:
        if self.year and dt.year != self.year:
            return False
        md = (dt.month, dt.day)
        start = (self.start_month, self.start_day)
        end = (self.end_month, self.end_day)
        if start <= end:
            return start <= md <= end
        # wraps year boundary (e.g. Dec 28 – Jan 3)
        return md >= start or md <= end


@dataclass
class KnownPerson:
    name: str
    reference_paths: list[str] = field(default_factory=list)
    embeddings: list = field(default_factory=list)   # populated at runtime


DEFAULT_EVENTS: list[Event] = [
    Event("Christmas",      12, 20, 12, 26),
    Event("New Year",       12, 27,  1,  3),
    Event("Easter",          3, 25,  4,  5),
    Event("Thanksgiving",   11, 20, 11, 30),
    Event("Summer",          6,  1,  8, 31),
    Event("Spring",          3,  1,  5, 31),
    Event("Fall",            9,  1, 11, 30),
    Event("Winter",         12,  1,  2, 28),
    Event("Valentine's Day", 2, 12,  2, 15),
    Event("Halloween",      10, 28, 11,  1),
]
