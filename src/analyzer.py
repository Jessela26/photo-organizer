"""
Central analysis pipeline: reads EXIF, geocodes, detects faces, classifies scene,
then assigns a destination folder for each photo.
"""
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from src.models import PhotoMeta, Event
from src.exif_handler import read_photo_meta, scan_folder, is_screenshot, is_video
from src.geocoder import location_label, GRANULARITY_CITY
from src.face_handler import identify_people, load_embeddings, COSINE_THRESHOLD
from src.scene_handler import classify_scene_scored
from src.organizer import assign_folder, move_photo


class Analyzer:
    def __init__(
        self,
        source: Path,
        events: list[Event],
        use_faces: bool = True,
        use_scene: bool = True,
        use_location: bool = True,
        use_people: bool = True,
        use_video_with_photos: bool = False,
        year_prefix: bool = True,
        sub_events: bool = False,
        face_threshold: float = COSINE_THRESHOLD,
        location_granularity: str = GRANULARITY_CITY,
        detect_duplicates: bool = False,
        batch_rename: bool = False,
        use_incremental: bool = False,
        parallel_workers: int = 4,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        cancelled_cb: Optional[Callable[[], bool]] = None,
    ):
        self.source               = source
        self.events               = events
        self.use_faces            = use_faces
        self.use_scene            = use_scene
        self.use_location         = use_location
        self.use_people           = use_people
        self.use_video_with_photos = use_video_with_photos
        self.year_prefix          = year_prefix
        self.sub_events           = sub_events
        self.face_threshold       = face_threshold
        self.location_granularity = location_granularity
        self.detect_duplicates    = detect_duplicates
        self.batch_rename         = batch_rename
        self.use_incremental      = use_incremental
        self.parallel_workers     = max(1, parallel_workers)
        self.progress_cb          = progress_cb or (lambda *_: None)
        self.cancelled_cb         = cancelled_cb or (lambda: False)
        self._face_db             = load_embeddings() if use_faces else {}
        self._errors: list[str]   = []
        self._skipped_count: int  = 0
        # Locks protecting shared model state during parallel runs
        self._face_lock           = threading.Lock()
        self._scene_lock          = threading.Lock()

    # ── Public helpers ────────────────────────────────────────────────────────

    @property
    def errors(self) -> list[str]:
        return list(self._errors)

    @property
    def skipped_count(self) -> int:
        return self._skipped_count

    # ── Scan ──────────────────────────────────────────────────────────────────

    def scan(self) -> list[PhotoMeta]:
        paths = scan_folder(self.source)
        return [PhotoMeta(path=p) for p in paths]

    # ── Analysis ──────────────────────────────────────────────────────────────

    def analyse_all(self, photos: list[PhotoMeta]) -> list[PhotoMeta]:
        """Analyse photos, optionally loading from incremental cache."""
        from src.scan_cache import load_cache, save_cache, get_cached, set_cached, photo_to_cache, apply_cache

        cache = load_cache() if self.use_incremental else {}
        total = len(photos)
        counter = [0]
        lock = threading.Lock()

        def process(photo: PhotoMeta):
            if self.cancelled_cb():
                return
            # Incremental: skip if cached
            if self.use_incremental:
                cached = get_cached(photo.path, cache)
                if cached:
                    apply_cache(photo, cached)
                    with lock:
                        self._skipped_count += 1
                    return

            self._analyse_one(photo)

            if self.use_incremental:
                with lock:
                    set_cached(photo.path, cache, photo_to_cache(photo))

        if self.parallel_workers > 1:
            with ThreadPoolExecutor(max_workers=self.parallel_workers) as pool:
                futures = {pool.submit(process, p): p for p in photos}
                for fut in as_completed(futures):
                    photo = futures[fut]
                    try:
                        fut.result()
                    except Exception as exc:
                        photo.error = str(exc)
                        self._errors.append(f"{photo.path.name}: {exc}")
                    with lock:
                        counter[0] += 1
                    self.progress_cb(counter[0], total, photo.path.name)
        else:
            for i, photo in enumerate(photos):
                if self.cancelled_cb():
                    break
                self.progress_cb(i, total, photo.path.name)
                try:
                    process(photo)
                except Exception as exc:
                    photo.error = str(exc)
                    self._errors.append(f"{photo.path.name}: {exc}")

        if self.use_incremental:
            save_cache(cache)

        # Duplicate detection (sequential, after all analysis)
        if self.detect_duplicates:
            from src.duplicate_handler import find_duplicates
            find_duplicates(photos, use_perceptual=True)

        return photos

    def _analyse_one(self, photo: PhotoMeta):
        photo.is_video = is_video(photo.path)

        if not photo.is_video:
            photo.is_screenshot = is_screenshot(photo.path)

        # EXIF
        date, lat, lon = read_photo_meta(photo.path)
        photo.date_taken = date
        photo.latitude   = lat
        photo.longitude  = lon

        # Geocode
        if lat is not None and lon is not None:
            label = location_label(lat, lon, granularity=self.location_granularity)
            if label:
                parts = label.split(", ", 1)
                photo.location_name = parts[0] if len(parts) == 2 else label
                photo.country       = parts[1] if len(parts) == 2 else None

        # Face & scene only for images (or videos when sampling is enabled)
        if not photo.is_video:
            if self.use_faces and self._face_db:
                try:
                    with self._face_lock:
                        photo.people = identify_people(
                            str(photo.path), self._face_db, threshold=self.face_threshold
                        )
                except Exception:
                    photo.people = []

            if self.use_scene:
                try:
                    with self._scene_lock:
                        scored = classify_scene_scored(str(photo.path), top_k=2)
                    photo.scene_tags   = [label for label, _ in scored]
                    photo.scene_scores = {label: score for label, score in scored}
                except Exception:
                    photo.scene_tags = []
        else:
            # Video frame sampling
            if (self.use_faces and self._face_db) or self.use_scene:
                try:
                    from src.video_handler import analyse_video_frames
                    people, tags = analyse_video_frames(
                        photo.path,
                        face_db=self._face_db if self.use_faces else {},
                        use_faces=self.use_faces,
                        use_scene=self.use_scene,
                        face_threshold=self.face_threshold,
                    )
                    photo.people     = people
                    photo.scene_tags = tags
                except Exception:
                    pass

        # Assign folder
        photo.assigned_folder = assign_folder(
            photo, self.events,
            use_location=self.use_location,
            use_people=self.use_people,
            use_video_with_photos=self.use_video_with_photos,
            year_prefix=self.year_prefix,
            sub_events=self.sub_events,
        )

    def reassign_folders(
        self,
        photos: list[PhotoMeta],
        use_location: bool = True,
        included_locations: Optional[set[str]] = None,
        use_people: Optional[bool] = None,
    ) -> list[PhotoMeta]:
        effective_use_people = self.use_people if use_people is None else use_people
        for photo in photos:
            photo.assigned_folder = assign_folder(
                photo, self.events,
                use_location=use_location,
                included_locations=included_locations,
                use_people=effective_use_people,
                use_video_with_photos=self.use_video_with_photos,
                year_prefix=self.year_prefix,
                sub_events=self.sub_events,
            )
        return photos

    # ── Execute moves ─────────────────────────────────────────────────────────

    def execute_moves(
        self,
        photos: list[PhotoMeta],
        dest_root: Path,
        skip_duplicates: bool = False,
        rename_files: bool = False,
    ) -> tuple[int, int]:
        """Move files. Returns (success_count, fail_count)."""
        from src.undo_log import record_moves
        ok = fail = 0
        total = len(photos)
        move_log: list[tuple[Path, Path]] = []

        for i, photo in enumerate(photos):
            if self.cancelled_cb():
                break
            if not photo.assigned_folder:
                continue
            if skip_duplicates and photo.is_duplicate:
                continue

            dest_name = _renamed_filename(photo) if rename_files else photo.path.name
            dest = dest_root / photo.assigned_folder / dest_name
            self.progress_cb(i, total, f"Moving {photo.path.name}")
            if move_photo(photo.path, dest):
                move_log.append((photo.path, dest))
                ok += 1
            else:
                fail += 1

        if move_log:
            record_moves(move_log)
        return ok, fail


def _renamed_filename(photo: PhotoMeta) -> str:
    """Return YYYY-MM-DD_HH-MM-SS_original.ext if date is known, else original name."""
    if not photo.date_taken:
        return photo.path.name
    ts = photo.date_taken.strftime("%Y-%m-%d_%H-%M-%S")
    return f"{ts}_{photo.path.name}"
