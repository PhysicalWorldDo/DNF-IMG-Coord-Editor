from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from .editor_state import FrameRecord


def default_autosave_path(source_npk: str | Path) -> Path:
    path = Path(source_npk)
    return path.with_name(f"%{path.name}")


def default_origin_backup_path(source_npk: str | Path) -> Path:
    path = Path(source_npk)
    return path.with_name(f"%{path.stem}.origin_coords.json")


def update_origin_backup(
    backup_path: str | Path,
    *,
    source_npk: str | Path,
    autosave_npk: str | Path,
    entry_index: int,
    entry_name: str,
    records: Iterable[FrameRecord],
) -> None:
    path = Path(backup_path)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {
            "schemaVersion": 1,
            "tool": "dnf_img_coord_editor",
            "sourceNpk": str(source_npk),
            "autosaveNpk": str(autosave_npk),
            "entries": {},
        }

    data["sourceNpk"] = str(source_npk)
    data["autosaveNpk"] = str(autosave_npk)
    entries = data.setdefault("entries", {})
    entry = entries.setdefault(str(entry_index), {"name": entry_name, "frames": {}})
    entry["name"] = entry_name
    frames = entry.setdefault("frames", {})

    for record in records:
        if not record.editable:
            continue
        frames[str(record.index)] = {
            "original": {"x": int(record.original_x), "y": int(record.original_y)},
            "current": {"x": int(record.current_x), "y": int(record.current_y)},
            "delta": {
                "x": int(record.current_x) - int(record.original_x),
                "y": int(record.current_y) - int(record.original_y),
            },
        }

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
