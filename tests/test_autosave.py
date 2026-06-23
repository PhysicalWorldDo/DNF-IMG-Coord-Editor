import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.autosave import (  # noqa: E402
    default_autosave_path,
    default_origin_backup_path,
    update_origin_backup,
)
from app.editor_state import FrameRecord  # noqa: E402


def _record(index, original_x, original_y, current_x, current_y):
    return FrameRecord(
        index=index,
        format=0x10,
        compress=0x06,
        width=10,
        height=20,
        canvas_width=30,
        canvas_height=40,
        original_x=original_x,
        original_y=original_y,
        current_x=current_x,
        current_y=current_y,
    )


def test_default_autosave_path_prefixes_percent_to_original_name():
    src = Path(r"E:\data\abc.npk")

    assert default_autosave_path(src) == Path(r"E:\data\%abc.npk")


def test_default_origin_backup_path_uses_percent_prefixed_json_sidecar():
    src = Path(r"E:\data\abc.npk")

    assert default_origin_backup_path(src) == Path(r"E:\data\%abc.origin_coords.json")


def test_update_origin_backup_preserves_original_and_latest_coordinates(tmp_path):
    backup_path = tmp_path / "%abc.origin_coords.json"
    source = tmp_path / "abc.npk"
    autosave = tmp_path / "%abc.npk"

    update_origin_backup(
        backup_path,
        source_npk=source,
        autosave_npk=autosave,
        entry_index=7,
        entry_name="sprite/test.img",
        records=[_record(0, 1, 2, 9, 8), _record(1, 3, 4, 3, 4)],
    )

    data = json.loads(backup_path.read_text(encoding="utf-8"))
    entry = data["entries"]["7"]
    assert entry["name"] == "sprite/test.img"
    assert entry["frames"]["0"]["original"] == {"x": 1, "y": 2}
    assert entry["frames"]["0"]["current"] == {"x": 9, "y": 8}
    assert entry["frames"]["1"]["original"] == {"x": 3, "y": 4}
