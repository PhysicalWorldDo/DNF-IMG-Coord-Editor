from __future__ import annotations

from dataclasses import dataclass
import hashlib
import struct

FMT_ARGB_1555 = 0x0E
FMT_ARGB_4444 = 0x0F
FMT_ARGB_8888 = 0x10
FMT_LINK = 0x11

COMPRESS_NONE = 0x05
COMPRESS_ZLIB = 0x06
COMPRESS_DDS_ZLIB = 0x07

IMG_MAGIC_NEW = b"Neople Img File\x00"
IMG_MAGIC_OLD = b"Neople Image File\x00"
NPK_MAGIC = b"NeoplePack_Bill"
NPK_HEADER_BASE = 20
NPK_INDEX_ENTRY_SIZE = 264
NPK_HASH_SIZE = 32
NPK_HASH_INPUT_GRANULARITY = 17


@dataclass(frozen=True)
class FrameXYSlot:
    frame_index: int
    x_offset: int
    y_offset: int
    x: int
    y: int
    format: int
    compress: int
    width: int
    height: int
    canvas_width: int
    canvas_height: int


def parse_frame_xy_slots(img_bytes: bytes) -> list[FrameXYSlot]:
    """Return editable frame x/y slots from an IMG blob.

    LINK frames are intentionally omitted because their records contain only
    format and link target; editing the target frame is the safe operation.
    """
    data = bytes(img_bytes)
    pos, version, frame_count = _read_img_prelude(data)

    if version == 1:
        return _parse_frame_headers(data, pos, frame_count, interleaved_data=True, has_sprite_ext=False)

    has_sprite_ext = False
    if version == 2:
        pass
    elif version == 4:
        pos = _skip_palette(data, pos)
    elif version == 5:
        sprite_count = _read_i32(data, pos)
        pos += 4
        _file_size = _read_i32(data, pos)
        pos += 4
        pos = _skip_palette(data, pos)
        if sprite_count < 0:
            raise ValueError("invalid IMG sprite count")
        pos = _checked_advance(data, pos, sprite_count * 28)
        has_sprite_ext = True
    elif version == 6:
        palette_count = _read_i32(data, pos)
        pos += 4
        if palette_count < 0:
            raise ValueError("invalid IMG palette count")
        for _ in range(palette_count):
            pos = _skip_palette(data, pos)
    else:
        raise ValueError(f"unsupported IMG version: {version}")

    return _parse_frame_headers(data, pos, frame_count, interleaved_data=False, has_sprite_ext=has_sprite_ext)


def apply_frame_xy_updates(img_bytes: bytes, updates: dict[int, tuple[int, int]]) -> bytes:
    """Patch x/y values in an IMG blob without changing its length."""
    if not updates:
        return bytes(img_bytes)

    slots = {slot.frame_index: slot for slot in parse_frame_xy_slots(img_bytes)}
    missing = sorted(set(updates) - set(slots))
    if missing:
        raise ValueError(f"cannot edit frame {missing[0]}: frame is LINK or missing")

    patched = bytearray(img_bytes)
    for frame_index, (x, y) in updates.items():
        slot = slots[frame_index]
        struct.pack_into("<i", patched, slot.x_offset, int(x))
        struct.pack_into("<i", patched, slot.y_offset, int(y))
    return bytes(patched)


def patch_npk_entry_img_xy(npk_bytes: bytes, entry_index: int, updates: dict[int, tuple[int, int]]) -> bytes:
    """Patch one IMG entry inside an NPK blob while preserving file layout."""
    data = bytes(npk_bytes)
    entries = _read_npk_entries(data)
    if entry_index < 0 or entry_index >= len(entries):
        raise IndexError(f"NPK entry index out of range: {entry_index}")

    offset, size = entries[entry_index]
    if offset < 0 or size < 0 or offset + size > len(data):
        raise ValueError("invalid NPK entry offset/size")

    img = data[offset : offset + size]
    patched_img = apply_frame_xy_updates(img, updates)
    if len(patched_img) != size:
        raise ValueError("internal error: patched IMG length changed")

    patched = bytearray(data)
    patched[offset : offset + size] = patched_img
    _refresh_npk_header_checksum_if_present(patched, entries)
    return bytes(patched)


def patch_npk_file_img_xy(src_path: str, dst_path: str, entry_index: int, updates: dict[int, tuple[int, int]]) -> None:
    with open(src_path, "rb") as src:
        patched = patch_npk_entry_img_xy(src.read(), entry_index, updates)
    with open(dst_path, "wb") as dst:
        dst.write(patched)


def _read_img_prelude(data: bytes) -> tuple[int, int, int]:
    if data.startswith(IMG_MAGIC_NEW):
        pos = len(IMG_MAGIC_NEW)
        _images_size = _read_i32(data, pos)
        pos += 4
    elif data.startswith(IMG_MAGIC_OLD):
        pos = len(IMG_MAGIC_OLD)
        pos = _checked_advance(data, pos, 2)
    else:
        raise ValueError("invalid IMG magic")

    _keep = _read_i32(data, pos)
    version = _read_i32(data, pos + 4)
    frame_count = _read_i32(data, pos + 8)
    pos += 12
    if frame_count < 0 or frame_count > 65535:
        raise ValueError("invalid IMG frame count")
    return pos, version, frame_count


def _parse_frame_headers(
    data: bytes,
    pos: int,
    frame_count: int,
    *,
    interleaved_data: bool,
    has_sprite_ext: bool,
) -> list[FrameXYSlot]:
    slots: list[FrameXYSlot] = []
    for frame_index in range(frame_count):
        fmt = _read_i32(data, pos)
        pos += 4

        if fmt == FMT_LINK:
            pos = _checked_advance(data, pos, 4)
            continue

        body_start = pos
        compress = _read_i32(data, body_start)
        width = _read_i32(data, body_start + 4)
        height = _read_i32(data, body_start + 8)
        declared_size = _read_i32(data, body_start + 12)
        x_offset = body_start + 16
        y_offset = body_start + 20
        x = _read_i32(data, x_offset)
        y = _read_i32(data, y_offset)
        canvas_width = _read_i32(data, body_start + 24)
        canvas_height = _read_i32(data, body_start + 28)
        pos = _checked_advance(data, pos, 32)

        slots.append(
            FrameXYSlot(
                frame_index=frame_index,
                x_offset=x_offset,
                y_offset=y_offset,
                x=x,
                y=y,
                format=fmt,
                compress=compress,
                width=width,
                height=height,
                canvas_width=canvas_width,
                canvas_height=canvas_height,
            )
        )

        if has_sprite_ext and compress == COMPRESS_DDS_ZLIB:
            pos = _checked_advance(data, pos, 28)

        if interleaved_data:
            data_size = _frame_real_size(fmt, width, height) if compress == COMPRESS_NONE else declared_size
            if data_size < 0:
                raise ValueError("invalid IMG frame data size")
            pos = _checked_advance(data, pos, data_size)

    return slots


def _frame_real_size(fmt: int, width: int, height: int) -> int:
    pixel_size = 4 if fmt == FMT_ARGB_8888 else 2
    return width * height * pixel_size


def _skip_palette(data: bytes, pos: int) -> int:
    color_count = _read_i32(data, pos)
    pos += 4
    if color_count < 0 or color_count > 256:
        raise ValueError("invalid IMG palette color count")
    return _checked_advance(data, pos, color_count * 4)


def _read_npk_entries(data: bytes) -> list[tuple[int, int]]:
    header_size, count = _read_npk_header_size(data)
    index_start = NPK_HEADER_BASE
    entry_size = NPK_INDEX_ENTRY_SIZE
    entries = []
    for index in range(count):
        pos = index_start + index * entry_size
        entries.append((_read_i32(data, pos), _read_i32(data, pos + 4)))
    return entries


def _read_npk_header_size(data: bytes | bytearray) -> tuple[int, int]:
    if not bytes(data).startswith(NPK_MAGIC):
        raise ValueError("invalid NPK magic")
    count = _read_i32(data, 16)
    if count < 0 or count > 200000:
        raise ValueError("invalid NPK entry count")
    header_size = NPK_HEADER_BASE + count * NPK_INDEX_ENTRY_SIZE
    _checked_advance(data, 0, header_size)
    return header_size, count


def _refresh_npk_header_checksum_if_present(data: bytearray, entries: list[tuple[int, int]]) -> None:
    header_size, _count = _read_npk_header_size(data)
    checksum_offset = header_size
    checksum_end = checksum_offset + NPK_HASH_SIZE
    if len(data) < checksum_end:
        return
    if entries and min(offset for offset, _size in entries) < checksum_end:
        return
    hash_input_size = header_size // NPK_HASH_INPUT_GRANULARITY * NPK_HASH_INPUT_GRANULARITY
    data[checksum_offset:checksum_end] = hashlib.sha256(bytes(data[:hash_input_size])).digest()


def _read_i32(data: bytes, pos: int) -> int:
    _checked_advance(data, pos, 4)
    return struct.unpack_from("<i", data, pos)[0]


def _checked_advance(data: bytes, pos: int, size: int) -> int:
    if size < 0 or pos < 0 or pos + size > len(data):
        raise ValueError("unexpected end of data")
    return pos + size
