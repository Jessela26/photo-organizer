"""
Incremental scan cache. Persists per-file analysis results keyed by
(path, mtime, size) so unchanged files are skipped on re-runs.
Data: data/scan_cache.json
"""
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

CACHE_FILE = Path(__file__).parent.parent / "data" / "scan_cache.json"


def _file_key(path: Path) -> Optional[str]:
    try:
        st = path.stat()
        return f"{path}|{st.st_mtime:.3f}|{st.st_size}"
    except Exception:
        return None


def load_cache() -> dict:
    if not CACHE_FILE.exists():
        return {}
    try:
        return json.loads(CACHE_FILE.read_text())
    except Exception:
        return {}


def save_cache(cache: dict):
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(json.dumps(cache, indent=2))


def get_cached(path: Path, cache: dict) -> Optional[dict]:
    key = _file_key(path)
    return cache.get(key) if key else None


def set_cached(path: Path, cache: dict, data: dict):
    key = _file_key(path)
    if key:
        cache[key] = data


def photo_to_cache(photo) -> dict:
    return {
        "date": photo.date_taken.isoformat() if photo.date_taken else None,
        "lat": photo.latitude,
        "lon": photo.longitude,
        "location_name": photo.location_name,
        "country": photo.country,
        "people": photo.people,
        "scene_tags": photo.scene_tags,
        "scene_scores": photo.scene_scores,
        "is_screenshot": photo.is_screenshot,
        "is_video": photo.is_video,
        "error": photo.error,
    }


def apply_cache(photo, data: dict):
    """Fill a PhotoMeta from cached data."""
    from datetime import datetime
    photo.date_taken    = datetime.fromisoformat(data["date"]) if data.get("date") else None
    photo.latitude      = data.get("lat")
    photo.longitude     = data.get("lon")
    photo.location_name = data.get("location_name")
    photo.country       = data.get("country")
    photo.people        = data.get("people", [])
    photo.scene_tags    = data.get("scene_tags", [])
    photo.scene_scores  = data.get("scene_scores", {})
    photo.is_screenshot = data.get("is_screenshot", False)
    photo.is_video      = data.get("is_video", False)
    photo.error         = data.get("error")
