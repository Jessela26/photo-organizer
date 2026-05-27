"""
Disk-based thumbnail cache. Thumbnails are stored as small JPEG files in
data/thumb_cache/, named by a hash of the source path + mtime + size.
"""
import hashlib
from pathlib import Path
from typing import Optional

CACHE_DIR = Path(__file__).parent.parent / "data" / "thumb_cache"
THUMB_SIZE = (200, 200)


def _cache_key(path: Path) -> str:
    try:
        st = path.stat()
        raw = f"{path}|{st.st_mtime}|{st.st_size}"
    except Exception:
        raw = str(path)
    return hashlib.md5(raw.encode()).hexdigest()


def get_cached_thumb(path: Path) -> Optional[Path]:
    """Return the cached thumbnail path if it exists and is current."""
    key = _cache_key(path)
    cached = CACHE_DIR / f"{key}.jpg"
    return cached if cached.exists() else None


def save_thumb(path: Path, pil_image) -> Path:
    """Save a PIL image as a cached thumbnail and return its path."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = _cache_key(path)
    cached = CACHE_DIR / f"{key}.jpg"
    try:
        thumb = pil_image.copy()
        thumb.thumbnail(THUMB_SIZE)
        thumb.save(cached, "JPEG", quality=70)
    except Exception:
        pass
    return cached


def load_thumb(path: Path):
    """Load a PIL image from cache, generating and caching it if missing."""
    from PIL import Image, ImageOps
    cached = get_cached_thumb(path)
    if cached:
        try:
            return Image.open(cached).convert("RGB")
        except Exception:
            pass
    # Generate fresh thumbnail
    try:
        with Image.open(path) as img:
            img = img.convert("RGB")
            thumb = ImageOps.fit(img, THUMB_SIZE, Image.LANCZOS)
            save_thumb(path, thumb)
            return thumb
    except Exception:
        return None


def clear_cache():
    """Remove all cached thumbnails."""
    if CACHE_DIR.exists():
        for f in CACHE_DIR.glob("*.jpg"):
            try:
                f.unlink()
            except Exception:
                pass
