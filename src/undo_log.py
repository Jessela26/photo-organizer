"""
Records file moves so the last organise run can be reverted.
Data stored in data/undo_log.json as [{src, dest}, ...].
"""
import json
from pathlib import Path

UNDO_FILE = Path(__file__).parent.parent / "data" / "undo_log.json"


def record_moves(moves: list[tuple[Path, Path]]):
    """Persist a list of (src_path, dest_path) tuples."""
    data = [{"src": str(s), "dest": str(d)} for s, d in moves]
    UNDO_FILE.parent.mkdir(parents=True, exist_ok=True)
    UNDO_FILE.write_text(json.dumps(data, indent=2))


def load_moves() -> list[dict]:
    if not UNDO_FILE.exists():
        return []
    try:
        return json.loads(UNDO_FILE.read_text())
    except Exception:
        return []


def clear():
    if UNDO_FILE.exists():
        UNDO_FILE.unlink()


def undo_moves() -> tuple[int, int]:
    """Move files back to their original locations. Returns (ok, fail)."""
    import shutil
    moves = load_moves()
    ok = fail = 0
    for entry in moves:
        src = Path(entry["dest"])    # where it is now
        dest = Path(entry["src"])    # where it came from
        if not src.exists():
            fail += 1
            continue
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                fail += 1
                continue
            shutil.move(str(src), str(dest))
            ok += 1
        except Exception:
            fail += 1
    if ok:
        clear()
    return ok, fail
