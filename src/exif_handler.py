import re
from datetime import datetime
from pathlib import Path
from typing import Optional
from PIL import Image
from PIL.ExifTags import TAGS, GPSTAGS

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

_SCREENSHOT_RE = re.compile(
    r'screenshot|screen[\s_\-]?shot|screencap|screen[\s_\-]?capture',
    re.IGNORECASE,
)


SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".tiff", ".tif", ".webp", ".bmp"}
VIDEO_EXTENSIONS     = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv", ".3gp", ".flv", ".webm",
                        ".ts", ".mts", ".m2ts"}


def _get_exif_data(img: Image.Image) -> dict:
    try:
        raw = img._getexif()
        if not raw:
            return {}
        return {TAGS.get(k, k): v for k, v in raw.items()}
    except Exception:
        return {}


def _parse_gps(gps_info: dict) -> tuple[Optional[float], Optional[float]]:
    def to_deg(value, ref):
        d, m, s = value
        deg = float(d) + float(m) / 60 + float(s) / 3600
        if ref in ("S", "W"):
            deg = -deg
        return deg

    try:
        gps = {GPSTAGS.get(k, k): v for k, v in gps_info.items()}
        lat = to_deg(gps["GPSLatitude"], gps["GPSLatitudeRef"])
        lon = to_deg(gps["GPSLongitude"], gps["GPSLongitudeRef"])
        return lat, lon
    except Exception:
        return None, None


def _parse_date(exif: dict) -> Optional[datetime]:
    for tag in ("DateTimeOriginal", "DateTimeDigitized", "DateTime"):
        raw = exif.get(tag)
        if raw:
            try:
                return datetime.strptime(raw, "%Y:%m:%d %H:%M:%S")
            except ValueError:
                pass
    return None


def _filesystem_date(path: Path) -> Optional[datetime]:
    """Return the earliest reliable timestamp for the file."""
    try:
        stat = path.stat()
        # st_birthtime = true creation time on Windows/macOS; fall back to mtime on Linux
        birth = getattr(stat, 'st_birthtime', None)
        ts = min(birth, stat.st_mtime) if birth is not None else stat.st_mtime
        return datetime.fromtimestamp(ts)
    except Exception:
        return None


def read_photo_meta(path: Path) -> tuple[Optional[datetime], Optional[float], Optional[float]]:
    """Returns (date_taken, latitude, longitude). Any may be None.
    date_taken falls back to the file's filesystem timestamp when EXIF is absent.
    """
    try:
        with Image.open(path) as img:
            exif = _get_exif_data(img)
            date = _parse_date(exif)
            lat, lon = None, None
            gps_raw = exif.get("GPSInfo")
            if gps_raw:
                lat, lon = _parse_gps(gps_raw)
    except Exception:
        date, lat, lon = None, None, None

    # Fall back to filesystem date so photos always get at least a year bucket
    if date is None:
        date = _filesystem_date(path)

    return date, lat, lon


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTENSIONS


def is_screenshot(path: Path) -> bool:
    """Return True if the file looks like a screenshot.

    Covers:
    - Android/Windows/macOS: filename contains 'screenshot', 'screen shot', etc.
    - iOS: .png files with no camera Make/Model in EXIF (iOS saves screenshots
      as plain PNGs with no device/lens metadata).
    """
    if _SCREENSHOT_RE.search(path.stem):
        return True
    if path.suffix.lower() == '.png':
        try:
            with Image.open(path) as img:
                exif = _get_exif_data(img)
                if not exif.get('Make') and not exif.get('Model'):
                    return True
        except Exception:
            pass
    return False


def scan_folder(folder: Path) -> list[Path]:
    all_ext = SUPPORTED_EXTENSIONS | VIDEO_EXTENSIONS
    return [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in all_ext]
