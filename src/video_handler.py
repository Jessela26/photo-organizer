"""
Video frame sampling for face/scene analysis.
Extracts up to max_frames evenly-spaced frames from a video using OpenCV.
"""
from pathlib import Path
from typing import Optional
import tempfile
import os

try:
    import cv2 as _cv2
    _CV2_AVAILABLE = True
except ImportError:
    _CV2_AVAILABLE = False


def extract_key_frames(video_path: Path, max_frames: int = 5) -> list["cv2.Mat"]:
    """Return up to max_frames BGR frames evenly sampled from the video."""
    if not _CV2_AVAILABLE:
        return []
    try:
        cap = _cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return []
        total = int(cap.get(_cv2.CAP_PROP_FRAME_COUNT))
        if total <= 0:
            cap.release()
            return []
        indices = [int(total * i / max_frames) for i in range(max_frames)]
        frames = []
        for idx in indices:
            cap.set(_cv2.CAP_PROP_POS_FRAMES, idx)
            ret, frame = cap.read()
            if ret and frame is not None:
                frames.append(frame)
        cap.release()
        return frames
    except Exception:
        return []


def save_frame_temp(frame) -> Optional[str]:
    """Save a BGR frame to a temp JPEG file; return the path (caller must delete)."""
    if not _CV2_AVAILABLE:
        return None
    try:
        fd, path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        _cv2.imwrite(path, frame)
        return path
    except Exception:
        return None


def analyse_video_frames(
    video_path: Path,
    face_db: dict,
    use_faces: bool,
    use_scene: bool,
    face_threshold: float,
    max_frames: int = 5,
) -> tuple[list[str], list[str]]:
    """
    Sample frames from a video and run face + scene analysis.
    Returns (people_list, scene_tags_list).
    """
    frames = extract_key_frames(video_path, max_frames=max_frames)
    if not frames:
        return [], []

    from src.face_handler import identify_people
    from src.scene_handler import classify_scene

    all_people: set[str] = set()
    scene_votes: dict[str, int] = {}
    tmp_paths = []

    try:
        for frame in frames:
            tmp = save_frame_temp(frame)
            if not tmp:
                continue
            tmp_paths.append(tmp)
            if use_faces and face_db:
                try:
                    for name in identify_people(tmp, face_db, threshold=face_threshold):
                        all_people.add(name)
                except Exception:
                    pass
            if use_scene:
                try:
                    for tag in classify_scene(tmp):
                        scene_votes[tag] = scene_votes.get(tag, 0) + 1
                except Exception:
                    pass
    finally:
        for p in tmp_paths:
            try:
                os.unlink(p)
            except Exception:
                pass

    top_scenes = sorted(scene_votes, key=lambda k: scene_votes[k], reverse=True)[:2]
    return list(all_people), top_scenes
