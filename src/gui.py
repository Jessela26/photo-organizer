"""
Main GUI — built with customtkinter.
Layout:
  Left sidebar  : Source folder, tabs (People / Events / Options)
  Right panel   : Preview tree of proposed organization
  Bottom bar    : Progress, Analyse button, Organise button
"""
import json
import os
import re
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Optional


def _fmt_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    m, s = divmod(seconds, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m {s:02d}s"


import customtkinter as ctk
from PIL import Image, ImageTk

from src.models import Event, KnownPerson, DEFAULT_EVENTS
from src.face_handler import (
    build_embeddings, save_embeddings, load_embeddings,
    save_cluster_embeddings, COSINE_THRESHOLD as _DEFAULT_THRESHOLD,
)
from src.analyzer import Analyzer
from src.geocoder import GRANULARITY_CITY, GRANULARITY_COUNTRY, GRANULARITY_NEIGHBORHOOD

SETTINGS_FILE = Path(__file__).parent.parent / "data" / "settings.json"
PROFILES_DIR  = Path(__file__).parent.parent / "data" / "profiles"

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

_GRAN_LABELS = {
    GRANULARITY_CITY:         "City & Country",
    GRANULARITY_COUNTRY:      "Country only",
    GRANULARITY_NEIGHBORHOOD: "Neighborhood",
}
_GRAN_FROM_LABEL = {v: k for k, v in _GRAN_LABELS.items()}


# ── helpers ───────────────────────────────────────────────────────────────────

def _load_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text())
        except Exception:
            pass
    return {"events": [], "people": []}


def _save_settings(data: dict):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(data, indent=2))


def _events_from_settings(data: list[dict]) -> list[Event]:
    out = []
    for e in data:
        try:
            out.append(Event(
                name=e["name"],
                start_month=int(e["start_month"]),
                start_day=int(e["start_day"]),
                end_month=int(e["end_month"]),
                end_day=int(e["end_day"]),
                year=e.get("year"),
            ))
        except Exception:
            pass
    return out


def _events_to_settings(events: list[Event]) -> list[dict]:
    return [
        {
            "name": e.name,
            "start_month": e.start_month,
            "start_day": e.start_day,
            "end_month": e.end_month,
            "end_day": e.end_day,
            "year": e.year,
        }
        for e in events
    ]


# ── Add Event Dialog ──────────────────────────────────────────────────────────

class AddEventDialog(ctk.CTkToplevel):
    def __init__(self, parent, existing: Optional[Event] = None):
        super().__init__(parent)
        self.title("Add Event" if not existing else "Edit Event")
        self.geometry("380x320")
        self.resizable(False, False)
        self.grab_set()
        self.result: Optional[Event] = None

        pad = {"padx": 12, "pady": 6}

        ctk.CTkLabel(self, text="Event name:").grid(row=0, column=0, sticky="w", **pad)
        self.name_var = ctk.StringVar(value=existing.name if existing else "")
        ctk.CTkEntry(self, textvariable=self.name_var, width=200).grid(row=0, column=1, **pad)

        ctk.CTkLabel(self, text="Year (optional):").grid(row=1, column=0, sticky="w", **pad)
        self.year_var = ctk.StringVar(value=str(existing.year) if existing and existing.year else "")
        ctk.CTkEntry(self, textvariable=self.year_var, width=80).grid(row=1, column=1, sticky="w", **pad)

        for i, label in enumerate(["Start month", "Start day", "End month", "End day"]):
            ctk.CTkLabel(self, text=f"{label}:").grid(row=2+i, column=0, sticky="w", **pad)

        self.sm = ctk.StringVar(value=str(existing.start_month) if existing else "")
        self.sd = ctk.StringVar(value=str(existing.start_day) if existing else "")
        self.em = ctk.StringVar(value=str(existing.end_month) if existing else "")
        self.ed = ctk.StringVar(value=str(existing.end_day) if existing else "")

        for i, var in enumerate([self.sm, self.sd, self.em, self.ed]):
            ctk.CTkEntry(self, textvariable=var, width=60).grid(row=2+i, column=1, sticky="w", **pad)

        ctk.CTkButton(self, text="Save", command=self._save).grid(row=6, column=0, columnspan=2, pady=14)

    def _save(self):
        try:
            year_raw = self.year_var.get().strip()
            self.result = Event(
                name=self.name_var.get().strip(),
                start_month=int(self.sm.get()),
                start_day=int(self.sd.get()),
                end_month=int(self.em.get()),
                end_day=int(self.ed.get()),
                year=int(year_raw) if year_raw else None,
            )
            self.destroy()
        except ValueError:
            messagebox.showerror("Invalid input", "Please enter valid numbers for month/day/year.", parent=self)


# ── Add Person Dialog ─────────────────────────────────────────────────────────

class AddPersonDialog(ctk.CTkToplevel):
    def __init__(self, parent, existing: Optional[dict] = None):
        super().__init__(parent)
        self.title("Add Person" if not existing else "Edit Person")
        self.geometry("440x300")
        self.resizable(False, False)
        self.grab_set()
        self.result: Optional[dict] = None
        self._ref_paths: list[str] = list(existing.get("reference_paths", [])) if existing else []

        pad = {"padx": 12, "pady": 6}
        ctk.CTkLabel(self, text="Person's name:").grid(row=0, column=0, sticky="w", **pad)
        self.name_var = ctk.StringVar(value=existing["name"] if existing else "")
        ctk.CTkEntry(self, textvariable=self.name_var, width=220).grid(row=0, column=1, columnspan=2, **pad)

        ctk.CTkLabel(self, text="Reference photos:").grid(row=1, column=0, sticky="w", **pad)
        self.ref_list = tk.Listbox(self, height=6, bg="#2b2b2b", fg="white",
                                   selectbackground="#1f6aa5", width=36)
        self.ref_list.grid(row=1, column=1, rowspan=3, padx=6, pady=4)
        for p in self._ref_paths:
            self.ref_list.insert(tk.END, Path(p).name)

        ctk.CTkButton(self, text="Add Photos", width=110, command=self._add_photos).grid(row=1, column=2, padx=4, pady=4, sticky="n")
        ctk.CTkButton(self, text="Remove",     width=110, command=self._remove_photo).grid(row=2, column=2, padx=4, pady=4, sticky="n")
        ctk.CTkButton(self, text="Save",                  command=self._save).grid(row=4, column=0, columnspan=3, pady=14)

    def _add_photos(self):
        files = filedialog.askopenfilenames(
            title="Select reference photos",
            filetypes=[
                ("All supported images", "*.jpg;*.jpeg;*.png;*.heic;*.heif;*.webp;*.bmp;*.tiff;*.tif"),
                ("JPEG", "*.jpg;*.jpeg"), ("PNG", "*.png"), ("HEIC", "*.heic;*.heif"),
                ("All files", "*.*"),
            ],
            parent=self,
        )
        for f in files:
            if f not in self._ref_paths:
                self._ref_paths.append(f)
                self.ref_list.insert(tk.END, Path(f).name)

    def _remove_photo(self):
        sel = self.ref_list.curselection()
        if sel:
            idx = sel[0]
            self.ref_list.delete(idx)
            self._ref_paths.pop(idx)

    def _save(self):
        name = self.name_var.get().strip()
        if not name:
            messagebox.showerror("Missing name", "Please enter a name.", parent=self)
            return
        self.result = {"name": name, "reference_paths": self._ref_paths}
        self.destroy()


# ── Merge Person Dialog ───────────────────────────────────────────────────────

class MergePersonDialog(ctk.CTkToplevel):
    """Merge two people entries into one."""
    def __init__(self, parent, people: list[dict]):
        super().__init__(parent)
        self.title("Merge People")
        self.geometry("380x260")
        self.resizable(False, False)
        self.grab_set()
        self.result: Optional[tuple[int, int, str]] = None  # (idx_a, idx_b, merged_name)

        names = [p["name"] for p in people]
        pad = {"padx": 14, "pady": 8}

        ctk.CTkLabel(self, text="Merge two people into one entry.",
                     text_color="gray", font=ctk.CTkFont(size=11)).pack(anchor="w", **pad)

        ctk.CTkLabel(self, text="Person A:").pack(anchor="w", padx=14, pady=(0, 2))
        self._a_var = ctk.StringVar(value=names[0] if names else "")
        ctk.CTkOptionMenu(self, values=names, variable=self._a_var).pack(fill="x", padx=14, pady=(0, 8))

        ctk.CTkLabel(self, text="Person B (will be merged into A):").pack(anchor="w", padx=14, pady=(0, 2))
        self._b_var = ctk.StringVar(value=names[1] if len(names) > 1 else "")
        ctk.CTkOptionMenu(self, values=names, variable=self._b_var).pack(fill="x", padx=14, pady=(0, 8))

        ctk.CTkLabel(self, text="Merged name:").pack(anchor="w", padx=14, pady=(0, 2))
        self._name_var = ctk.StringVar(value=names[0] if names else "")
        ctk.CTkEntry(self, textvariable=self._name_var).pack(fill="x", padx=14, pady=(0, 12))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=14)
        ctk.CTkButton(btn_row, text="Cancel", width=90, fg_color="#555",
                      command=self.destroy).pack(side="right", padx=4)
        ctk.CTkButton(btn_row, text="Merge", width=90,
                      fg_color="#2e7d32", hover_color="#1b5e20",
                      command=self._merge).pack(side="right", padx=4)

        self._people = people

    def _merge(self):
        a_name = self._a_var.get()
        b_name = self._b_var.get()
        merged = self._name_var.get().strip()
        if a_name == b_name:
            messagebox.showerror("Same person", "Select two different people.", parent=self)
            return
        if not merged:
            messagebox.showerror("No name", "Enter a merged name.", parent=self)
            return
        idx_a = next((i for i, p in enumerate(self._people) if p["name"] == a_name), None)
        idx_b = next((i for i, p in enumerate(self._people) if p["name"] == b_name), None)
        if idx_a is None or idx_b is None:
            return
        self.result = (idx_a, idx_b, merged)
        self.destroy()


# ── Photos Preview Dialog ────────────────────────────────────────────────────

class PhotosPreviewDialog(ctk.CTkToplevel):
    COLS      = 4
    THUMB_PX  = 130
    MAX_SHOWN = 200

    def __init__(self, parent, folder_name: str, photos):
        super().__init__(parent)
        self.title(f"Preview — {folder_name}")
        self.geometry("700x540")
        self.minsize(500, 380)
        self.grab_set()
        self._thumb_refs = []

        shown    = photos[:self.MAX_SHOWN]
        overflow = len(photos) - len(shown)

        ctk.CTkLabel(
            self, text=f"  {folder_name}/",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#64b5f6", anchor="w",
        ).pack(fill="x", padx=12, pady=(14, 0))

        sub = f"{len(photos)} photo{'s' if len(photos) != 1 else ''}"
        if overflow:
            sub += f"  (showing first {self.MAX_SHOWN})"
        ctk.CTkLabel(self, text=sub, text_color="gray",
                     font=ctk.CTkFont(size=11), anchor="w").pack(fill="x", padx=16)

        scroll = ctk.CTkScrollableFrame(self)
        scroll.pack(fill="both", expand=True, padx=12, pady=6)

        for idx, photo in enumerate(shown):
            self._build_thumb(scroll, photo, idx // self.COLS, idx % self.COLS)

        ctk.CTkButton(self, text="Close", width=100, command=self.destroy).pack(pady=(2, 12))

    def _build_thumb(self, parent, photo, row_i: int, col_i: int):
        from src.thumb_cache import load_thumb

        cell = ctk.CTkFrame(parent, fg_color="transparent")
        cell.grid(row=row_i, column=col_i, padx=5, pady=5, sticky="n")

        try:
            img = load_thumb(photo.path)
            if img is None:
                raise ValueError("no thumb")
            from PIL import ImageOps
            img = ImageOps.fit(img, (self.THUMB_PX, self.THUMB_PX), Image.LANCZOS)
            ctk_img = ctk.CTkImage(light_image=img, dark_image=img,
                                   size=(self.THUMB_PX, self.THUMB_PX))
            self._thumb_refs.append(ctk_img)
            ctk.CTkLabel(cell, image=ctk_img, text="").pack()
        except Exception:
            ctk.CTkLabel(cell, text="[error]",
                         width=self.THUMB_PX, height=self.THUMB_PX).pack()

        ctk.CTkLabel(
            cell, text=photo.path.name,
            font=ctk.CTkFont(size=9), text_color="gray",
            width=self.THUMB_PX, wraplength=self.THUMB_PX - 4,
        ).pack()


# ── Folder Card ───────────────────────────────────────────────────────────────

def _sanitize_name(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


class FolderCard(ctk.CTkFrame):
    def __init__(self, parent, folder_name: str, photos: list,
                 on_rename, on_preview, suggestion: Optional[str] = None):
        super().__init__(parent, fg_color="#1a1f2e", corner_radius=6)
        self.grid_columnconfigure(0, weight=1)

        self._folder_name = folder_name
        self._photos      = photos
        self._on_rename   = on_rename
        self._on_preview  = on_preview
        self._suggestion  = suggestion

        self._rebuild()

    def _rebuild(self):
        for w in self.winfo_children():
            w.destroy()

        count = len(self._photos)
        dup_count = sum(1 for p in self._photos if p.is_duplicate)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=8, pady=(6, 2))
        top.grid_columnconfigure(0, weight=1)

        label_text = f"  {self._folder_name}/   ({count} photo{'s' if count != 1 else ''})"
        if dup_count:
            label_text += f"  ·  {dup_count} duplicate{'s' if dup_count != 1 else ''}"
        ctk.CTkLabel(
            top, text=label_text,
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#64b5f6", anchor="w",
        ).grid(row=0, column=0, sticky="ew")

        btns = ctk.CTkFrame(top, fg_color="transparent")
        btns.grid(row=0, column=1, sticky="e")
        ctk.CTkButton(btns, text="Preview", width=68, height=24,
                      command=lambda: self._on_preview(self._folder_name, self._photos),
                      ).pack(side="left", padx=2)
        ctk.CTkButton(btns, text="✏ Rename", width=82, height=24,
                      command=self._enter_rename,
                      ).pack(side="left", padx=(2, 6))

        names = ", ".join(p.path.name for p in self._photos[:5])
        if count > 5:
            names += f", … +{count - 5} more"
        ctk.CTkLabel(
            self, text=f"    {names}",
            text_color="gray", anchor="w",
            font=ctk.CTkFont(size=11),
        ).pack(fill="x", padx=8, pady=(0, 4))

        if self._suggestion and self._suggestion != self._folder_name:
            sug = ctk.CTkFrame(self, fg_color="#1b2e1b", corner_radius=4)
            sug.pack(fill="x", padx=8, pady=(0, 6))
            ctk.CTkLabel(
                sug,
                text=f'  💡 Remembered as:  "{self._suggestion}"',
                text_color="#81c784",
                font=ctk.CTkFont(size=11),
                anchor="w",
            ).pack(side="left", padx=6, pady=3, fill="x", expand=True)
            ctk.CTkButton(
                sug, text="Apply", width=56, height=22,
                fg_color="#2e7d32", hover_color="#1b5e20",
                command=self._apply_suggestion,
            ).pack(side="right", padx=6, pady=3)

    def _enter_rename(self):
        for w in self.winfo_children():
            w.destroy()

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=6)
        row.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(row, text="Rename folder to:",
                     font=ctk.CTkFont(size=11), text_color="gray",
                     ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 2))

        var = ctk.StringVar(value=self._folder_name)
        entry = ctk.CTkEntry(row, textvariable=var)
        entry.grid(row=1, column=0, sticky="ew", padx=(0, 6))
        entry.focus_set()
        entry.select_range(0, tk.END)

        ctk.CTkButton(row, text="Save", width=60, height=28,
                      fg_color="#2e7d32", hover_color="#1b5e20",
                      command=lambda: self._save_rename(var.get()),
                      ).grid(row=1, column=1, padx=2)
        ctk.CTkButton(row, text="Cancel", width=60, height=28,
                      fg_color="#555", command=self._rebuild,
                      ).grid(row=1, column=2, padx=2)

        entry.bind("<Return>", lambda _e: self._save_rename(var.get()))
        entry.bind("<Escape>", lambda _e: self._rebuild())

    def _save_rename(self, raw: str):
        new_name = _sanitize_name(raw)
        if not new_name or new_name == self._folder_name:
            self._rebuild()
            return
        old = self._folder_name
        self._folder_name = new_name
        self._suggestion  = None
        self._on_rename(old, new_name, self._photos)
        self._rebuild()

    def _apply_suggestion(self):
        if self._suggestion:
            old = self._folder_name
            self._folder_name = self._suggestion
            self._suggestion  = None
            self._on_rename(old, self._folder_name, self._photos)
            self._rebuild()


# ── Unsorted Review Dialog ────────────────────────────────────────────────────

class UnsortedReviewDialog(ctk.CTkToplevel):
    THUMB_PX = 160

    def __init__(self, parent, photos: list, known_folders: list[str], on_done):
        super().__init__(parent)
        self.title("Review Unsorted Photos")
        self.geometry("820x680")
        self.minsize(680, 520)
        self.grab_set()

        self._photos        = photos
        self._known_folders = sorted(known_folders)
        self._on_done       = on_done
        self._decisions: dict[int, str] = {}
        self._thumb_refs    = []
        self._current_idx   = 0

        self._build_ui()
        self._load_photo(0)

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))
        hdr.grid_columnconfigure(1, weight=1)
        self._hdr_label = ctk.CTkLabel(
            hdr, text="", font=ctk.CTkFont(size=14, weight="bold"), anchor="w"
        )
        self._hdr_label.grid(row=0, column=0, sticky="w")

        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=1, column=0, sticky="nsew", padx=16, pady=4)
        main.grid_columnconfigure(1, weight=1)
        main.grid_rowconfigure(0, weight=1)

        self._thumb_label = ctk.CTkLabel(main, text="", width=self.THUMB_PX, height=self.THUMB_PX)
        self._thumb_label.grid(row=0, column=0, padx=(0, 16), sticky="n", pady=8)

        info = ctk.CTkFrame(main, fg_color="#1a1f2e", corner_radius=8)
        info.grid(row=0, column=1, sticky="nsew", pady=8)
        info.grid_columnconfigure(0, weight=1)

        self._info_text = ctk.CTkLabel(
            info, text="", justify="left", anchor="nw",
            font=ctk.CTkFont(size=12), wraplength=380,
        )
        self._info_text.grid(row=0, column=0, sticky="nsew", padx=12, pady=10)

        # AI recommendation
        rec_frame = ctk.CTkFrame(info, fg_color="#12291f", corner_radius=6)
        rec_frame.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 4))
        ctk.CTkLabel(rec_frame, text="  💡 Suggested folder:",
                     text_color="#81c784", font=ctk.CTkFont(size=11, weight="bold"),
                     anchor="w").pack(fill="x", padx=6, pady=(6, 2))
        self._suggestion_label = ctk.CTkLabel(
            rec_frame, text="", text_color="#a5d6a7",
            font=ctk.CTkFont(size=12), anchor="w",
        )
        self._suggestion_label.pack(fill="x", padx=10, pady=(0, 6))

        # Confidence scores area
        self._scores_label = ctk.CTkLabel(
            info, text="", text_color="gray",
            font=ctk.CTkFont(size=11), anchor="w", justify="left",
        )
        self._scores_label.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 4))

        # Folder assignment row
        assign = ctk.CTkFrame(info, fg_color="transparent")
        assign.grid(row=3, column=0, sticky="ew", padx=10, pady=(4, 10))
        assign.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(assign, text="Move this photo to:",
                     font=ctk.CTkFont(size=11), text_color="gray",
                     anchor="w").grid(row=0, column=0, columnspan=2, sticky="w")

        self._folder_var = ctk.StringVar()
        self._folder_entry = ctk.CTkEntry(
            assign, textvariable=self._folder_var,
            placeholder_text="Type folder name or pick suggestion…",
        )
        self._folder_entry.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(2, 0))

        ctk.CTkButton(assign, text="Use Suggestion", width=120, height=28,
                      fg_color="#1565c0", hover_color="#0d47a1",
                      command=self._apply_suggestion).grid(row=1, column=1, pady=(2, 0))

        ctk.CTkLabel(assign, text="Or pick an existing folder:",
                     font=ctk.CTkFont(size=11), text_color="gray",
                     anchor="w").grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 2))
        self._folder_picker = ctk.CTkComboBox(
            assign,
            values=self._known_folders or ["(no folders yet)"],
            variable=self._folder_var,
            width=280,
        )
        self._folder_picker.grid(row=3, column=0, sticky="ew", pady=(0, 4))

        nav = ctk.CTkFrame(self, fg_color="transparent")
        nav.grid(row=2, column=0, sticky="ew", padx=16, pady=(4, 14))

        self._prev_btn = ctk.CTkButton(nav, text="◀ Previous", width=100,
                                       command=self._prev, state="disabled")
        self._prev_btn.pack(side="left", padx=4)

        self._skip_btn = ctk.CTkButton(nav, text="Skip", width=80, fg_color="#555",
                                       command=self._skip)
        self._skip_btn.pack(side="left", padx=4)

        ctk.CTkLabel(nav, text="", width=1).pack(side="left", expand=True)

        ctk.CTkButton(nav, text="Done — Apply All", width=150,
                      fg_color="#2e7d32", hover_color="#1b5e20",
                      command=self._finish).pack(side="right", padx=4)

        self._next_btn = ctk.CTkButton(nav, text="Assign & Next ▶", width=130,
                                       command=self._assign_and_next)
        self._next_btn.pack(side="right", padx=4)

    def _load_photo(self, idx: int):
        if idx < 0 or idx >= len(self._photos):
            return
        self._current_idx = idx
        photo = self._photos[idx]

        total = len(self._photos)
        self._hdr_label.configure(text=f"Unsorted photo {idx + 1} of {total} — {photo.path.name}")

        try:
            from src.thumb_cache import load_thumb
            from PIL import ImageOps
            img = load_thumb(photo.path)
            if img is None:
                raise ValueError
            s = min(img.size)
            w, h = img.size
            img = img.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2))
            img = img.resize((self.THUMB_PX, self.THUMB_PX), Image.LANCZOS)
            ctk_img = ctk.CTkImage(light_image=img, dark_image=img,
                                   size=(self.THUMB_PX, self.THUMB_PX))
            self._thumb_refs.append(ctk_img)
            self._thumb_label.configure(image=ctk_img, text="",
                                        width=self.THUMB_PX, height=self.THUMB_PX)
        except Exception:
            self._thumb_label.configure(image=None, text="[no preview]",
                                        width=self.THUMB_PX, height=self.THUMB_PX)

        lines = []
        if photo.date_taken:
            lines.append(f"📅  {photo.date_taken.strftime('%B %d, %Y  %H:%M')}")
        if photo.location_name:
            loc = photo.location_name
            if photo.country:
                loc += f", {photo.country}"
            lines.append(f"📍  {loc}")
        if photo.people:
            lines.append(f"👤  {', '.join(photo.people)}")
        if photo.scene_tags:
            lines.append(f"🏷   Scene: {', '.join(photo.scene_tags)}")
        if not lines:
            lines.append("No metadata detected for this photo.")
        self._info_text.configure(text="\n".join(lines))

        # Confidence scores
        if photo.scene_scores:
            score_lines = "  ".join(
                f"{label}: {score:.0%}"
                for label, score in sorted(photo.scene_scores.items(),
                                           key=lambda x: x[1], reverse=True)
            )
            self._scores_label.configure(text=f"Scene confidence: {score_lines}")
        else:
            self._scores_label.configure(text="")

        suggestion = self._compute_suggestion(photo)
        self._suggestion_label.configure(
            text=suggestion if suggestion else "Not enough info to suggest a folder."
        )

        prev_decision = self._decisions.get(idx, "")
        self._folder_var.set(prev_decision)

        self._prev_btn.configure(state="normal" if idx > 0 else "disabled")
        self._next_btn.configure(
            text="Assign & Next ▶" if idx < total - 1 else "Assign & Finish ▶"
        )

    def _compute_suggestion(self, photo) -> str:
        from src.organizer import _year_str, _sanitize
        year = _year_str(photo.date_taken)
        parts = []
        if photo.scene_tags:
            parts.append(photo.scene_tags[0])
        if photo.people:
            parts.append(" & ".join(sorted(photo.people)))
        if photo.location_name:
            parts.append(photo.location_name)
        if parts:
            return _sanitize(f"{' - '.join(parts)} {year}")
        if photo.date_taken:
            return _sanitize(f"Photos {photo.date_taken.strftime('%B %Y')}")
        return ""

    def _apply_suggestion(self):
        sug = self._suggestion_label.cget("text")
        if sug and "Not enough" not in sug:
            self._folder_var.set(sug)

    def _assign_and_next(self):
        name = _sanitize_name(self._folder_var.get())
        if name:
            self._decisions[self._current_idx] = name
        nxt = self._current_idx + 1
        if nxt < len(self._photos):
            self._load_photo(nxt)
        else:
            self._finish()

    def _skip(self):
        nxt = self._current_idx + 1
        if nxt < len(self._photos):
            self._load_photo(nxt)
        else:
            self._finish()

    def _prev(self):
        self._load_photo(self._current_idx - 1)

    def _finish(self):
        assigned = 0
        for idx, folder_name in self._decisions.items():
            if folder_name:
                self._photos[idx].assigned_folder = folder_name
                assigned += 1
        self._on_done(assigned)
        self.destroy()


# ── Person Photos Dialog ─────────────────────────────────────────────────────

class PersonPhotosDialog(ctk.CTkToplevel):
    THUMB_PX  = 110
    COLS      = 4
    MAX_SHOWN = 200

    def __init__(self, parent, name: str, recognized: list,
                 reference_paths: list[str], known_folders: list[str], on_move):
        super().__init__(parent)
        self.title(f"Person — {name}")
        self.geometry("780x620")
        self.minsize(600, 480)
        self.grab_set()

        self._name       = name
        self._recognized = recognized
        self._on_move    = on_move
        self._thumb_refs = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        tabs = ctk.CTkTabview(self)
        tabs.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 0))
        tabs.add("Recognized Photos")
        tabs.add("Reference Photos")

        self._build_recognized_tab(tabs.tab("Recognized Photos"), recognized)
        self._build_reference_tab(tabs.tab("Reference Photos"), reference_paths)

        move_bar = ctk.CTkFrame(self, fg_color="#1a1f2e")
        move_bar.grid(row=1, column=0, sticky="ew", padx=12, pady=(4, 4))
        move_bar.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(move_bar, text=f"Move all {len(recognized)} recognized photos to:",
                     font=ctk.CTkFont(size=12)).grid(row=0, column=0, padx=10, pady=10, sticky="w")

        self._folder_var = ctk.StringVar()
        ctk.CTkEntry(move_bar, textvariable=self._folder_var,
                     placeholder_text="Type new or existing folder name…",
                     ).grid(row=0, column=1, sticky="ew", padx=(0, 6), pady=10)

        ctk.CTkComboBox(
            move_bar,
            values=known_folders if known_folders else ["(analyse first)"],
            variable=self._folder_var,
            width=180,
        ).grid(row=0, column=2, padx=(0, 6), pady=10)

        ctk.CTkButton(
            move_bar, text="Move", width=80,
            fg_color="#2e7d32", hover_color="#1b5e20",
            command=self._do_move,
        ).grid(row=0, column=3, padx=(0, 10), pady=10)

        ctk.CTkButton(self, text="Close", width=100,
                      command=self.destroy).grid(row=2, column=0, pady=(2, 12))

    def _build_recognized_tab(self, tab, photos):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        shown    = photos[:self.MAX_SHOWN]
        overflow = len(photos) - len(shown)

        info = f"{len(photos)} photo{'s' if len(photos) != 1 else ''} recognized"
        if overflow:
            info += f"  (showing first {self.MAX_SHOWN})"
        ctk.CTkLabel(tab, text=info, text_color="gray",
                     font=ctk.CTkFont(size=11), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=4, pady=(4, 2))

        scroll = ctk.CTkScrollableFrame(tab)
        scroll.grid(row=1, column=0, sticky="nsew", padx=0, pady=0)

        for idx, photo in enumerate(shown):
            self._build_photo_cell(scroll, photo, idx // self.COLS, idx % self.COLS, show_folder=True)

    def _build_reference_tab(self, tab, ref_paths):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        if not ref_paths:
            ctk.CTkLabel(tab,
                         text="No reference photos saved.\nUse 'Detect Faces in Folder' to add them.",
                         text_color="gray", justify="left",
                         ).grid(row=0, column=0, padx=16, pady=24, sticky="w")
            return

        info = f"{len(ref_paths)} reference photo{'s' if len(ref_paths) != 1 else ''}"
        ctk.CTkLabel(tab, text=info, text_color="gray",
                     font=ctk.CTkFont(size=11), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=4, pady=(4, 2))

        scroll = ctk.CTkScrollableFrame(tab)
        scroll.grid(row=1, column=0, sticky="nsew", padx=0, pady=0)

        from src.models import PhotoMeta
        for idx, path_str in enumerate(ref_paths[:self.MAX_SHOWN]):
            dummy = type("_P", (), {"path": Path(path_str), "assigned_folder": None, "is_duplicate": False})()
            self._build_photo_cell(scroll, dummy, idx // self.COLS, idx % self.COLS, show_folder=False)

    def _build_photo_cell(self, parent, photo, row_i: int, col_i: int, show_folder: bool):
        from src.thumb_cache import load_thumb
        from PIL import ImageOps

        cell = ctk.CTkFrame(parent, fg_color="transparent")
        cell.grid(row=row_i, column=col_i, padx=5, pady=5, sticky="n")

        try:
            img = load_thumb(photo.path)
            if img is None:
                raise ValueError
            img = ImageOps.fit(img, (self.THUMB_PX, self.THUMB_PX), Image.LANCZOS)
            ctk_img = ctk.CTkImage(light_image=img, dark_image=img,
                                   size=(self.THUMB_PX, self.THUMB_PX))
            self._thumb_refs.append(ctk_img)
            ctk.CTkLabel(cell, image=ctk_img, text="").pack()
        except Exception:
            ctk.CTkLabel(cell, text="[error]",
                         width=self.THUMB_PX, height=self.THUMB_PX).pack()

        if show_folder and hasattr(photo, "assigned_folder") and photo.assigned_folder:
            ctk.CTkLabel(cell, text=photo.assigned_folder,
                         font=ctk.CTkFont(size=9), text_color="#64b5f6",
                         width=self.THUMB_PX, wraplength=self.THUMB_PX - 4).pack()

        ctk.CTkLabel(cell, text=photo.path.name,
                     font=ctk.CTkFont(size=9), text_color="gray",
                     width=self.THUMB_PX, wraplength=self.THUMB_PX - 4).pack()

    def _do_move(self):
        folder = _sanitize_name(self._folder_var.get())
        if not folder:
            messagebox.showinfo("No folder", "Enter or pick a folder name first.", parent=self)
            return
        confirm = messagebox.askyesno(
            "Confirm move",
            f"Move all {len(self._recognized)} photos featuring '{self._name}' to:\n\n"
            f"  {folder}\n\n"
            "This updates the preview only — files aren't moved until you click "
            "'Organise (Move Files)'.",
            parent=self,
        )
        if confirm:
            self._on_move(self._recognized, folder)
            self.destroy()


# ── Face Preview Dialog ───────────────────────────────────────────────────────

class FacePreviewDialog(ctk.CTkToplevel):
    COLS = 4

    def __init__(self, parent, source_folder: str, on_apply):
        super().__init__(parent)
        self.title("Detect & Name Faces")
        self.geometry("760x620")
        self.minsize(600, 480)
        self.grab_set()

        self._source_folder = source_folder
        self._on_apply      = on_apply
        self._clusters      = []
        self._name_vars: list[ctk.StringVar] = []
        self._thumb_refs    = []
        self._cancelled     = False

        self._build_ui()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 4))
        hdr.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(hdr, text="Detect & Name Faces",
                     font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, sticky="w")
        self._scan_btn = ctk.CTkButton(hdr, text="Scan Folder", width=130,
                                       command=self._start_scan)
        self._scan_btn.grid(row=0, column=2, sticky="e")

        ctk.CTkLabel(
            self, justify="left", text_color="gray",
            text="Scans up to 500 photos. Name the faces you recognise — unnamed clusters are ignored.",
            font=ctk.CTkFont(size=11),
        ).grid(row=1, column=0, sticky="w", padx=18, pady=(0, 4))

        self._scroll = ctk.CTkScrollableFrame(self)
        self._scroll.grid(row=2, column=0, sticky="nsew", padx=12, pady=4)

        prog_frame = ctk.CTkFrame(self, fg_color="transparent")
        prog_frame.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 4))
        prog_frame.grid_columnconfigure(0, weight=1)
        self._status_var = ctk.StringVar(value='Click "Scan Folder" to detect people.')
        ctk.CTkLabel(prog_frame, textvariable=self._status_var,
                     anchor="w", text_color="gray",
                     font=ctk.CTkFont(size=11)).grid(row=0, column=0, sticky="ew")
        self._progress = ctk.CTkProgressBar(prog_frame)
        self._progress.set(0)
        self._progress.grid(row=1, column=0, sticky="ew", pady=(2, 0))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.grid(row=4, column=0, sticky="ew", padx=16, pady=(4, 16))
        ctk.CTkButton(btn_row, text="Cancel", fg_color="#555", width=100,
                      command=self.destroy).pack(side="right", padx=4)
        self._apply_btn = ctk.CTkButton(
            btn_row, text="Save Named People",
            fg_color="#2e7d32", hover_color="#1b5e20", width=160,
            command=self._apply, state="disabled",
        )
        self._apply_btn.pack(side="right", padx=4)

    def _start_scan(self):
        if not self._source_folder or not Path(self._source_folder).is_dir():
            messagebox.showerror("No folder", "Select a source folder first.", parent=self)
            return

        self._scan_btn.configure(state="disabled")
        self._apply_btn.configure(state="disabled")
        self._cancelled = False
        self._clusters.clear()
        self._name_vars.clear()
        self._thumb_refs.clear()
        for w in self._scroll.winfo_children():
            w.destroy()
        self._progress.set(0)

        def run():
            from src.face_preview import scan_faces_in_folder
            clusters = scan_faces_in_folder(
                Path(self._source_folder),
                progress_cb=self._on_progress,
                cancelled_cb=lambda: self._cancelled,
            )
            self.after(0, lambda: self._on_scan_done(clusters))

        threading.Thread(target=run, daemon=True).start()

    def _on_progress(self, current: int, total: int, name: str):
        if total == 0:
            return
        pct = current / total
        self.after(0, lambda: (
            self._progress.set(pct),
            self._status_var.set(f"Scanning [{current}/{total}] — {name}"),
        ))

    def _on_scan_done(self, clusters):
        self._clusters = clusters
        self._scan_btn.configure(state="normal")
        self._progress.set(1)

        if not clusters:
            self._status_var.set("No faces found (need at least 2 photos of the same person).")
            return

        self._status_var.set(
            f"{len(clusters)} {'person' if len(clusters) == 1 else 'people'} detected. "
            "Type a name under each face you recognise."
        )
        self._build_grid()
        self._apply_btn.configure(state="normal")

    def _build_grid(self):
        for w in self._scroll.winfo_children():
            w.destroy()
        self._name_vars.clear()
        self._thumb_refs.clear()

        for idx, cluster in enumerate(self._clusters):
            self._build_face_card(cluster, idx // self.COLS, idx % self.COLS)

    def _build_face_card(self, cluster, row_i: int, col_i: int):
        import cv2
        from PIL import Image as PILImage

        card = ctk.CTkFrame(self._scroll, width=160)
        card.grid(row=row_i, column=col_i, padx=8, pady=8, sticky="n")

        if cluster.best_crop is not None:
            try:
                crop_rgb = cv2.cvtColor(cluster.best_crop, cv2.COLOR_BGR2RGB)
                pil_img  = PILImage.fromarray(crop_rgb).resize((110, 110))
                ctk_img  = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(110, 110))
                self._thumb_refs.append(ctk_img)
                ctk.CTkLabel(card, image=ctk_img, text="").pack(padx=8, pady=(8, 2))
            except Exception:
                ctk.CTkLabel(card, text="[no preview]", width=110, height=110).pack(padx=8, pady=(8, 2))
        else:
            ctk.CTkLabel(card, text="[no preview]", width=110, height=110).pack(padx=8, pady=(8, 2))

        count = cluster.photo_count
        ctk.CTkLabel(card, text=f"{count} photo{'s' if count != 1 else ''}",
                     text_color="gray", font=ctk.CTkFont(size=11)).pack()

        var = ctk.StringVar()
        self._name_vars.append(var)
        ctk.CTkEntry(card, textvariable=var, placeholder_text="Enter name…", width=130).pack(
            padx=8, pady=(4, 10)
        )

    def _apply(self):
        named = []
        for cluster, var in zip(self._clusters, self._name_vars):
            name = var.get().strip()
            if not name:
                continue
            ref_paths = list({str(inst.photo_path) for inst in cluster.instances})
            named.append({
                "name": name,
                "embeddings": [inst.embedding.tolist() for inst in cluster.instances],
                "reference_paths": ref_paths,
            })

        if not named:
            messagebox.showinfo("No names entered",
                                "Type a name under at least one face before saving.", parent=self)
            return

        save_cluster_embeddings(named)
        self._on_apply(named)
        self.destroy()


# ── Error Log Dialog ──────────────────────────────────────────────────────────

class ErrorLogDialog(ctk.CTkToplevel):
    def __init__(self, parent, errors: list[str], skipped: int):
        super().__init__(parent)
        self.title("Analysis Errors")
        self.geometry("620x420")
        self.minsize(500, 300)
        self.grab_set()

        ctk.CTkLabel(self, text=f"{len(errors)} error{'s' if len(errors) != 1 else ''}  ·  {skipped} file{'s' if skipped != 1 else ''} skipped (cached)",
                     font=ctk.CTkFont(size=13, weight="bold"), anchor="w",
                     ).pack(fill="x", padx=14, pady=(14, 4))

        txt_frame = ctk.CTkScrollableFrame(self)
        txt_frame.pack(fill="both", expand=True, padx=12, pady=4)

        if errors:
            for err in errors:
                ctk.CTkLabel(txt_frame, text=err, anchor="w",
                             text_color="#ef9a9a", font=ctk.CTkFont(size=11),
                             wraplength=560, justify="left",
                             ).pack(fill="x", padx=4, pady=1)
        else:
            ctk.CTkLabel(txt_frame, text="No errors — all files processed successfully.",
                         text_color="gray").pack(padx=4, pady=8)

        ctk.CTkButton(self, text="Close", width=100, command=self.destroy).pack(pady=(4, 12))


# ── Main App ──────────────────────────────────────────────────────────────────

class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Photo Organizer")
        self.geometry("1140x740")
        self.minsize(700, 500)

        self._settings = _load_settings()
        self._events: list[Event] = _events_from_settings(self._settings.get("events", []))
        if not self._events:
            self._events = list(DEFAULT_EVENTS)
        self._people: list[dict] = self._settings.get("people", [])
        self._photos = []
        self._cancelled = False
        self._worker: Optional[threading.Thread] = None
        self._analyzer: Optional[Analyzer] = None
        self._use_location_var = ctk.BooleanVar(value=self._settings.get("use_location", False))
        self._location_vars: dict[str, ctk.BooleanVar] = {}
        self._start_time: Optional[float] = None
        self._last_errors: list[str] = []
        self._last_skipped: int = 0
        self._preview_sort: str = "name_asc"    # current sort mode
        self._preview_filter: str = ""          # current text filter

        self._build_ui()

    # ── UI Construction ───────────────────────────────────────────────────────

    def _build_ui(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ── Left sidebar ───────────────────────────────────────────────────────
        sidebar_outer = ctk.CTkFrame(self, width=330, corner_radius=0)
        sidebar_outer.grid(row=0, column=0, sticky="nsew")
        sidebar_outer.grid_rowconfigure(0, weight=1)
        sidebar_outer.grid_columnconfigure(0, weight=1)
        sidebar_outer.grid_propagate(False)

        sidebar = ctk.CTkScrollableFrame(sidebar_outer, corner_radius=0)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(sidebar, text="Photo Organizer",
                     font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(18, 6), padx=16, anchor="w")

        # Source folder
        src_frame = ctk.CTkFrame(sidebar)
        src_frame.pack(fill="x", padx=12, pady=(0, 4))
        ctk.CTkLabel(src_frame, text="Source Folder",
                     font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=8, pady=(8, 2))
        self._src_var = ctk.StringVar()
        src_row = ctk.CTkFrame(src_frame, fg_color="transparent")
        src_row.pack(fill="x", padx=6, pady=(0, 8))
        self._src_entry = ctk.CTkEntry(src_row, textvariable=self._src_var,
                                        placeholder_text="Paste or browse…")
        self._src_entry.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._src_entry.bind("<FocusOut>", self._on_src_entry_changed)
        self._src_entry.bind("<Return>",   self._on_src_entry_changed)
        ctk.CTkButton(src_row, text="Browse", width=70,
                      command=self._browse_source).pack(side="left")

        # Destination folder
        dest_frame = ctk.CTkFrame(sidebar)
        dest_frame.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(dest_frame, text="Destination Folder",
                     font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=8, pady=(8, 2))

        parent_row = ctk.CTkFrame(dest_frame, fg_color="transparent")
        parent_row.pack(fill="x", padx=6)
        ctk.CTkLabel(parent_row, text="Parent:", width=48, anchor="w",
                     font=ctk.CTkFont(size=11), text_color="gray").pack(side="left")
        self._dest_parent_var = ctk.StringVar()
        ctk.CTkEntry(parent_row, textvariable=self._dest_parent_var, state="readonly",
                     placeholder_text="(same as source)").pack(side="left", fill="x", expand=True, padx=(0, 4))
        ctk.CTkButton(parent_row, text="Browse", width=62,
                      command=self._browse_dest).pack(side="left", padx=(0, 2))
        ctk.CTkButton(parent_row, text="✕", width=28, fg_color="#555",
                      command=self._clear_dest).pack(side="left")

        name_row = ctk.CTkFrame(dest_frame, fg_color="transparent")
        name_row.pack(fill="x", padx=6, pady=(4, 8))
        ctk.CTkLabel(name_row, text="Name:", width=48, anchor="w",
                     font=ctk.CTkFont(size=11), text_color="gray").pack(side="left")
        self._dest_name_var = ctk.StringVar(value="Organised Photos")
        ctk.CTkEntry(name_row, textvariable=self._dest_name_var).pack(side="left", fill="x", expand=True)

        # Tabs
        tabs = ctk.CTkTabview(sidebar)
        tabs.pack(fill="x", padx=12, pady=4)
        tabs.add("Events")
        tabs.add("People")
        tabs.add("Options")

        self._build_events_tab(tabs.tab("Events"))
        self._build_people_tab(tabs.tab("People"))
        self._build_options_tab(tabs.tab("Options"))

        # ── Action buttons — pinned ────────────────────────────────────────────
        btn_frame = ctk.CTkFrame(sidebar_outer, corner_radius=0)
        btn_frame.grid(row=1, column=0, sticky="ew")
        self._analyse_btn = ctk.CTkButton(btn_frame, text="Analyse Photos",
                                           command=self._start_analyse)
        self._analyse_btn.pack(fill="x", padx=12, pady=(8, 4))
        self._error_log_btn = ctk.CTkButton(
            btn_frame, text="⚠ View Errors",
            fg_color="#7f3800", hover_color="#bf360c",
            command=self._show_error_log, state="disabled",
        )
        self._error_log_btn.pack(fill="x", padx=12, pady=(0, 4))
        self._review_unsorted_btn = ctk.CTkButton(
            btn_frame, text="Review Unsorted Photos",
            fg_color="#e65100", hover_color="#bf360c",
            command=self._open_unsorted_review, state="disabled",
        )
        self._review_unsorted_btn.pack(fill="x", padx=12, pady=(0, 4))
        self._organise_btn = ctk.CTkButton(
            btn_frame, text="Organise (Move Files)",
            fg_color="#2e7d32", hover_color="#1b5e20",
            command=self._start_organise, state="disabled",
        )
        self._organise_btn.pack(fill="x", padx=12, pady=(0, 4))
        self._undo_btn = ctk.CTkButton(
            btn_frame, text="↩ Undo Last Organise",
            fg_color="#4a148c", hover_color="#311b92",
            command=self._undo_organize, state="disabled",
        )
        self._undo_btn.pack(fill="x", padx=12, pady=(0, 4))
        self._cancel_btn = ctk.CTkButton(
            btn_frame, text="Cancel",
            fg_color="#7f0000", hover_color="#b71c1c",
            command=self._cancel, state="disabled",
        )
        self._cancel_btn.pack(fill="x", padx=12, pady=(0, 8))

        # Check for existing undo log
        from src.undo_log import load_moves
        if load_moves():
            self._undo_btn.configure(state="normal")

        # ── Right panel ─────────────────────────────────────────────────────────
        right = ctk.CTkFrame(self, corner_radius=0)
        right.grid(row=0, column=1, sticky="nsew", padx=0)
        right.grid_columnconfigure(0, weight=1)

        # Header + sort/filter bar
        hdr_row = ctk.CTkFrame(right, fg_color="transparent")
        hdr_row.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 2))
        hdr_row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hdr_row, text="Organisation Preview",
                     font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, sticky="w")

        sort_row = ctk.CTkFrame(right, fg_color="transparent")
        sort_row.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 4))

        ctk.CTkLabel(sort_row, text="Sort:", font=ctk.CTkFont(size=11),
                     text_color="gray").pack(side="left")
        self._sort_var = ctk.StringVar(value="Name (A→Z)")
        ctk.CTkOptionMenu(
            sort_row,
            values=["Name (A→Z)", "Name (Z→A)", "Count (most)", "Count (least)"],
            variable=self._sort_var,
            width=140,
            command=self._on_sort_change,
        ).pack(side="left", padx=(4, 14))

        ctk.CTkLabel(sort_row, text="Filter:", font=ctk.CTkFont(size=11),
                     text_color="gray").pack(side="left")
        self._filter_var = ctk.StringVar()
        self._filter_var.trace_add("write", self._on_filter_change)
        ctk.CTkEntry(sort_row, textvariable=self._filter_var,
                     placeholder_text="folder name…", width=160).pack(side="left", padx=4)
        ctk.CTkButton(sort_row, text="✕", width=28, fg_color="#555",
                      command=lambda: self._filter_var.set("")).pack(side="left")

        # Location filter
        self._loc_filter_frame = ctk.CTkFrame(right, fg_color="#1e2a38")
        self._loc_filter_frame.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 4))
        self._loc_filter_frame.grid_columnconfigure(0, weight=1)
        self._loc_filter_frame.grid_remove()

        right.grid_rowconfigure(3, weight=1)
        tree_frame = ctk.CTkScrollableFrame(right)
        tree_frame.grid(row=3, column=0, sticky="nsew", padx=12, pady=(0, 4))
        tree_frame.grid_columnconfigure(0, weight=1)
        self._tree_frame = tree_frame
        self._tree_labels: list[ctk.CTkLabel] = []

        # Status / progress bar
        status_frame = ctk.CTkFrame(self, corner_radius=0)
        status_frame.grid(row=1, column=0, columnspan=2, sticky="ew")
        status_frame.grid_columnconfigure(0, weight=1)

        row0 = ctk.CTkFrame(status_frame, fg_color="transparent")
        row0.grid(row=0, column=0, sticky="ew", padx=14, pady=(6, 0))
        row0.grid_columnconfigure(0, weight=1)
        self._status_var = ctk.StringVar(value="Select a source folder to begin.")
        ctk.CTkLabel(row0, textvariable=self._status_var, anchor="w",
                     font=ctk.CTkFont(size=12)).grid(row=0, column=0, sticky="ew")
        self._started_var = ctk.StringVar(value="")
        ctk.CTkLabel(row0, textvariable=self._started_var, anchor="e",
                     text_color="gray", font=ctk.CTkFont(size=11),
                     ).grid(row=0, column=1, sticky="e", padx=(10, 0))

        self._progress = ctk.CTkProgressBar(status_frame)
        self._progress.set(0)
        self._progress.grid(row=1, column=0, sticky="ew", padx=14, pady=(3, 0))

        self._timing_var = ctk.StringVar(value="")
        ctk.CTkLabel(status_frame, textvariable=self._timing_var, anchor="w",
                     text_color="gray", font=ctk.CTkFont(size=11),
                     ).grid(row=2, column=0, sticky="ew", padx=14, pady=(2, 6))

    def _build_events_tab(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        self._events_listbox = tk.Listbox(tab, bg="#2b2b2b", fg="white",
                                           selectbackground="#1f6aa5", height=14,
                                           font=("Segoe UI", 11))
        self._events_listbox.grid(row=0, column=0, columnspan=2, sticky="nsew", padx=4, pady=4)
        self._refresh_events_list()

        ctk.CTkButton(tab, text="+ Add", width=80,
                      command=self._add_event).grid(row=1, column=0, sticky="w", padx=4, pady=4)
        ctk.CTkButton(tab, text="Remove", width=80,
                      command=self._remove_event).grid(row=1, column=1, sticky="e", padx=4, pady=4)

    def _build_people_tab(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        self._people_listbox = tk.Listbox(tab, bg="#2b2b2b", fg="white",
                                           selectbackground="#1f6aa5", height=10,
                                           font=("Segoe UI", 11))
        self._people_listbox.grid(row=0, column=0, columnspan=2, sticky="nsew", padx=4, pady=4)
        self._refresh_people_list()

        ctk.CTkButton(tab, text="+ Add Person", width=100,
                      command=self._add_person).grid(row=1, column=0, sticky="w", padx=4, pady=4)
        ctk.CTkButton(tab, text="Remove", width=80,
                      command=self._remove_person).grid(row=1, column=1, sticky="e", padx=4, pady=4)

        ctk.CTkLabel(tab, text="Add reference photos, or use\n\"Detect Faces\" to scan your folder.",
                     justify="left", text_color="gray").grid(row=2, column=0, columnspan=2,
                                                              padx=4, pady=4, sticky="w")

        self._detect_faces_btn = ctk.CTkButton(
            tab, text="Detect Faces in Folder",
            fg_color="#1565c0", hover_color="#0d47a1",
            command=self._open_face_preview,
        )
        self._detect_faces_btn.grid(row=3, column=0, columnspan=2, sticky="ew", padx=4, pady=(4, 2))

        self._view_person_photos_btn = ctk.CTkButton(
            tab, text="View Recognized Photos",
            fg_color="#4a148c", hover_color="#311b92",
            command=self._open_person_photos, state="disabled",
        )
        self._view_person_photos_btn.grid(row=4, column=0, columnspan=2, sticky="ew", padx=4, pady=(2, 2))

        self._merge_people_btn = ctk.CTkButton(
            tab, text="Merge Two People",
            fg_color="#37474f", hover_color="#263238",
            command=self._merge_people,
        )
        self._merge_people_btn.grid(row=5, column=0, columnspan=2, sticky="ew", padx=4, pady=(2, 2))

        self._rebuild_faces_btn = ctk.CTkButton(tab, text="Rebuild Face Index",
                                                 command=self._rebuild_faces)
        self._rebuild_faces_btn.grid(row=6, column=0, columnspan=2, sticky="ew", padx=4, pady=(2, 4))

        self._people_listbox.bind("<<ListboxSelect>>", self._on_person_select)

    def _build_options_tab(self, tab):
        # ── Variable initialisation ──
        self._use_faces_var             = ctk.BooleanVar(value=self._settings.get("use_faces",             False))
        self._use_scene_var             = ctk.BooleanVar(value=self._settings.get("use_scene",             False))
        self._use_people_var            = ctk.BooleanVar(value=self._settings.get("use_people",            False))
        self._use_video_with_photos_var = ctk.BooleanVar(value=self._settings.get("use_video_with_photos", False))
        self._year_prefix_var           = ctk.BooleanVar(value=self._settings.get("year_prefix",           True))
        self._sub_events_var            = ctk.BooleanVar(value=self._settings.get("sub_events",            False))
        self._batch_rename_var          = ctk.BooleanVar(value=self._settings.get("batch_rename",          False))
        self._detect_dupes_var          = ctk.BooleanVar(value=self._settings.get("detect_duplicates",     False))
        self._incremental_scan_var      = ctk.BooleanVar(value=self._settings.get("incremental_scan",      True))
        self._face_threshold_var        = ctk.DoubleVar( value=self._settings.get("face_threshold",        _DEFAULT_THRESHOLD))
        self._parallel_workers_var      = ctk.IntVar(    value=self._settings.get("parallel_workers",      4))

        gran_saved = self._settings.get("location_granularity", GRANULARITY_CITY)
        self._loc_granularity_var = ctk.StringVar(
            value=_GRAN_LABELS.get(gran_saved, _GRAN_LABELS[GRANULARITY_CITY])
        )

        # ── Scrollable content ──
        scroll = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        def section(text):
            ctk.CTkLabel(scroll, text=text, font=ctk.CTkFont(weight="bold"),
                         anchor="w", text_color="#64b5f6",
                         ).pack(fill="x", padx=8, pady=(10, 2))

        def cb(text, var):
            ctk.CTkCheckBox(scroll, text=text, variable=var).pack(anchor="w", padx=8, pady=2)

        # Analysis
        section("Analysis")
        cb("Enable face recognition",              self._use_faces_var)
        cb("Enable scene/context analysis (CLIP)", self._use_scene_var)
        cb("Incremental scan (skip unchanged files)", self._incremental_scan_var)
        cb("Detect & mark duplicate photos",       self._detect_dupes_var)

        # Face threshold
        t_row = ctk.CTkFrame(scroll, fg_color="transparent")
        t_row.pack(fill="x", padx=8, pady=(4, 2))
        ctk.CTkLabel(t_row, text="Face match threshold:", anchor="w",
                     width=160, font=ctk.CTkFont(size=12)).pack(side="left")
        self._thresh_display = ctk.CTkLabel(
            t_row, text=f"{self._face_threshold_var.get():.2f}", width=38,
        )
        self._thresh_display.pack(side="right")
        ctk.CTkSlider(
            t_row, from_=0.20, to=0.80, number_of_steps=60,
            variable=self._face_threshold_var,
            command=lambda v: self._thresh_display.configure(text=f"{float(v):.2f}"),
        ).pack(side="left", fill="x", expand=True, padx=4)

        # Workers
        w_row = ctk.CTkFrame(scroll, fg_color="transparent")
        w_row.pack(fill="x", padx=8, pady=(2, 6))
        ctk.CTkLabel(w_row, text="Parallel workers:", anchor="w",
                     width=160, font=ctk.CTkFont(size=12)).pack(side="left")
        self._workers_str_var = ctk.StringVar(value=str(self._parallel_workers_var.get()))
        ctk.CTkOptionMenu(
            w_row, values=["1", "2", "4", "6", "8"],
            variable=self._workers_str_var,
            command=lambda v: self._parallel_workers_var.set(int(v)),
            width=70,
        ).pack(side="left", padx=4)

        # Organisation
        section("Organisation")
        cb("Sort by location",                      self._use_location_var)
        cb("Use people names in folder names",      self._use_people_var)
        cb("Year first  (2024 - Christmas)",        self._year_prefix_var)
        cb("Sub-folders for multi-day events",      self._sub_events_var)
        cb("Organise videos with photos",           self._use_video_with_photos_var)

        # Location granularity
        g_row = ctk.CTkFrame(scroll, fg_color="transparent")
        g_row.pack(fill="x", padx=8, pady=(2, 6))
        ctk.CTkLabel(g_row, text="Location detail:", anchor="w",
                     width=120, font=ctk.CTkFont(size=12)).pack(side="left")
        ctk.CTkOptionMenu(
            g_row,
            values=list(_GRAN_LABELS.values()),
            variable=self._loc_granularity_var,
            width=160,
        ).pack(side="left", padx=4)

        # Files
        section("Files")
        cb("Rename files to date (2024-06-15_original.jpg)", self._batch_rename_var)

        # Settings
        section("Settings")
        s_row = ctk.CTkFrame(scroll, fg_color="transparent")
        s_row.pack(fill="x", padx=8, pady=(2, 2))
        ctk.CTkButton(s_row, text="Export Settings", width=130,
                      command=self._export_settings).pack(side="left", padx=(0, 4))
        ctk.CTkButton(s_row, text="Import Settings", width=130,
                      command=self._import_settings).pack(side="left")

        # Profiles
        p_row = ctk.CTkFrame(scroll, fg_color="transparent")
        p_row.pack(fill="x", padx=8, pady=(4, 8))
        ctk.CTkLabel(p_row, text="Profile:", width=60, anchor="w",
                     font=ctk.CTkFont(size=12)).pack(side="left")
        self._profile_name_var = ctk.StringVar(
            value=self._settings.get("current_profile", "Default")
        )
        ctk.CTkEntry(p_row, textvariable=self._profile_name_var, width=110).pack(side="left", padx=4)
        ctk.CTkButton(p_row, text="Save", width=60,
                      command=self._save_profile).pack(side="left", padx=(0, 4))
        ctk.CTkButton(p_row, text="Load", width=60,
                      command=self._load_profile).pack(side="left")

    # ── Event management ──────────────────────────────────────────────────────

    def _refresh_events_list(self):
        self._events_listbox.delete(0, tk.END)
        for e in self._events:
            yr = f" {e.year}" if e.year else ""
            self._events_listbox.insert(
                tk.END, f"{e.name}{yr}  ({e.start_month}/{e.start_day} – {e.end_month}/{e.end_day})")

    def _add_event(self):
        dlg = AddEventDialog(self)
        self.wait_window(dlg)
        if dlg.result:
            self._events.append(dlg.result)
            self._refresh_events_list()
            self._persist_settings()

    def _remove_event(self):
        sel = self._events_listbox.curselection()
        if sel:
            self._events.pop(sel[0])
            self._refresh_events_list()
            self._persist_settings()

    # ── People management ─────────────────────────────────────────────────────

    def _refresh_people_list(self):
        self._people_listbox.delete(0, tk.END)
        for p in self._people:
            n_refs     = len(p.get("reference_paths", []))
            n_detected = sum(1 for ph in self._photos if p["name"] in ph.people)
            refs_str   = f"{n_refs} ref photo{'s' if n_refs != 1 else ''}"
            det_str    = f"  •  {n_detected} detected" if n_detected else ""
            self._people_listbox.insert(tk.END, f"{p['name']}   ({refs_str}{det_str})")

    def _add_person(self):
        dlg = AddPersonDialog(self)
        self.wait_window(dlg)
        if dlg.result:
            self._people.append(dlg.result)
            self._refresh_people_list()
            self._persist_settings()

    def _remove_person(self):
        sel = self._people_listbox.curselection()
        if sel:
            self._people.pop(sel[0])
            self._refresh_people_list()
            self._persist_settings()

    def _merge_people(self):
        if len(self._people) < 2:
            messagebox.showinfo("Not enough people",
                                "You need at least two people entries to merge.", parent=self)
            return
        dlg = MergePersonDialog(self, self._people)
        self.wait_window(dlg)
        if not dlg.result:
            return
        idx_a, idx_b, merged_name = dlg.result
        # Merge b's data into a, then rename a and remove b
        person_a = self._people[idx_a]
        person_b = self._people[idx_b]
        combined_refs = list(set(
            person_a.get("reference_paths", []) + person_b.get("reference_paths", [])
        ))
        person_a["name"]            = merged_name
        person_a["reference_paths"] = combined_refs
        # Merge in photo detections
        for photo in self._photos:
            if person_b["name"] in photo.people and merged_name not in photo.people:
                photo.people.append(merged_name)
            if person_b["name"] in photo.people:
                photo.people.remove(person_b["name"])
        self._people.pop(idx_b)
        # Re-merge embeddings
        from src.face_handler import load_embeddings, save_embeddings
        db = load_embeddings()
        old_vecs = db.pop(person_b["name"], [])
        db.setdefault(merged_name, []).extend(old_vecs)
        save_embeddings(db)
        self._refresh_people_list()
        self._persist_settings()
        self._set_status(f"Merged '{person_b['name']}' into '{merged_name}'.")

    def _rebuild_faces(self):
        if not self._people:
            messagebox.showinfo("No people", "Add people with reference photos first.")
            return
        self._set_status("Building face index… (this may take a minute)")
        self._set_busy(True)

        def run():
            db = build_embeddings(self._people)
            save_embeddings(db)
            self.after(0, lambda: (
                self._set_status(
                    f"Face index built — {sum(len(v) for v in db.values())} embeddings for {len(db)} people."
                ),
                self._set_busy(False),
            ))

        threading.Thread(target=run, daemon=True).start()

    def _open_face_preview(self):
        src = self._src_var.get().strip()
        if not src or not Path(src).is_dir():
            messagebox.showerror("No folder",
                                 "Select a source folder first so the app knows where to scan.",
                                 parent=self)
            return
        FacePreviewDialog(self, src, self._on_face_preview_apply)

    def _on_face_preview_apply(self, named: list[dict]):
        added = 0
        existing_map = {p["name"]: p for p in self._people}
        for item in named:
            name      = item["name"]
            new_paths = item.get("reference_paths", [])
            if name not in existing_map:
                self._people.append({"name": name, "reference_paths": new_paths})
                existing_map[name] = self._people[-1]
                added += 1
            else:
                existing  = existing_map[name]
                combined  = list(set(existing.get("reference_paths", []) + new_paths))
                existing["reference_paths"] = combined
        self._refresh_people_list()
        self._persist_settings()
        self._set_status(
            f"Saved {len(named)} face {'cluster' if len(named) == 1 else 'clusters'}. "
            f"Added {added} new {'person' if added == 1 else 'people'} to the list."
        )

    def _on_person_select(self, _event=None):
        sel = self._people_listbox.curselection()
        if not sel:
            self._view_person_photos_btn.configure(state="disabled")
            return
        name = self._people[sel[0]]["name"]
        has_detected = any(name in ph.people for ph in self._photos)
        self._view_person_photos_btn.configure(
            state="normal" if has_detected else "disabled"
        )

    def _open_person_photos(self):
        sel = self._people_listbox.curselection()
        if not sel:
            return
        person  = self._people[sel[0]]
        name    = person["name"]
        matched = [ph for ph in self._photos if name in ph.people]
        if not matched:
            messagebox.showinfo("No photos found",
                                f"No photos with {name} were found in the last analysis.\n"
                                "Run Analyse Photos first.", parent=self)
            return
        known_folders = [f for f in self._folder_summary(self._photos) if f != "Unsorted"]
        PersonPhotosDialog(self, name, matched, person.get("reference_paths", []),
                           known_folders, self._on_person_photos_move)

    def _on_person_photos_move(self, photos: list, new_folder: str):
        for photo in photos:
            photo.assigned_folder = new_folder
        self._build_preview(self._photos)
        self._set_status(f"Moved {len(photos)} photos to '{new_folder}'.")

    # ── Source folder ─────────────────────────────────────────────────────────

    def _on_src_entry_changed(self, _event=None):
        """Accept a typed/pasted path in the source entry."""
        val = self._src_var.get().strip().strip('"')
        if val and Path(val).is_dir():
            self._apply_source_folder(val)

    def _browse_source(self):
        folder = filedialog.askdirectory(title="Select your photo folder")
        if folder:
            self._apply_source_folder(folder)

    def _apply_source_folder(self, folder: str):
        folder_path = Path(folder)
        subdirs_with_photos = [
            d for d in folder_path.iterdir()
            if d.is_dir() and any(
                f.suffix.lower() in {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".bmp",
                                     ".tiff", ".tif"}
                for f in d.iterdir() if f.is_file()
            )
        ]
        if subdirs_with_photos:
            proceed = messagebox.askyesno(
                "Already organised folder detected",
                f'"{folder_path.name}" appears to already contain organised sub-folders '
                f'({len(subdirs_with_photos)} found, e.g. "{subdirs_with_photos[0].name}").\n\n'
                "Re-organising will scan all photos inside those sub-folders.\n\n"
                "Do you want to continue?",
                icon="warning",
            )
            if not proceed:
                return

        self._src_var.set(folder)
        self._dest_name_var.set(f"{folder_path.name} - Organised")
        self._organise_btn.configure(state="disabled")
        self._photos.clear()
        self._clear_preview()
        self._set_status(f"Folder selected: {folder}")

    def _browse_dest(self):
        folder = filedialog.askdirectory(title="Select destination parent folder")
        if folder:
            self._dest_parent_var.set(folder)

    def _clear_dest(self):
        self._dest_parent_var.set("")

    # ── Analysis ──────────────────────────────────────────────────────────────

    def _start_analyse(self):
        src = self._src_var.get().strip()
        if not src or not Path(src).is_dir():
            messagebox.showerror("No folder", "Please select a valid source folder first.")
            return
        self._cancelled    = False
        self._last_errors  = []
        self._last_skipped = 0
        self._start_time   = time.monotonic()
        self._set_busy(True)
        self._organise_btn.configure(state="disabled")
        self._review_unsorted_btn.configure(state="disabled", text="Review Unsorted Photos")
        self._error_log_btn.configure(state="disabled", text="⚠ View Errors")
        self._clear_preview()
        self._set_status("Scanning folder…")
        self._started_var.set(f"Started: {datetime.now().strftime('%I:%M:%S %p')}")
        self._timing_var.set("")
        self._progress.set(0)

        gran_label = self._loc_granularity_var.get()
        granularity = _GRAN_FROM_LABEL.get(gran_label, GRANULARITY_CITY)

        def run():
            analyzer = Analyzer(
                source=Path(src),
                events=self._events,
                use_faces=self._use_faces_var.get(),
                use_scene=self._use_scene_var.get(),
                use_location=self._use_location_var.get(),
                use_people=self._use_people_var.get(),
                use_video_with_photos=self._use_video_with_photos_var.get(),
                year_prefix=self._year_prefix_var.get(),
                sub_events=self._sub_events_var.get(),
                face_threshold=self._face_threshold_var.get(),
                location_granularity=granularity,
                detect_duplicates=self._detect_dupes_var.get(),
                use_incremental=self._incremental_scan_var.get(),
                parallel_workers=self._parallel_workers_var.get(),
                progress_cb=self._on_progress,
                cancelled_cb=lambda: self._cancelled,
            )
            photos = analyzer.scan()
            self.after(0, lambda: self._set_status(f"Analysing {len(photos)} photos…"))
            photos = analyzer.analyse_all(photos)
            self.after(0, lambda: self._on_analyse_done(analyzer, photos))

        self._worker = threading.Thread(target=run, daemon=True)
        self._worker.start()

    def _on_progress(self, current: int, total: int, name: str):
        if total == 0:
            return
        pct     = current / total
        elapsed = time.monotonic() - self._start_time if self._start_time else 0

        if current > 0 and elapsed > 0:
            rate      = current / elapsed
            remaining = total - current
            eta       = remaining / rate
            timing    = (
                f"Elapsed: {_fmt_time(elapsed)}  |  "
                f"ETA: {_fmt_time(eta)}  |  "
                f"{rate:.1f} photos/s"
            )
        else:
            timing = f"Elapsed: {_fmt_time(elapsed)}"

        status = f"[{current} / {total}]  {name}"

        self.after(0, lambda p=pct, s=status, t=timing: (
            self._progress.set(p),
            self._status_var.set(s),
            self._timing_var.set(t),
        ))

    def _on_analyse_done(self, analyzer: "Analyzer", photos):
        self._photos       = photos
        self._analyzer     = analyzer
        self._last_errors  = analyzer.errors
        self._last_skipped = analyzer.skipped_count
        self._set_busy(False)
        self._progress.set(1)

        locations = sorted({p.location_name for p in photos if p.location_name})
        self._build_location_filter(locations)
        self._build_preview(photos)
        self._organise_btn.configure(state="normal")

        # Unsorted button
        unsorted_count = sum(1 for p in photos if p.assigned_folder == "Unsorted")
        if unsorted_count:
            self._review_unsorted_btn.configure(
                state="normal", text=f"Review Unsorted Photos ({unsorted_count})",
            )
        else:
            self._review_unsorted_btn.configure(state="disabled", text="Review Unsorted Photos")

        # Error log button
        if self._last_errors:
            self._error_log_btn.configure(
                state="normal",
                text=f"⚠ View Errors ({len(self._last_errors)})",
            )

        # Duplicate count
        dup_count = sum(1 for p in photos if p.is_duplicate)

        elapsed = time.monotonic() - self._start_time if self._start_time else 0
        summary = self._folder_summary(photos)
        status  = (
            f"Analysis complete in {_fmt_time(elapsed)} — "
            f"{len(photos)} photos in {len(summary)} folders."
        )
        if self._last_skipped:
            status += f"  {self._last_skipped} cached."
        if unsorted_count:
            status += f"  ⚠ {unsorted_count} unsorted."
        if dup_count:
            status += f"  {dup_count} duplicate{'s' if dup_count != 1 else ''} found."
        self._set_status(status)
        self._timing_var.set(
            f"Finished at {datetime.now().strftime('%I:%M:%S %p')}  |  Total time: {_fmt_time(elapsed)}"
        )

    def _open_unsorted_review(self):
        unsorted = [p for p in self._photos if p.assigned_folder == "Unsorted"]
        if not unsorted:
            return
        known = [f for f in self._folder_summary(self._photos) if f != "Unsorted"]
        UnsortedReviewDialog(self, unsorted, known, self._on_unsorted_review_done)

    def _on_unsorted_review_done(self, assigned_count: int):
        self._build_preview(self._photos)
        remaining = sum(1 for p in self._photos if p.assigned_folder == "Unsorted")
        if remaining:
            self._review_unsorted_btn.configure(
                state="normal", text=f"Review Unsorted Photos ({remaining})",
            )
        else:
            self._review_unsorted_btn.configure(state="disabled", text="Review Unsorted Photos")
        self._set_status(
            f"Unsorted review done — {assigned_count} photo{'s' if assigned_count != 1 else ''} assigned."
            + (f"  {remaining} still unsorted." if remaining else "")
        )

    def _show_error_log(self):
        ErrorLogDialog(self, self._last_errors, self._last_skipped)

    # ── Location filter ───────────────────────────────────────────────────────

    def _build_location_filter(self, locations: list[str]):
        for w in self._loc_filter_frame.winfo_children():
            w.destroy()
        self._location_vars.clear()

        header = ctk.CTkFrame(self._loc_filter_frame, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 2))
        header.grid_columnconfigure(1, weight=1)

        ctk.CTkCheckBox(
            header,
            text="Include location in folder names",
            variable=self._use_location_var,
            font=ctk.CTkFont(weight="bold"),
            command=self._apply_location_filter,
        ).grid(row=0, column=0, sticky="w")

        sel_frame = ctk.CTkFrame(header, fg_color="transparent")
        sel_frame.grid(row=0, column=1, sticky="e")
        ctk.CTkButton(sel_frame, text="All", width=48, height=24,
                      command=lambda: self._set_all_locations(True)).pack(side="left", padx=2)
        ctk.CTkButton(sel_frame, text="None", width=48, height=24,
                      command=lambda: self._set_all_locations(False)).pack(side="left", padx=2)

        if not locations:
            ctk.CTkLabel(
                self._loc_filter_frame,
                text="  No GPS-tagged photos found — location sorting unavailable.",
                text_color="gray", font=ctk.CTkFont(size=11),
            ).grid(row=1, column=0, sticky="w", padx=8, pady=(0, 6))
            self._loc_filter_frame.grid()
            return

        cb_frame = ctk.CTkScrollableFrame(self._loc_filter_frame, height=80, fg_color="transparent")
        cb_frame.grid(row=1, column=0, sticky="ew", padx=8, pady=(2, 6))

        cols = 3
        for idx, loc in enumerate(sorted(locations)):
            var = ctk.BooleanVar(value=True)
            self._location_vars[loc] = var
            ctk.CTkCheckBox(
                cb_frame, text=loc, variable=var,
                font=ctk.CTkFont(size=11),
                command=self._apply_location_filter,
            ).grid(row=idx // cols, column=idx % cols, sticky="w", padx=6, pady=2)

        self._loc_filter_frame.grid()

    def _set_all_locations(self, value: bool):
        for var in self._location_vars.values():
            var.set(value)
        self._apply_location_filter()

    def _apply_location_filter(self):
        if not self._photos or self._analyzer is None:
            return
        use_loc  = self._use_location_var.get()
        included = (
            {loc for loc, var in self._location_vars.items() if var.get()}
            if use_loc and self._location_vars
            else None
        )
        self._analyzer.reassign_folders(self._photos, use_location=use_loc, included_locations=included)
        self._build_preview(self._photos)

    # ── Preview ───────────────────────────────────────────────────────────────

    def _folder_summary(self, photos) -> dict[str, list]:
        buckets: dict[str, list] = {}
        for p in photos:
            folder = p.assigned_folder or "Unsorted"
            buckets.setdefault(folder, []).append(p)
        return dict(sorted(buckets.items()))

    def _clear_preview(self):
        for w in self._tree_frame.winfo_children():
            w.destroy()
        self._tree_labels.clear()
        self._loc_filter_frame.grid_remove()

    def _on_sort_change(self, _value: str = ""):
        if self._photos:
            self._build_preview(self._photos)

    def _on_filter_change(self, *_):
        if self._photos:
            self._build_preview(self._photos)

    def _build_preview(self, photos):
        self._clear_preview()
        from src.folder_memory import get_suggestion
        summary    = self._folder_summary(photos)
        sort_mode  = self._sort_var.get()
        filt       = self._filter_var.get().lower()

        # Sort
        items = list(summary.items())
        if sort_mode == "Name (Z→A)":
            items.sort(key=lambda x: x[0], reverse=True)
        elif sort_mode == "Count (most)":
            items.sort(key=lambda x: len(x[1]), reverse=True)
        elif sort_mode == "Count (least)":
            items.sort(key=lambda x: len(x[1]))
        # else: Name (A→Z) is default (already sorted from folder_summary)

        # Filter
        if filt:
            items = [(name, ps) for name, ps in items if filt in name.lower()]

        for folder, folder_photos in items:
            suggestion = get_suggestion(folder)
            card = FolderCard(
                self._tree_frame,
                folder_name=folder,
                photos=folder_photos,
                on_rename=self._on_folder_rename,
                on_preview=self._on_preview_photos,
                suggestion=suggestion,
            )
            card.pack(fill="x", padx=4, pady=3)

    def _on_folder_rename(self, old_name: str, new_name: str, photos: list):
        from src.folder_memory import add_rename
        for photo in photos:
            photo.assigned_folder = new_name
        add_rename(old_name, new_name)

    def _on_preview_photos(self, folder_name: str, photos: list):
        PhotosPreviewDialog(self, folder_name, photos)

    # ── Organise (move) ───────────────────────────────────────────────────────

    def _start_organise(self):
        if not self._photos:
            return
        src            = Path(self._src_var.get())
        dest_parent_str = self._dest_parent_var.get().strip()
        dest_parent    = Path(dest_parent_str) if dest_parent_str else src.parent
        dest_name      = _sanitize_name(self._dest_name_var.get().strip()) or f"{src.name} - Organised"
        dest_root      = dest_parent / dest_name

        skip_dupes  = self._detect_dupes_var.get()
        rename_files = self._batch_rename_var.get()

        dup_count = sum(1 for p in self._photos if p.is_duplicate)
        msg = f"This will MOVE {len(self._photos)} photos into:\n\n{dest_root}\n\nThis cannot be undone easily."
        if skip_dupes and dup_count:
            msg += f"\n\n{dup_count} duplicate{'s' if dup_count != 1 else ''} will be skipped."
        if rename_files:
            msg += "\n\nFiles will be renamed to include their date."
        msg += "\n\nContinue?"

        if not messagebox.askyesno("Confirm move", msg):
            return

        self._cancelled  = False
        self._start_time = time.monotonic()
        self._set_busy(True)
        self._set_status("Moving files…")
        self._started_var.set(f"Started: {datetime.now().strftime('%I:%M:%S %p')}")
        self._timing_var.set("")
        self._progress.set(0)

        def run():
            analyzer = Analyzer(
                source=src,
                events=self._events,
                use_faces=False,
                use_scene=False,
                year_prefix=self._year_prefix_var.get(),
                sub_events=self._sub_events_var.get(),
                progress_cb=self._on_progress,
                cancelled_cb=lambda: self._cancelled,
            )
            ok, fail = analyzer.execute_moves(
                self._photos, dest_root,
                skip_duplicates=skip_dupes,
                rename_files=rename_files,
            )
            self.after(0, lambda: self._on_organise_done(ok, fail, dest_root))

        threading.Thread(target=run, daemon=True).start()

    def _on_organise_done(self, ok: int, fail: int, dest_root: Path):
        self._set_busy(False)
        self._progress.set(1)

        src = Path(self._src_var.get())
        removed_dirs = 0
        try:
            for d in sorted(src.rglob("*"), reverse=True):
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
                    removed_dirs += 1
        except Exception:
            pass

        elapsed = time.monotonic() - self._start_time if self._start_time else 0
        msg = f"Done! {ok} photos moved to:\n{dest_root}"
        if removed_dirs:
            msg += f"\n{removed_dirs} empty sub-folder{'s' if removed_dirs != 1 else ''} cleaned up."
        if fail:
            msg += f"\n{fail} files could not be moved (check permissions)."
        msg += f"\n\nTotal time: {_fmt_time(elapsed)}"
        msg += "\n\nOpen the organised folder in Explorer?"
        if messagebox.askyesno("Complete", msg):
            os.startfile(str(dest_root))

        self._set_status(f"Organise complete in {_fmt_time(elapsed)} — {ok} moved, {fail} failed.")
        self._timing_var.set(
            f"Finished at {datetime.now().strftime('%I:%M:%S %p')}  |  Total time: {_fmt_time(elapsed)}"
        )
        self._organise_btn.configure(state="disabled")
        # Enable undo
        self._undo_btn.configure(state="normal")

    def _undo_organize(self):
        from src.undo_log import load_moves, undo_moves
        moves = load_moves()
        if not moves:
            messagebox.showinfo("Nothing to undo", "No previous organise run recorded.", parent=self)
            return
        confirm = messagebox.askyesno(
            "Undo organise",
            f"This will move {len(moves)} files back to their original locations.\n\nContinue?",
            parent=self,
        )
        if not confirm:
            return
        self._set_busy(True)
        self._set_status("Reverting moves…")

        def run():
            ok, fail = undo_moves()
            self.after(0, lambda: self._on_undo_done(ok, fail))

        threading.Thread(target=run, daemon=True).start()

    def _on_undo_done(self, ok: int, fail: int):
        self._set_busy(False)
        self._set_status(f"Undo complete — {ok} files restored, {fail} failed.")
        self._undo_btn.configure(state="disabled")
        messagebox.showinfo("Undo complete",
                            f"{ok} file{'s' if ok != 1 else ''} restored to original location."
                            + (f"\n{fail} could not be moved back." if fail else ""),
                            parent=self)

    # ── Export / Import settings ──────────────────────────────────────────────

    def _export_settings(self):
        self._persist_settings()
        dest = filedialog.asksaveasfilename(
            title="Export settings",
            defaultextension=".json",
            filetypes=[("JSON", "*.json"), ("All files", "*.*")],
            initialfile="photo_organizer_settings.json",
            parent=self,
        )
        if not dest:
            return
        import shutil
        try:
            shutil.copy(str(SETTINGS_FILE), dest)
            messagebox.showinfo("Exported", f"Settings saved to:\n{dest}", parent=self)
        except Exception as e:
            messagebox.showerror("Export failed", str(e), parent=self)

    def _import_settings(self):
        src = filedialog.askopenfilename(
            title="Import settings",
            filetypes=[("JSON", "*.json"), ("All files", "*.*")],
            parent=self,
        )
        if not src:
            return
        try:
            data = json.loads(Path(src).read_text())
        except Exception as e:
            messagebox.showerror("Import failed", f"Could not read file:\n{e}", parent=self)
            return
        if messagebox.askyesno("Import settings",
                               "This will replace your current settings. Continue?", parent=self):
            _save_settings(data)
            messagebox.showinfo("Imported",
                                "Settings imported. Restart the app to apply all changes.",
                                parent=self)

    # ── Profiles ──────────────────────────────────────────────────────────────

    def _save_profile(self):
        self._persist_settings()
        name = self._profile_name_var.get().strip()
        if not name:
            messagebox.showerror("No name", "Enter a profile name.", parent=self)
            return
        PROFILES_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = re.sub(r'[<>:"/\\|?*]', "_", name)
        dest = PROFILES_DIR / f"{safe_name}.json"
        import shutil
        try:
            shutil.copy(str(SETTINGS_FILE), str(dest))
            messagebox.showinfo("Saved", f'Profile "{name}" saved.', parent=self)
        except Exception as e:
            messagebox.showerror("Save failed", str(e), parent=self)

    def _load_profile(self):
        name = self._profile_name_var.get().strip()
        if not name:
            messagebox.showerror("No name", "Enter a profile name to load.", parent=self)
            return
        safe_name = re.sub(r'[<>:"/\\|?*]', "_", name)
        src = PROFILES_DIR / f"{safe_name}.json"
        if not src.exists():
            # Offer to browse
            src_str = filedialog.askopenfilename(
                title=f"Locate profile '{name}'",
                initialdir=str(PROFILES_DIR) if PROFILES_DIR.exists() else ".",
                filetypes=[("JSON", "*.json")],
                parent=self,
            )
            if not src_str:
                return
            src = Path(src_str)
        try:
            data = json.loads(src.read_text())
            _save_settings(data)
            messagebox.showinfo("Loaded",
                                f'Profile "{name}" loaded. Restart the app to apply all changes.',
                                parent=self)
        except Exception as e:
            messagebox.showerror("Load failed", str(e), parent=self)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _cancel(self):
        self._cancelled = True
        self._set_status("Cancelling…")

    def _set_busy(self, busy: bool):
        state = "disabled" if busy else "normal"
        self._analyse_btn.configure(state=state)
        self._cancel_btn.configure(state="normal" if busy else "disabled")

    def _set_status(self, msg: str):
        self._status_var.set(msg)

    def _persist_settings(self):
        self._settings["events"]  = _events_to_settings(self._events)
        self._settings["people"]  = self._people

        def _get(var, default):
            try:
                return var.get()
            except Exception:
                return default

        self._settings["use_faces"]             = _get(self._use_faces_var,             False)
        self._settings["use_scene"]             = _get(self._use_scene_var,             False)
        self._settings["use_location"]          = _get(self._use_location_var,          False)
        self._settings["use_people"]            = _get(self._use_people_var,            False)
        self._settings["use_video_with_photos"] = _get(self._use_video_with_photos_var, False)
        self._settings["year_prefix"]           = _get(self._year_prefix_var,           True)
        self._settings["sub_events"]            = _get(self._sub_events_var,            False)
        self._settings["batch_rename"]          = _get(self._batch_rename_var,          False)
        self._settings["detect_duplicates"]     = _get(self._detect_dupes_var,          False)
        self._settings["incremental_scan"]      = _get(self._incremental_scan_var,      True)
        self._settings["face_threshold"]        = _get(self._face_threshold_var,        _DEFAULT_THRESHOLD)
        self._settings["parallel_workers"]      = _get(self._parallel_workers_var,      4)
        gran_label = _get(self._loc_granularity_var, _GRAN_LABELS[GRANULARITY_CITY])
        self._settings["location_granularity"]  = _GRAN_FROM_LABEL.get(gran_label, GRANULARITY_CITY)
        self._settings["current_profile"]       = _get(self._profile_name_var,          "Default")

        _save_settings(self._settings)

    def on_close(self):
        self._persist_settings()
        self.destroy()
