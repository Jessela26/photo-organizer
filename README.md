# Photo Organizer

A fully **local, privacy-first desktop app** for Windows that takes a messy folder of camera photos and videos and automatically sorts them into meaningful, named subfolders — with zero cloud uploads. All AI runs on-device.

---

## Table of Contents

- [What It Does](#what-it-does)
- [Architecture](#architecture)
- [Installation](#installation)
- [Usage](#usage)
- [Feature Reference](#feature-reference)
  - [Analysis Pipeline](#analysis-pipeline)
  - [Folder Assignment Logic](#folder-assignment-logic)
  - [Scene Categories](#scene-categories)
  - [GUI Tabs & Controls](#gui-tabs--controls)
  - [Preview Panel](#preview-panel)
  - [Action Buttons](#action-buttons)
  - [Data Persistence](#data-persistence)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)

---

## What It Does

1. You point it at a folder of unorganized photos and videos.
2. It reads EXIF dates, GPS coordinates, detects faces, and classifies scenes — entirely on your machine.
3. It proposes a folder structure in a live preview.
4. You review, rename folders if you like, then click **Organise** to move the files.

The result is a clean folder tree like:

```
Organised Photos/
  2024 - Christmas/
    Dec 24/
    Dec 25/
  2024 - Beach & Ocean/
  2023 - Nolan/
  2023 - Weddings/
  Screenshots/
  Videos/
  Unsorted/
```

---

## Architecture

```
main.py                        ← entry point, launches App
src/
  gui.py         (~2,500 lines) ← full UI (customtkinter, dark theme)
  analyzer.py                   ← orchestrates the entire pipeline
  organizer.py                  ← folder-name assignment + file moves
  models.py                     ← PhotoMeta, Event, KnownPerson dataclasses
  exif_handler.py               ← EXIF date/GPS, screenshot detection, HEIC support
  geocoder.py                   ← GPS → city/country (online + offline fallback)
  face_handler.py               ← YuNet detection + SFace recognition (OpenCV ONNX)
  face_preview.py               ← cluster unknown faces for user labeling
  scene_handler.py              ← CLIP scene classification (25 categories)
  folder_memory.py              ← remembers user folder renames
  duplicate_handler.py          ← MD5 + perceptual hash duplicate detection
  thumb_cache.py                ← disk thumbnail cache
  video_handler.py              ← key-frame extraction from videos
  undo_log.py                   ← records moves so the last run can be fully reverted
  scan_cache.py                 ← per-file incremental scan manifest
data/
  settings.json                 ← all user settings, events, people
  face_embeddings.json          ← pre-built face vectors
  folder_memory.json            ← rename history
  scan_cache.json               ← incremental scan cache
  undo_log.json                 ← last organize run (for undo)
  thumb_cache/                  ← JPEG thumbnail cache
  profiles/                     ← named settings profiles
  models/                       ← downloaded ONNX face models
```

---

## Installation

### Requirements
- Windows 10 / 11
- Python 3.10+

### Steps

```bat
install.bat
```

This installs all Python dependencies. On first run, two AI models are downloaded automatically:
- Face detector: `face_detection_yunet_2023mar.onnx` (~380 KB)
- Face recognizer: `face_recognition_sface_2021dec.onnx` (~37 MB)
- CLIP scene model: `openai/clip-vit-base-patch32` (~600 MB, cached in `~/.cache/huggingface/`)

### Launch

```bat
launch.bat
```

### Build standalone EXE

```bat
build.bat
```

Produces a self-contained `.exe` via PyInstaller (~2–3 GB).

---

## Usage

1. **Select source folder** — browse or paste/type a path directly into the field.
2. *(Optional)* Configure events, people, and options in the left sidebar tabs.
3. Click **Analyse Photos** — the app scans and classifies all photos in the background.
4. Review the folder cards in the preview panel. Rename any folder, filter by name, or sort by count.
5. *(Optional)* Click **Review Unsorted Photos** to manually assign unclassified photos one by one.
6. Click **Organise (Move Files)** to physically move files into the destination folder.
7. If anything looks wrong, click **↩ Undo Last Organise** to move everything back.

---

## Feature Reference

### Analysis Pipeline

For each photo or video the following steps run in order (parallel by default, 1–8 workers):

| Step | Module | Detail |
|---|---|---|
| Folder scan | `exif_handler` | Finds `.jpg .jpeg .png .heic .heif .webp .bmp .tiff .mp4 .mov .avi .mkv` + more |
| EXIF read | `exif_handler` | Extracts date taken and GPS; falls back to filesystem timestamp |
| Geocode | `geocoder` | GPS → city/country via Nominatim (OpenStreetMap); falls back to bundled offline DB |
| Face detection | `face_handler` | YuNet ONNX (~380 KB); detects all faces in the image |
| Face recognition | `face_handler` | SFace ONNX (~37 MB); matches faces against known people using configurable cosine similarity threshold |
| Scene classification | `scene_handler` | CLIP ViT-B/32 (~600 MB); assigns one of 25 scene categories with confidence scores |
| Video frame sampling | `video_handler` | Extracts 5 evenly-spaced key frames and runs face + scene analysis on each |
| Duplicate detection | `duplicate_handler` | MD5 hash (exact duplicates) + perceptual hash (near-duplicates via `imagehash`) |
| Folder assignment | `organizer` | Applies priority waterfall — see below |
| Incremental cache | `scan_cache` | Unchanged files (same path + mtime + size) load from cache and skip re-analysis |

---

### Folder Assignment Logic

Priority waterfall — first match wins:

| Priority | Condition | Example folder name |
|---|---|---|
| 1 | Named event date range | `2024 - Christmas` |
| 2 | GPS location (if enabled) | `2024 - Manila, Philippines` |
| 3 | CLIP scene category | `2024 - Beach & Ocean` |
| 4 | Recognised people | `2024 - Nolan & Martine` |
| 5 | Year only | `2024` |
| 6 | Nothing matched | `Unsorted` |

**Special overrides (before priority check):**
- Screenshots → always `Screenshots/`
- Videos (when not mixed with photos) → always `Videos/`

**Year prefix** option formats year first (`2024 - Christmas`) so folders sort chronologically in Windows Explorer. Disable for the original style (`Christmas 2024`).

**Sub-event folders** option splits multi-day events by date:
```
2024 - Christmas/
  Dec 24/
  Dec 25/
  Dec 26/
```

---

### Scene Categories

25 categories recognized by the CLIP model:

| | | |
|---|---|---|
| Outdoors & Nature | Beach & Ocean | Mountains & Hiking |
| City & Urban | Home & Indoors | Food & Dining |
| Party & Celebrations | Holiday | Sports & Activities |
| Kids & Family | Animals & Pets | Travel & Sightseeing |
| Weddings | Graduations | Night & Lights |
| Snow & Winter | Gardens & Flowers | Sunsets & Skies |
| Concerts & Music | Gym & Fitness | Airports & Travel |
| Road Trips | Swimming & Water | Museums & Galleries |
| Shopping | | |

---

### GUI Tabs & Controls

#### Events Tab
Manage named date-range rules. 10 default events are pre-loaded (Christmas, New Year, Easter, Thanksgiving, seasons, Valentine's Day, Halloween). Add custom events with optional specific year.

#### People Tab

| Control | Function |
|---|---|
| + Add Person | Add a person with reference photos for face training |
| Remove | Remove a person entry |
| Detect Faces in Folder | Scan up to 500 photos, cluster by identity, let you name each face |
| View Recognized Photos | Browse all photos where the selected person was detected; bulk-move them to a folder |
| Merge Two People | Combine two entries (e.g. same person added twice) — merges reference photos, embeddings, and photo assignments |
| Rebuild Face Index | Re-generate face embeddings from all reference photos |

#### Options Tab

**Analysis**
- Enable face recognition
- Enable scene/context analysis (CLIP)
- Incremental scan — skip files that haven't changed since the last run
- Detect & mark duplicate photos
- **Face match threshold** — slider from 0.20 to 0.80 (default 0.363); lower = stricter matching, higher = more lenient
- **Parallel workers** — 1 / 2 / 4 / 6 / 8

**Organisation**
- Sort by location (adds GPS city/country to folder names)
- Use people names in folder names
- Year first (2024 - Christmas)
- Sub-folders for multi-day events
- Organise videos with photos
- **Location detail** — Country only / City & Country / Neighborhood

**Files**
- Rename files to date — renames each file to `YYYY-MM-DD_HH-MM-SS_original.jpg` during the move
- Detect & skip duplicate photos — marks duplicates in the preview and skips them during the move

**Settings**
- Export Settings / Import Settings — save or restore the full `settings.json` to any file
- **Profile** — name + Save / Load buttons; profiles are stored as separate JSON files in `data/profiles/`

---

### Preview Panel

Appears after analysis. Each **Folder Card** shows:
- Folder name and photo count
- Duplicate count (if any)
- First 5 filenames in the folder
- A remembered rename suggestion (if the folder was renamed in a previous run)
- **Preview** button — scrollable thumbnail grid (cached for speed)
- **✏ Rename** button — inline rename with keyboard support (Enter/Escape)

**Sort options:** Name A→Z, Name Z→A, Count (most), Count (least)

**Filter:** Live text search across folder names — instantly hides non-matching cards.

---

### Action Buttons

| Button | State | Function |
|---|---|---|
| Analyse Photos | Always available | Runs full analysis pipeline in background thread with progress bar, ETA, and photos/sec rate |
| ⚠ View Errors | After analysis (if errors) | Opens scrollable error log showing which files failed and why |
| Review Unsorted Photos (N) | After analysis (if unsorted) | One-photo-at-a-time review with thumbnail, metadata, AI confidence scores, suggested folder, and existing folder picker |
| Organise (Move Files) | After analysis | Moves files to destination; shows duplicate/rename summary in confirm dialog |
| ↩ Undo Last Organise | After a successful move | Reads `undo_log.json` and moves every file back to its original location |
| Cancel | During analysis or move | Gracefully stops the background worker |

---

### Data Persistence

| File / Folder | Contents |
|---|---|
| `data/settings.json` | Events, people + reference paths, all option flags, face threshold, location granularity, active profile name |
| `data/face_embeddings.json` | Neural face embeddings for all known people (loaded at startup) |
| `data/folder_memory.json` | Auto-generated folder name → user custom name mappings (applied as suggestions on future runs) |
| `data/scan_cache.json` | Per-file analysis results keyed by `path|mtime|size` for incremental scans |
| `data/undo_log.json` | Pairs of `{src, dest}` from the last organise run; cleared after a successful undo |
| `data/thumb_cache/` | JPEG thumbnails keyed by content hash; used by preview dialogs |
| `data/profiles/` | Named JSON settings snapshots (one file per profile) |
| `data/models/` | Downloaded ONNX model weights |

---

## Tech Stack

| Layer | Library | Version |
|---|---|---|
| GUI | `customtkinter` | ≥ 5.2.2 |
| Image I/O | `Pillow` | ≥ 10.4.0 |
| HEIC/HEIF support | `pillow-heif` | ≥ 0.15.0 |
| Face AI | `opencv-python` (YuNet + SFace ONNX) | ≥ 4.10.0 |
| Scene AI | `transformers` + `torch` + `torchvision` (CLIP ViT-B/32) | ≥ 4.44 / 2.5 / 0.20 |
| Geocoding (online) | `geopy` / Nominatim | ≥ 2.4.1 |
| Geocoding (offline) | `reverse_geocoder` | ≥ 1.5.1 |
| Duplicate detection | `imagehash` | ≥ 4.3.1 |
| Numerics | `numpy` | ≥ 2.2.0 |
| HTTP (model download) | `requests` | ≥ 2.32.3 |
