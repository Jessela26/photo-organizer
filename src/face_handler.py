"""
Local face detection + recognition using OpenCV's built-in DNN models:
  - YuNet  : face detector  (~380 KB ONNX, downloaded once)
  - SFace  : face recognizer (~37 MB ONNX, downloaded once)
No TensorFlow, no PyTorch, no version conflicts.
"""
import json
import numpy as np
import cv2
import requests
from pathlib import Path

MODELS_DIR   = Path(__file__).parent.parent / "data" / "models"
DET_MODEL    = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
REC_MODEL    = MODELS_DIR / "face_recognition_sface_2021dec.onnx"

DET_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
REC_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx"

EMBEDDINGS_FILE   = Path(__file__).parent.parent / "data" / "face_embeddings.json"
COSINE_THRESHOLD  = 0.363   # SFace recommended threshold (OpenCV docs)

_detector   = None
_recognizer = None
_ready      = False


def _download(url: str, dest: Path, label: str):
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {label}…")
    r = requests.get(url, timeout=60, stream=True)
    r.raise_for_status()
    dest.write_bytes(r.content)


def _ensure_models():
    if not DET_MODEL.exists():
        _download(DET_URL, DET_MODEL, "face detector model")
    if not REC_MODEL.exists():
        _download(REC_URL, REC_MODEL, "face recognizer model")


def _load_models() -> bool:
    global _detector, _recognizer, _ready
    if _ready:
        return _detector is not None
    try:
        _ensure_models()
        _detector   = cv2.FaceDetectorYN.create(str(DET_MODEL), "", (320, 320))
        _recognizer = cv2.FaceRecognizerSF.create(str(REC_MODEL), "")
        _ready = True
        return True
    except Exception as e:
        print(f"Face model load failed: {e}")
        _ready = True
        return False


def _face_features(img_path: str) -> list[np.ndarray]:
    """Returns a list of face feature vectors (one per detected face)."""
    if not _load_models():
        return []
    try:
        img = cv2.imread(img_path)
        if img is None:
            return []
        h, w = img.shape[:2]
        _detector.setInputSize((w, h))
        _, faces = _detector.detect(img)
        if faces is None or len(faces) == 0:
            return []
        features = []
        for face in faces:
            aligned = _recognizer.alignCrop(img, face)
            feat    = _recognizer.feature(aligned)
            features.append(feat)
        return features
    except Exception:
        return []


# ── Public API ────────────────────────────────────────────────────────────────

def build_embeddings(people: list[dict]) -> dict[str, list[list]]:
    """
    people: [{"name": "Nolan", "reference_paths": ["path1.jpg", ...]}]
    Returns {name: [feature_vector, ...]}
    """
    db: dict[str, list[list]] = {}
    for person in people:
        name = person["name"]
        vecs: list[list] = []
        for ref_path in person.get("reference_paths", []):
            for feat in _face_features(ref_path):
                vecs.append(feat.flatten().tolist())
        if vecs:
            db[name] = vecs
    return db


def save_embeddings(db: dict):
    EMBEDDINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(EMBEDDINGS_FILE, "w") as f:
        json.dump(db, f)


def load_embeddings() -> dict[str, list[list]]:
    if not EMBEDDINGS_FILE.exists():
        return {}
    try:
        with open(EMBEDDINGS_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def detect_faces_raw(img_path: str) -> list[tuple[np.ndarray, np.ndarray]]:
    """
    Returns [(crop_bgr_120x120, embedding_flat), ...] for every face found.
    Used by the face-preview scanner to build clusters for user labeling.
    """
    if not _load_models():
        return []
    results = []
    try:
        img = cv2.imread(img_path)
        if img is None:
            return []
        h, w = img.shape[:2]
        _detector.setInputSize((w, h))
        _, faces = _detector.detect(img)
        if faces is None or len(faces) == 0:
            return []
        for face in faces:
            x, y, fw, fh = [int(v) for v in face[:4]]
            pad = int(min(fw, fh) * 0.2)
            x1, y1 = max(0, x - pad), max(0, y - pad)
            x2, y2 = min(w, x + fw + pad), min(h, y + fh + pad)
            crop = img[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            crop_resized = cv2.resize(crop, (120, 120))
            aligned   = _recognizer.alignCrop(img, face)
            embedding = _recognizer.feature(aligned).flatten()
            results.append((crop_resized, embedding))
    except Exception:
        pass
    return results


def save_cluster_embeddings(named_clusters: list[dict]) -> dict[str, list[list]]:
    """
    named_clusters: [{"name": "Nolan", "embeddings": [[...], ...]}, ...]
    Merges with existing saved embeddings and persists.
    """
    db = load_embeddings()
    for item in named_clusters:
        name = item["name"]
        new_embs = [np.array(e).flatten().tolist() for e in item["embeddings"]]
        if name in db:
            db[name].extend(new_embs)
        else:
            db[name] = new_embs
    save_embeddings(db)
    return db


def identify_people(
    img_path: str,
    db: dict[str, list[list]],
    threshold: float = COSINE_THRESHOLD,
) -> list[str]:
    """Returns names of recognised people found in the image."""
    if not db or not _load_models():
        return []
    face_feats = _face_features(img_path)
    if not face_feats:
        return []
    found: set[str] = set()
    for face_feat in face_feats:
        for name, ref_vecs in db.items():
            for ref_vec in ref_vecs:
                ref_arr = np.array(ref_vec, dtype=np.float32).reshape(1, -1)
                score   = _recognizer.match(
                    face_feat, ref_arr, cv2.FaceRecognizerSF_FR_COSINE
                )
                if score >= threshold:
                    found.add(name)
                    break
    return list(found)
