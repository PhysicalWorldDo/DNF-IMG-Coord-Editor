import hashlib
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.img_patch import (  # noqa: E402
    FMT_ARGB_8888,
    FMT_LINK,
    COMPRESS_DDS_ZLIB,
    COMPRESS_ZLIB,
    apply_frame_xy_updates,
    parse_frame_xy_slots,
    patch_npk_entry_img_xy,
)


def _frame_header(fmt, compress, w, h, size, x, y, mw, mh):
    return struct.pack("<iiiiiiiii", fmt, compress, w, h, size, x, y, mw, mh)


def _new_img(version, extra_header, frame_headers, bodies=b"", frame_count=2):
    images_size = len(frame_headers)
    return (
        b"Neople Img File\x00"
        + struct.pack("<iiii", images_size, 0, version, frame_count)
        + extra_header
        + frame_headers
        + bodies
    )


def _write_npk_header_checksum(buf):
    count = struct.unpack_from("<i", buf, 16)[0]
    header_size = 20 + count * 264
    checksum = hashlib.sha256(bytes(buf[: header_size // 17 * 17])).digest()
    buf[header_size : header_size + 32] = checksum


def test_patch_ver2_frame_xy_without_changing_length_or_link_frames():
    headers = (
        _frame_header(FMT_ARGB_8888, COMPRESS_ZLIB, 3, 4, 5, 10, 20, 30, 40)
        + struct.pack("<ii", FMT_LINK, 0)
    )
    img = _new_img(2, b"", headers, b"abcde")

    slots = parse_frame_xy_slots(img)

    assert [(slot.frame_index, slot.x, slot.y) for slot in slots] == [(0, 10, 20)]

    patched = apply_frame_xy_updates(img, {0: (15, 12)})

    assert len(patched) == len(img)
    patched_slots = parse_frame_xy_slots(patched)
    assert [(slot.frame_index, slot.x, slot.y) for slot in patched_slots] == [(0, 15, 12)]


def test_patch_rejects_link_frame_updates():
    headers = (
        _frame_header(FMT_ARGB_8888, COMPRESS_ZLIB, 3, 4, 5, 10, 20, 30, 40)
        + struct.pack("<ii", FMT_LINK, 0)
    )
    img = _new_img(2, b"", headers, b"abcde")

    try:
        apply_frame_xy_updates(img, {1: (1, 2)})
    except ValueError as exc:
        assert "cannot edit frame 1" in str(exc)
    else:
        raise AssertionError("LINK frame update should be rejected")


def test_patch_ver5_sprite_frame_keeps_sprite_extension_bytes():
    palette = struct.pack("<i", 0)
    sprite_descriptor = struct.pack("<iiiiiii", 0, FMT_ARGB_8888, 0, 11, 44, 16, 16)
    extra_header = struct.pack("<ii", 1, 1234) + palette + sprite_descriptor
    sprite_ext = struct.pack("<iiiiiii", 99, 0, 1, 2, 3, 4, 5)
    headers = (
        _frame_header(FMT_ARGB_8888, COMPRESS_DDS_ZLIB, 8, 9, 0, -5, 7, 20, 30)
        + sprite_ext
        + struct.pack("<ii", FMT_LINK, 0)
    )
    img = _new_img(5, extra_header, headers, b"x" * 11)

    patched = apply_frame_xy_updates(img, {0: (-2, 14)})

    assert len(patched) == len(img)
    assert sprite_ext in patched
    patched_slots = parse_frame_xy_slots(patched)
    assert [(slot.frame_index, slot.x, slot.y) for slot in patched_slots] == [(0, -2, 14)]


def test_patch_npk_entry_preserves_file_layout_and_other_entries():
    img_a = _new_img(
        2,
        b"",
        _frame_header(FMT_ARGB_8888, COMPRESS_ZLIB, 2, 2, 4, 1, 2, 10, 10),
        b"aaaa",
        frame_count=1,
    )
    img_b = _new_img(
        2,
        b"",
        _frame_header(FMT_ARGB_8888, COMPRESS_ZLIB, 2, 2, 4, 3, 4, 10, 10),
        b"bbbb",
        frame_count=1,
    )
    index_start = 20
    entry_size = 264
    count = 2
    data_start = index_start + count * entry_size + 32
    offset_a = data_start
    offset_b = offset_a + len(img_a)

    header = bytearray(data_start)
    header[:15] = b"NeoplePack_Bill"
    struct.pack_into("<i", header, 16, count)
    struct.pack_into("<ii", header, index_start, offset_a, len(img_a))
    header[index_start + 8 : index_start + 8 + 8] = b"a.img\x00\x00\x00"
    struct.pack_into("<ii", header, index_start + entry_size, offset_b, len(img_b))
    header[index_start + entry_size + 8 : index_start + entry_size + 8 + 8] = b"b.img\x00\x00\x00"
    _write_npk_header_checksum(header)
    npk = bytes(header) + img_a + img_b

    patched = patch_npk_entry_img_xy(npk, 1, {0: (9, 8)})

    assert len(patched) == len(npk)
    assert patched[offset_a : offset_a + len(img_a)] == img_a
    assert parse_frame_xy_slots(patched[offset_b : offset_b + len(img_b)])[0].x == 9
    assert parse_frame_xy_slots(patched[offset_b : offset_b + len(img_b)])[0].y == 8


def test_patch_npk_entry_refreshes_header_checksum_when_present():
    img = _new_img(
        2,
        b"",
        _frame_header(FMT_ARGB_8888, COMPRESS_ZLIB, 2, 2, 4, 1, 2, 10, 10),
        b"aaaa",
        frame_count=1,
    )
    count = 1
    header_size = 20 + count * 264
    checksum_offset = header_size
    data_start = header_size + 32
    header = bytearray(data_start)
    header[:15] = b"NeoplePack_Bill"
    struct.pack_into("<i", header, 16, count)
    struct.pack_into("<ii", header, 20, data_start, len(img))
    header[28 : 28 + 8] = b"a.img\x00\x00\x00"
    header[checksum_offset : checksum_offset + 32] = b"\x55" * 32
    npk = bytes(header) + img

    patched = patch_npk_entry_img_xy(npk, 0, {0: (7, 8)})

    expected_checksum = hashlib.sha256(patched[: header_size // 17 * 17]).digest()
    assert patched[checksum_offset : checksum_offset + 32] == expected_checksum
    assert parse_frame_xy_slots(patched[data_start : data_start + len(img)])[0].x == 7
    assert parse_frame_xy_slots(patched[data_start : data_start + len(img)])[0].y == 8
