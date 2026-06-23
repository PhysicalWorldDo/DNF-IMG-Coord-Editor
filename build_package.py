from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


TOOL_ID = "dnf_img_coord_editor"
TOOL_NAME = "DNF IMG 坐标编辑器"
CATEGORY = "图像工具"
DESCRIPTION = "拖动调整 DNF IMG 帧 x/y 坐标，并以原位补丁方式保存新 NPK。"
VERSION = "1.0.0"
RELEASE_DATE = "2026-06-23"
EXE_NAME = "DNF_IMG_Coord_Editor"
PACKAGE_NAME = f"{TOOL_ID}-{VERSION}-win-x64.zip"
PROJECT_URL = "https://github.com/PhysicalWorldDo/DNF-IMG-Coord-Editor"

PROJECT_ROOT = Path(__file__).resolve().parent
TOOLALL_ROOT = PROJECT_ROOT.parents[1]
DNF_AUTOPLAY_ROOT = TOOLALL_ROOT.parent
STAGED_ROOT = TOOLALL_ROOT / "staged" / TOOL_ID
PACKAGES_ROOT = TOOLALL_ROOT / "packages"
INDEX_ROOT = TOOLALL_ROOT / "index"
REGISTRY_ROOT = TOOLALL_ROOT / "registry_repo"
DNFLIB_DLL = DNF_AUTOPLAY_ROOT / "DNFlibrary" / "dnflib" / "build" / "dnflib.dll"


def _assert_inside(child: Path, parent: Path) -> None:
    child.resolve().relative_to(parent.resolve())


def _remove_tree(path: Path, allowed_parent: Path) -> None:
    if not path.exists():
        return
    _assert_inside(path, allowed_parent)
    shutil.rmtree(path)


def _version_entry(package_url: str, sha256: str, size: int) -> dict:
    return {
        "version": VERSION,
        "channel": "stable",
        "releaseDate": RELEASE_DATE,
        "packageUrl": package_url,
        "sha256": sha256,
        "size": size,
        "changelog": [
            "保存 NPK 时刷新标准 header checksum，确保坐标修改后的副本仍带有效校验位",
            "新增 checksum 回归测试，覆盖旧校验位被刷新为当前 header SHA-256 的场景",
        ],
        "minToolboxVersion": "0.1.0",
    }


def _manifest(package_url: str, sha256: str, size: int, previous_manifest: dict | None = None) -> dict:
    previous_versions = []
    blocked_versions = []
    if previous_manifest:
        previous_versions = [
            version
            for version in previous_manifest.get("versions", [])
            if version.get("version") != VERSION
        ]
        blocked_versions = list(previous_manifest.get("blockedVersions", []))

    return {
        "schemaVersion": 1,
        "id": TOOL_ID,
        "name": TOOL_NAME,
        "category": CATEGORY,
        "description": DESCRIPTION,
        "icon": "",
        "entry": "bin/run.cmd",
        "needAdmin": False,
        "projectUrl": PROJECT_URL,
        "latest": {"stable": VERSION},
        "versions": previous_versions + [_version_entry(package_url, sha256, size)],
        "permissions": [],
        "tags": ["IMG", "NPK", "坐标", "帧"],
        "status": "active",
        "blockedVersions": blocked_versions,
    }


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_pyinstaller() -> Path:
    if not DNFLIB_DLL.exists():
        raise FileNotFoundError(DNFLIB_DLL)
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        EXE_NAME,
        "--add-binary",
        f"{DNFLIB_DLL};.",
        str(PROJECT_ROOT / "main.py"),
    ]
    subprocess.run(cmd, cwd=PROJECT_ROOT, check=True)
    dist_dir = PROJECT_ROOT / "dist" / EXE_NAME
    exe_path = dist_dir / f"{EXE_NAME}.exe"
    if not exe_path.exists():
        raise FileNotFoundError(exe_path)
    return dist_dir


def stage_package(dist_dir: Path) -> None:
    _remove_tree(STAGED_ROOT, TOOLALL_ROOT / "staged")
    app_dir = STAGED_ROOT / "bin" / "app"
    app_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(dist_dir, app_dir, dirs_exist_ok=True)
    shutil.copy2(DNFLIB_DLL, app_dir / "dnflib.dll")
    (STAGED_ROOT / "bin" / "run.cmd").write_text(
        "\r\n".join(
            [
                "@echo off",
                "setlocal",
                'set "ROOT=%~dp0.."',
                'set "APPDIR=%ROOT%\\bin\\app"',
                'if not exist "%ROOT%\\config" mkdir "%ROOT%\\config"',
                'if not exist "%ROOT%\\data" mkdir "%ROOT%\\data"',
                'pushd "%APPDIR%"',
                f'start "" /wait "%APPDIR%\\{EXE_NAME}.exe"',
                "popd",
                "endlocal",
                "",
            ]
        ),
        encoding="utf-8",
    )
    _write_json(STAGED_ROOT / "tool.json", _manifest("", "", 0))


def zip_staged() -> Path:
    PACKAGES_ROOT.mkdir(parents=True, exist_ok=True)
    package_path = PACKAGES_ROOT / PACKAGE_NAME
    if package_path.exists():
        package_path.unlink()
    with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(STAGED_ROOT.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(STAGED_ROOT).as_posix())
    return package_path


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _ensure_index_entry(index_path: Path) -> None:
    data = json.loads(index_path.read_text(encoding="utf-8"))
    tools = data.setdefault("tools", [])
    entry = {
        "id": TOOL_ID,
        "name": TOOL_NAME,
        "category": CATEGORY,
        "manifestUrl": f"tools/{TOOL_ID}.json",
    }
    for index, item in enumerate(tools):
        if item.get("id") == TOOL_ID:
            tools[index] = entry
            break
    else:
        tools.append(entry)
    _write_json(index_path, data)


def update_manifests(package_path: Path) -> None:
    sha256 = file_sha256(package_path)
    size = package_path.stat().st_size
    local_package_url = "file:///" + str(package_path).replace("\\", "/")
    release_package_url = (
        "https://github.com/PhysicalWorldDo/DNF-IMG-Coord-Editor/releases/download/"
        f"v{VERSION}/{PACKAGE_NAME}"
    )
    local_manifest_path = INDEX_ROOT / "tools" / f"{TOOL_ID}.json"
    registry_manifest_path = REGISTRY_ROOT / "tools" / f"{TOOL_ID}.json"
    local_previous = json.loads(local_manifest_path.read_text(encoding="utf-8")) if local_manifest_path.exists() else None
    registry_previous = (
        json.loads(registry_manifest_path.read_text(encoding="utf-8")) if registry_manifest_path.exists() else None
    )
    _write_json(local_manifest_path, _manifest(local_package_url, sha256, size, local_previous))
    _write_json(registry_manifest_path, _manifest(release_package_url, sha256, size, registry_previous))
    _ensure_index_entry(INDEX_ROOT / "index.json")
    _ensure_index_entry(REGISTRY_ROOT / "index.json")
    print(f"PACKAGE {package_path}")
    print(f"SIZE {size}")
    print(f"SHA256 {sha256}")


def main() -> int:
    dist_dir = run_pyinstaller()
    stage_package(dist_dir)
    package_path = zip_staged()
    update_manifests(package_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
