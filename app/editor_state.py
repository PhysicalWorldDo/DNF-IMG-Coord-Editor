from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass
class FrameRecord:
    index: int
    format: int
    compress: int
    width: int
    height: int
    canvas_width: int
    canvas_height: int
    original_x: int
    original_y: int
    link_index: int = -1
    editable: bool = True
    rgba: bytes | None = None
    current_x: int | None = None
    current_y: int | None = None

    def __post_init__(self) -> None:
        if self.current_x is None:
            self.current_x = self.original_x
        if self.current_y is None:
            self.current_y = self.original_y

    @property
    def delta(self) -> tuple[int, int]:
        return int(self.current_x) - self.original_x, int(self.current_y) - self.original_y

    @property
    def dirty(self) -> bool:
        return self.delta != (0, 0)

    @property
    def display_format(self) -> str:
        if self.format == 0x11:
            return "LINK"
        return {
            0x0E: "ARGB1555",
            0x0F: "ARGB4444",
            0x10: "ARGB8888",
            0x12: "DXT1",
            0x13: "DXT3",
            0x14: "DXT5",
        }.get(self.format, f"0x{self.format:02x}")


class CoordinateEditState:
    def __init__(self, records: Iterable[FrameRecord]):
        self.records = list(records)
        self._by_index = {record.index: record for record in self.records}

    def get(self, frame_index: int) -> FrameRecord:
        try:
            return self._by_index[frame_index]
        except KeyError as exc:
            raise IndexError(f"unknown frame index: {frame_index}") from exc

    def set_absolute(
        self,
        frame_index: int,
        x: int,
        y: int,
        *,
        min_x: int | None = None,
        min_y: int | None = None,
    ) -> None:
        record = self.get(frame_index)
        if not record.editable:
            raise ValueError(f"frame {frame_index} is not editable")
        record.current_x, record.current_y = _clamp_xy(int(x), int(y), min_x=min_x, min_y=min_y)

    def move_selection(
        self,
        frame_indices: Iterable[int],
        dx: int,
        dy: int,
        *,
        min_x: int | None = None,
        min_y: int | None = None,
    ) -> None:
        for frame_index in frame_indices:
            record = self.get(frame_index)
            if record.editable:
                record.current_x, record.current_y = _clamp_xy(
                    int(record.current_x) + int(dx),
                    int(record.current_y) + int(dy),
                    min_x=min_x,
                    min_y=min_y,
                )

    def move_all(self, dx: int, dy: int, *, min_x: int | None = None, min_y: int | None = None) -> None:
        self.move_selection((record.index for record in self.records), dx, dy, min_x=min_x, min_y=min_y)

    def reset(self, frame_indices: Iterable[int]) -> None:
        for frame_index in frame_indices:
            record = self.get(frame_index)
            if record.editable:
                record.current_x = record.original_x
                record.current_y = record.original_y

    def reset_all(self) -> None:
        self.reset(record.index for record in self.records)

    def updates(self) -> dict[int, tuple[int, int]]:
        return {
            record.index: (int(record.current_x), int(record.current_y))
            for record in self.records
            if record.editable and record.dirty
        }

    @property
    def dirty(self) -> bool:
        return bool(self.updates())


def _clamp_xy(x: int, y: int, *, min_x: int | None, min_y: int | None) -> tuple[int, int]:
    if min_x is not None:
        x = max(int(min_x), x)
    if min_y is not None:
        y = max(int(min_y), y)
    return x, y
