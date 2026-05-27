"""
Remembers folder renames made by the user so future analyses can suggest them.

Storage: data/folder_memory.json
  {
    "mappings": {
      "Beach & Ocean 2026": "Boracay Trip 2026",
      "Christmas 2025 - Cebu": "Christmas at Grandma's 2025"
    }
  }

Matching strategy:
  Exact match on the auto-generated folder name first.
  Partial match (location / event substring) as a fallback.
"""
import json
from pathlib import Path
from typing import Optional

MEMORY_FILE = Path(__file__).parent.parent / "data" / "folder_memory.json"


def load_memory() -> dict[str, str]:
    if not MEMORY_FILE.exists():
        return {}
    try:
        return json.loads(MEMORY_FILE.read_text()).get("mappings", {})
    except Exception:
        return {}


def save_memory(mappings: dict[str, str]):
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    MEMORY_FILE.write_text(json.dumps({"mappings": mappings}, indent=2))


def add_rename(original: str, custom: str):
    """Persist a user rename."""
    m = load_memory()
    m[original] = custom
    save_memory(m)


def remove_rename(original: str):
    m = load_memory()
    m.pop(original, None)
    save_memory(m)


def get_suggestion(folder_name: str) -> Optional[str]:
    """
    Return a remembered custom name for this folder, or None.
    Tries exact match first, then checks whether any remembered key is a
    substring of folder_name (e.g. 'Beach & Ocean' inside 'Beach & Ocean 2027').
    """
    m = load_memory()
    if folder_name in m:
        return m[folder_name]
    folder_lower = folder_name.lower()
    for key, custom in m.items():
        if key.lower() in folder_lower:
            return custom
    return None


def all_mappings() -> dict[str, str]:
    return load_memory()
