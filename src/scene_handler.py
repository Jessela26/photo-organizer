"""
Scene/context classification using CLIP (local, no cloud).
Model is downloaded once to ~/.cache/huggingface/
"""
from pathlib import Path
from typing import Optional

_model = None
_processor = None
_ready = False

SCENE_CANDIDATES = [
    "outdoor nature greenery",
    "beach ocean water",
    "mountains hiking",
    "urban city street",
    "indoor home living room",
    "food restaurant dining",
    "birthday party celebration",
    "Christmas holiday",
    "sports fitness activity",
    "children kids playing",
    "animals pets",
    "travel tourism sightseeing",
    "wedding ceremony",
    "graduation ceremony",
    "night lights",
    "snow winter landscape",
    "garden flowers",
    "sunset sunrise sky",
    "concert music live performance stage",
    "gym workout exercise equipment weights",
    "airport airplane flight terminal",
    "car road trip driving highway",
    "swimming pool water park splash",
    "museum art gallery exhibition",
    "shopping mall store retail",
]

SCENE_FOLDER_MAP = {
    "outdoor nature greenery":              "Outdoors & Nature",
    "beach ocean water":                    "Beach & Ocean",
    "mountains hiking":                     "Mountains & Hiking",
    "urban city street":                    "City & Urban",
    "indoor home living room":              "Home & Indoors",
    "food restaurant dining":              "Food & Dining",
    "birthday party celebration":          "Party & Celebrations",
    "Christmas holiday":                    "Holiday",
    "sports fitness activity":              "Sports & Activities",
    "children kids playing":               "Kids & Family",
    "animals pets":                         "Animals & Pets",
    "travel tourism sightseeing":          "Travel & Sightseeing",
    "wedding ceremony":                     "Weddings",
    "graduation ceremony":                  "Graduations",
    "night lights":                         "Night & Lights",
    "snow winter landscape":               "Snow & Winter",
    "garden flowers":                       "Gardens & Flowers",
    "sunset sunrise sky":                   "Sunsets & Skies",
    "concert music live performance stage": "Concerts & Music",
    "gym workout exercise equipment weights": "Gym & Fitness",
    "airport airplane flight terminal":    "Airports & Travel",
    "car road trip driving highway":       "Road Trips",
    "swimming pool water park splash":     "Swimming & Water",
    "museum art gallery exhibition":       "Museums & Galleries",
    "shopping mall store retail":          "Shopping",
}


def _load_model():
    global _model, _processor, _ready
    if _ready:
        return _model is not None
    try:
        import torch
        from transformers import CLIPProcessor, CLIPModel
        _model = CLIPModel.from_pretrained("openai/clip-vit-base-patch32")
        _processor = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
        _model.eval()
        _ready = True
        return True
    except Exception:
        _ready = True
        return False


def classify_scene(img_path: str, top_k: int = 2) -> list[str]:
    """Returns up to top_k scene folder labels for the image."""
    scored = classify_scene_scored(img_path, top_k=top_k)
    return [label for label, _ in scored]


def classify_scene_scored(img_path: str, top_k: int = 2) -> list[tuple[str, float]]:
    """Returns (folder_label, confidence) pairs, ordered by confidence descending."""
    if not _load_model():
        return []
    try:
        import torch
        from PIL import Image
        with Image.open(img_path).convert("RGB") as img:
            inputs = _processor(
                text=SCENE_CANDIDATES,
                images=img,
                return_tensors="pt",
                padding=True,
            )
        with torch.no_grad():
            outputs = _model(**inputs)
        probs = outputs.logits_per_image.softmax(dim=1)[0]
        top_indices = probs.topk(top_k).indices.tolist()
        threshold = 1.0 / len(SCENE_CANDIDATES) * 1.5   # above-average confidence
        results = []
        for i in top_indices:
            score = probs[i].item()
            if score >= threshold:
                label = SCENE_FOLDER_MAP.get(SCENE_CANDIDATES[i], SCENE_CANDIDATES[i])
                results.append((label, round(score, 4)))
        return results
    except Exception:
        return []
