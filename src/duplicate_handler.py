"""
Duplicate photo detection using MD5 (exact) and perceptual hashing (near-duplicate).
"""
import hashlib
from pathlib import Path
from typing import Optional

try:
    import imagehash
    from PIL import Image as _PILImage
    _IMAGEHASH_AVAILABLE = True
except ImportError:
    _IMAGEHASH_AVAILABLE = False

PHASH_THRESHOLD = 8   # max Hamming distance to consider near-duplicate


def file_md5(path: Path) -> str:
    h = hashlib.md5()
    try:
        h.update(path.read_bytes())
    except Exception:
        pass
    return h.hexdigest()


def perceptual_hash(path: Path) -> Optional[str]:
    if not _IMAGEHASH_AVAILABLE:
        return None
    try:
        with _PILImage.open(path) as img:
            return str(imagehash.phash(img))
    except Exception:
        return None


def _hamming(a: str, b: str) -> int:
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except Exception:
        return 999


def find_duplicates(photos: list, use_perceptual: bool = True) -> dict[str, list]:
    """
    Group photos by content. Returns {canonical_path_str: [duplicate_photos]}.
    The canonical photo (first seen) is NOT in its own value list.
    Only groups with at least one duplicate are included.
    """
    md5_map: dict[str, object] = {}   # md5 → first PhotoMeta
    phash_map: list[tuple[str, object]] = []  # [(phash_str, PhotoMeta), ...]
    duplicates: dict[str, list] = {}

    for photo in photos:
        if photo.is_video:
            continue
        md5 = file_md5(photo.path)
        photo.file_hash = md5

        # Exact duplicate via MD5
        if md5 in md5_map:
            canonical = md5_map[md5]
            key = str(canonical.path)
            duplicates.setdefault(key, []).append(photo)
            photo.is_duplicate = True
            continue

        md5_map[md5] = photo

        # Near-duplicate via perceptual hash
        if use_perceptual and _IMAGEHASH_AVAILABLE:
            ph = perceptual_hash(photo.path)
            if ph:
                for existing_ph, existing_photo in phash_map:
                    if _hamming(ph, existing_ph) <= PHASH_THRESHOLD:
                        key = str(existing_photo.path)
                        duplicates.setdefault(key, []).append(photo)
                        photo.is_duplicate = True
                        break
                else:
                    phash_map.append((ph, photo))
            else:
                phash_map.append(("", photo))

    return duplicates
