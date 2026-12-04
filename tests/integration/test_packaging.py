"""Integration packaging: manifest, HACS metadata and constants agree."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.mel_ilevia.const import DOMAIN

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = ROOT / "custom_components" / DOMAIN


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_manifest():
    manifest = _json(INTEGRATION / "manifest.json")
    assert manifest["domain"] == DOMAIN
    assert manifest["iot_class"] == "cloud_polling"
    assert manifest["integration_type"] == "service"
    # One entry; favourite stops and lines are its config subentries.
    assert manifest["single_config_entry"] is True
    assert manifest["categories"] == ["vehicles_transport.public_transport"]  # as the core transport integrations
    # pyilevia is embedded: nothing to install until it is extracted to PyPI.
    assert manifest["requirements"] == []


def test_hacs_zip_matches_domain():
    hacs = _json(ROOT / "hacs.json")
    assert hacs["filename"] == f"{DOMAIN}.zip"
    assert hacs["zip_release"] is True


def test_brand_icons():
    # Square PNGs at the sizes Home Assistant serves (IHDR width/height at bytes 16-24).
    for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
        data = (INTEGRATION / "brand" / name).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert int.from_bytes(data[16:20]) == int.from_bytes(data[20:24]) == size


def test_embedded_library_is_shipped_in_the_integration():
    assert (INTEGRATION / "pyilevia" / "__init__.py").is_file()
    assert (INTEGRATION / "pyilevia" / "py.typed").is_file()
