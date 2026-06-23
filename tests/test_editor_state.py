import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.editor_state import CoordinateEditState, FrameRecord  # noqa: E402


def _record(index, x, y, link=False):
    return FrameRecord(
        index=index,
        format=0x10 if not link else 0x11,
        compress=0x06,
        width=10,
        height=20,
        canvas_width=40,
        canvas_height=50,
        original_x=x,
        original_y=y,
        link_index=-1 if not link else 0,
        editable=not link,
    )


def test_set_absolute_tracks_delta_and_dirty_updates():
    state = CoordinateEditState([_record(0, 10, 20), _record(1, 30, 40)])

    state.set_absolute(0, 12, 17)

    assert state.records[0].current_x == 12
    assert state.records[0].current_y == 17
    assert state.records[0].delta == (2, -3)
    assert state.updates() == {0: (12, 17)}


def test_move_selection_applies_same_delta_to_editable_frames_only():
    state = CoordinateEditState([_record(0, 10, 20), _record(1, 30, 40, link=True), _record(2, -1, 5)])

    state.move_selection([0, 1, 2], 3, -2)

    assert (state.records[0].current_x, state.records[0].current_y) == (13, 18)
    assert (state.records[1].current_x, state.records[1].current_y) == (30, 40)
    assert (state.records[2].current_x, state.records[2].current_y) == (2, 3)
    assert state.updates() == {0: (13, 18), 2: (2, 3)}


def test_reset_restores_selected_frames_and_clears_clean_updates():
    state = CoordinateEditState([_record(0, 10, 20), _record(1, 30, 40)])
    state.move_all(5, 5)

    state.reset([0])

    assert state.updates() == {1: (35, 45)}


def test_setting_link_frame_is_rejected():
    state = CoordinateEditState([_record(0, 10, 20, link=True)])

    try:
        state.set_absolute(0, 1, 2)
    except ValueError as exc:
        assert "not editable" in str(exc)
    else:
        raise AssertionError("LINK frame edit should be rejected")


def test_set_absolute_can_clamp_to_non_negative_edges():
    state = CoordinateEditState([_record(0, 10, 20)])

    state.set_absolute(0, -5, -2, min_x=0, min_y=0)

    assert (state.records[0].current_x, state.records[0].current_y) == (0, 0)


def test_move_selection_can_clamp_each_frame_to_non_negative_edges():
    state = CoordinateEditState([_record(0, 1, 2), _record(1, 10, 1)])

    state.move_selection([0, 1], -5, -3, min_x=0, min_y=0)

    assert (state.records[0].current_x, state.records[0].current_y) == (0, 0)
    assert (state.records[1].current_x, state.records[1].current_y) == (5, 0)
