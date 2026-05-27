"""
Scans a photo folder for faces, clusters them by identity, and returns
clusters ready for the user to label in the GUI.
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from src.exif_handler import scan_folder
from src.face_handler import _load_models, detect_faces_raw

CLUSTER_THRESHOLD = 0.58   # cosine similarity to merge two faces into same cluster
MAX_INSTANCES     = 30     # keep at most this many instances per cluster (memory)


@dataclass
class FaceInstance:
    photo_path: Path
    crop_bgr:  "np.ndarray"   # 120×120 BGR crop
    embedding: "np.ndarray"   # 1-D float32 feature vector


@dataclass
class FaceCluster:
    instances: list[FaceInstance] = field(default_factory=list)
    _photo_count: int = 0     # true count even when instances are capped

    def add(self, instance: FaceInstance):
        self._photo_count += 1
        if len(self.instances) < MAX_INSTANCES:
            self.instances.append(instance)

    @property
    def photo_count(self) -> int:
        return self._photo_count

    @property
    def best_crop(self) -> Optional["np.ndarray"]:
        return self.instances[0].crop_bgr if self.instances else None

    def mean_embedding(self) -> "np.ndarray":
        return np.mean([i.embedding for i in self.instances], axis=0)


def _cosine(a: "np.ndarray", b: "np.ndarray") -> float:
    a, b = a.flatten(), b.flatten()
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    return float(np.dot(a, b) / denom) if denom > 1e-10 else 0.0


def scan_faces_in_folder(
    folder: Path,
    progress_cb:  Optional[Callable[[int, int, str], None]] = None,
    cancelled_cb: Optional[Callable[[], bool]] = None,
    max_photos:   int = 500,
) -> list[FaceCluster]:
    """
    Detect faces in up to max_photos images, cluster by identity.
    Returns clusters sorted by photo_count (largest first), min 2 photos.
    """
    if not _load_models():
        return []

    progress_cb  = progress_cb  or (lambda *_: None)
    cancelled_cb = cancelled_cb or (lambda: False)

    photos   = scan_folder(folder)[:max_photos]
    clusters: list[FaceCluster] = []

    for i, photo_path in enumerate(photos):
        if cancelled_cb():
            break
        progress_cb(i, len(photos), photo_path.name)

        for crop_bgr, embedding in detect_faces_raw(str(photo_path)):
            best_cluster: Optional[FaceCluster] = None
            best_score = 0.0

            for cluster in clusters:
                score = _cosine(embedding, cluster.mean_embedding())
                if score >= CLUSTER_THRESHOLD and score > best_score:
                    best_score   = score
                    best_cluster = cluster

            instance = FaceInstance(photo_path=photo_path, crop_bgr=crop_bgr, embedding=embedding)
            if best_cluster is not None:
                best_cluster.add(instance)
            else:
                c = FaceCluster()
                c.add(instance)
                clusters.append(c)

    clusters = [c for c in clusters if c.photo_count >= 2]
    clusters.sort(key=lambda c: c.photo_count, reverse=True)
    return clusters
