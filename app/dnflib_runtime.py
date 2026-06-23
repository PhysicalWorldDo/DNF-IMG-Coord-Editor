from __future__ import annotations

import ctypes
from ctypes import POINTER, c_char_p, c_int, c_int32, c_size_t, c_uint8, c_void_p
from dataclasses import dataclass
from pathlib import Path
import sys


FMT_NAMES = {
    0x0E: "ARGB1555",
    0x0F: "ARGB4444",
    0x10: "ARGB8888",
    0x11: "LINK",
    0x12: "DXT1",
    0x13: "DXT3",
    0x14: "DXT5",
}
FMT_LINK = 0x11
DNF_OK = 0


class NpkEntry(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char * 256),
        ("offset", c_int32),
        ("size", c_int32),
    ]

    @property
    def name_str(self) -> str:
        raw = bytes(self.name).split(b"\x00")[0]
        for encoding in ("euc-kr", "gbk", "utf-8"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                pass
        return raw.decode("latin1", errors="replace")


class NpkFile(ctypes.Structure):
    _fields_ = [
        ("entries", POINTER(NpkEntry)),
        ("count", c_int),
        ("_priv", c_void_p),
    ]


class ImageFrame(ctypes.Structure):
    _fields_ = [
        ("format", c_int32),
        ("compress", c_int32),
        ("w", c_int32),
        ("h", c_int32),
        ("x", c_int32),
        ("y", c_int32),
        ("mw", c_int32),
        ("mh", c_int32),
        ("data", POINTER(c_uint8)),
        ("data_size", c_int32),
        ("link_index", c_int32),
    ]


class ImgFile(ctypes.Structure):
    pass


ImgFile._fields_ = [
    ("version", c_int),
    ("frames", POINTER(ImageFrame)),
    ("frame_count", c_int),
    ("_priv", c_void_p),
]


@dataclass(frozen=True)
class DllSearchResult:
    path: Path | None
    searched: tuple[Path, ...]


class DnfLib:
    def __init__(self, dll_path: str | Path | None = None):
        found = find_dnflib_dll(dll_path)
        if found.path is None:
            searched = "\n".join(str(path) for path in found.searched)
            raise FileNotFoundError(f"找不到 dnflib.dll，已搜索:\n{searched}")
        self.dll_path = found.path
        self._dll = ctypes.CDLL(str(found.path))
        self._setup()

    def _setup(self) -> None:
        dll = self._dll
        dll.dnf_npk_open_file.restype = c_int
        dll.dnf_npk_open_file.argtypes = [c_char_p, POINTER(POINTER(NpkFile))]
        dll.dnf_npk_read_img.restype = c_int
        dll.dnf_npk_read_img.argtypes = [POINTER(NpkFile), c_int, POINTER(POINTER(ImgFile))]
        dll.dnf_npk_free.restype = None
        dll.dnf_npk_free.argtypes = [POINTER(NpkFile)]

        dll.dnf_img_free.restype = None
        dll.dnf_img_free.argtypes = [POINTER(ImgFile)]

        dll.dnf_image_decode.restype = c_int
        dll.dnf_image_decode.argtypes = [
            POINTER(ImgFile),
            c_int,
            POINTER(POINTER(c_uint8)),
            POINTER(c_int),
            POINTER(c_int),
        ]

        dll.dnf_free.restype = None
        dll.dnf_free.argtypes = [c_void_p]

    def npk_open_file(self, path: str | Path) -> POINTER(NpkFile):
        out = POINTER(NpkFile)()
        rc = self._dll.dnf_npk_open_file(str(path).encode("mbcs"), ctypes.byref(out))
        _raise_if_error(rc, f"打开 NPK 失败: {path}")
        return out

    def npk_entries(self, npk: POINTER(NpkFile)) -> list[NpkEntry]:
        return [npk.contents.entries[i] for i in range(npk.contents.count)]

    def npk_read_img(self, npk: POINTER(NpkFile), index: int) -> POINTER(ImgFile):
        out = POINTER(ImgFile)()
        rc = self._dll.dnf_npk_read_img(npk, int(index), ctypes.byref(out))
        _raise_if_error(rc, f"读取 IMG 失败: {index}")
        return out

    def npk_free(self, npk: POINTER(NpkFile)) -> None:
        if npk:
            self._dll.dnf_npk_free(npk)

    def img_free(self, img: POINTER(ImgFile)) -> None:
        if img:
            self._dll.dnf_img_free(img)

    def image_decode(self, img: POINTER(ImgFile), frame_index: int) -> tuple[bytes, int, int]:
        out_rgba = POINTER(c_uint8)()
        out_w = c_int(0)
        out_h = c_int(0)
        rc = self._dll.dnf_image_decode(
            img,
            int(frame_index),
            ctypes.byref(out_rgba),
            ctypes.byref(out_w),
            ctypes.byref(out_h),
        )
        _raise_if_error(rc, f"解码帧失败: {frame_index}")
        w, h = out_w.value, out_h.value
        try:
            return bytes(out_rgba[: w * h * 4]), w, h
        finally:
            self._dll.dnf_free(out_rgba)


def find_dnflib_dll(explicit: str | Path | None = None) -> DllSearchResult:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))

    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    candidates.extend(
        [
            base / "dnflib.dll",
            base / "bin" / "app" / "dnflib.dll",
            Path(r"E:\DNFAutoPlay\DNFlibrary\dnflib\build\dnflib.dll"),
            Path(r"E:\DNFAutoPlay\DNFlibrary\dnflib\tools\npk_compare\dnflib.dll"),
        ]
    )

    for path in candidates:
        if path.is_file():
            return DllSearchResult(path=path, searched=tuple(candidates))
    return DllSearchResult(path=None, searched=tuple(candidates))


def _raise_if_error(rc: int, context: str) -> None:
    if rc == DNF_OK:
        return
    raise RuntimeError(f"{context} (dnflib error {rc})")
