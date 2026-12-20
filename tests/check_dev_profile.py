"""Verify that optional test stack settings only affect a fresh development instance."""
import base64
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "arm"))
from series_guide import dev_profile  # noqa: E402


def environment(settings):
    drive = dict(name="Upper shelf", model="Example", bd=True)
    payload = json.dumps(dict(settings=settings, drives={"/dev/sr9": drive})).encode()
    return dict(ARM_GUIDED_DEV="1", ARM_DEV_PROFILE=base64.b64encode(payload).decode())


class Profile(unittest.TestCase):
    def test_dev_only(self):
        with patch.dict(os.environ, dict(environment({}), ARM_GUIDED_DEV="0")):
            self.assertEqual(dev_profile.profile(), ({}, {}))

    def test_rejects_unsafe_fields(self):
        for field in ("ARM_API_KEY", "DBFILE", "RAW_PATH", "BASH_SCRIPT", "DISABLE_LOGIN"):
            with patch.dict(os.environ, environment({field: True})), self.assertRaises(ValueError):
                dev_profile.profile()

    def test_first_start_only(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, environment({"SKIP_TRANSCODE": True})):
            path = Path(folder) / "arm.yaml"
            template = ROOT / "setup/arm.yaml"
            dev_profile.seed(template, path)
            saved = path.read_text(encoding="utf-8")
            self.assertIn("SKIP_TRANSCODE: true", saved)
            self.assertIn("DISABLE_LOGIN: false", saved)
            self.assertEqual(dev_profile.profile()[1]["/dev/sr9"]["name"], "Upper shelf")
            with self.assertRaises(FileExistsError):
                dev_profile.seed(template, path)
            self.assertEqual(path.read_text(encoding="utf-8"), saved)


if __name__ == "__main__":
    unittest.main()
