from __future__ import annotations

import tomllib
import unittest
from pathlib import Path

import recallframe


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


class ReleaseMetadataTests(unittest.TestCase):
    def test_source_preview_version_license_and_dependency_are_consistent(self) -> None:
        metadata = tomllib.loads(
            (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        )["project"]

        self.assertEqual(metadata["version"], "0.1.0a1")
        self.assertEqual(recallframe.__version__, metadata["version"])
        self.assertEqual(metadata["license"], "MIT")
        self.assertEqual(
            metadata["license-files"], ["LICENSE", "THIRD_PARTY_NOTICES.md"]
        )
        self.assertEqual(
            metadata["optional-dependencies"]["playback"], ["PySide6==6.11.2"]
        )

        license_text = (REPOSITORY_ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(license_text.startswith("MIT License\n"))
        self.assertIn(
            "Copyright (c) 2026 RecallFrame contributors", license_text
        )
        self.assertTrue((REPOSITORY_ROOT / "THIRD_PARTY_NOTICES.md").is_file())


if __name__ == "__main__":
    unittest.main()
