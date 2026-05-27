"""
Assigns each photo to a destination folder based on:
  1. Named event match (date range)
  2. Named-person birthday/event match
  3. Location match (GPS country/city)
  4. Season fallback
  5. Scene/context category
  6. Undated catch-all
"""
import re
import shutil
from pathlib import Path
from datetime import datetime
from typing import Optional

from src.models import PhotoMeta, Event


def _sanitize(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def _year_str(dt: Optional[datetime]) -> str:
    return str(dt.year) if dt else "Unknown Year"


def _with_year(name: str, year: str, year_prefix: bool) -> str:
    """Combine a name with a year, placing year first or last."""
    if year_prefix:
        return f"{year} - {name}"
    return f"{name} {year}"


def assign_folder(
    photo: PhotoMeta,
    events: list[Event],
    use_location: bool = True,
    included_locations: Optional[set[str]] = None,
    use_people: bool = True,
    use_video_with_photos: bool = False,
    year_prefix: bool = True,
    sub_events: bool = False,
) -> str:
    """
    use_location          – master toggle; when False location is never used.
    included_locations    – if provided, only these location_name values are used.
    use_people            – when False, recognised names are not used in folder names.
    use_video_with_photos – when False, videos go to a dedicated "Videos" folder.
    year_prefix           – when True, year comes first: "2024 - Christmas" vs "Christmas 2024".
    sub_events            – when True, multi-day events get a date sub-folder: "2024 - Christmas/Dec 24".
    """
    # 0a. Videos — separate folder unless user chose to mix with photos
    if photo.is_video:
        if not use_video_with_photos:
            return "Videos"
        # With-photos mode: fall through to normal date/event assignment below

    # 0b. Screenshots always go to their own folder (not applied to videos)
    elif photo.is_screenshot:
        return "Screenshots"

    dt = photo.date_taken
    year = _year_str(dt)

    # Resolve whether this photo's location is active
    loc = photo.location_name
    location_active = (
        use_location
        and loc is not None
        and (included_locations is None or loc in included_locations)
    )

    # 1. Named event (date-range rules defined by user)
    if dt:
        for event in events:
            if event.matches(dt):
                event_year = str(event.year or dt.year)
                base = _with_year(event.name, event_year, year_prefix)
                if location_active:
                    base += f" - {loc}"
                base = _sanitize(base)
                # Sub-events: add a date sub-folder for events spanning > 1 day
                if sub_events:
                    span_days = abs(
                        (event.end_month - event.start_month) * 30
                        + (event.end_day - event.start_day)
                    )
                    if span_days > 1:
                        base = f"{base}/{dt.strftime('%b %d')}"
                return base

    # 2. Location-only bucket (GPS available, no event match)
    if location_active:
        if dt:
            return _sanitize(_with_year(loc, year, year_prefix))
        return _sanitize(loc)

    # 3. Scene context categories
    if photo.scene_tags:
        tag = photo.scene_tags[0]
        return _sanitize(_with_year(tag, year, year_prefix) if dt else tag)

    # 4. People bucket (faces recognised but no other signal)
    if use_people and photo.people:
        names = " & ".join(sorted(photo.people))
        return _sanitize(_with_year(names, year, year_prefix) if dt else names)

    # 5. Year-only fallback
    if dt:
        return _sanitize(year)

    return "Unsorted"


def compute_destination(photo: PhotoMeta, dest_root: Path) -> Path:
    folder = assign_folder(photo, [])   # placeholder; real call goes through Analyzer
    return dest_root / folder / photo.path.name


def move_photo(src: Path, dest: Path) -> bool:
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        # avoid collisions
        if dest.exists():
            stem, suffix = dest.stem, dest.suffix
            i = 1
            while dest.exists():
                dest = dest.parent / f"{stem}_{i}{suffix}"
                i += 1
        shutil.move(str(src), str(dest))
        return True
    except Exception:
        return False
