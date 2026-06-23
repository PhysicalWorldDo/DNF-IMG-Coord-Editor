import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build_package  # noqa: E402


def test_manifest_preserves_existing_versions_when_publishing_update(monkeypatch):
    monkeypatch.setattr(build_package, "VERSION", "1.0.0")
    previous = {
        "versions": [
            {
                "version": "0.1.0",
                "channel": "stable",
                "releaseDate": "2026-06-23",
                "packageUrl": "https://example.test/old.zip",
                "sha256": "oldsha",
                "size": 1,
                "changelog": ["old"],
                "minToolboxVersion": "0.1.0",
            }
        ],
        "blockedVersions": ["0.0.1"],
    }

    manifest = build_package._manifest(
        "https://example.test/new.zip",
        "newsha",
        2,
        previous_manifest=previous,
    )

    assert manifest["latest"] == {"stable": "1.0.0"}
    assert [version["version"] for version in manifest["versions"]] == ["0.1.0", "1.0.0"]
    assert manifest["versions"][-1]["packageUrl"] == "https://example.test/new.zip"
    assert manifest["blockedVersions"] == ["0.0.1"]
