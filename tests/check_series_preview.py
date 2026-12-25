"""No hardware required. Resolve only verified titles and refuse busy bays."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "arm"))
from series_guide import preview  # noqa: E402
from series_guide.store import Store  # noqa: E402


class Preview(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.store = Store(root / "arm.db")
        self.config = dict(RAW_PATH=root / "raw", COMPLETED_PATH=root / "complete")
        self.folder = root / "raw" / "D01"
        self.folder.mkdir(parents=True)
        self.path = self.folder / "title.mkv"
        self.path.write_bytes(b"source")
        stat = self.path.stat()
        self.row = dict(name=self.path.name, sec=1800, stamp=[stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns])
        self.disc = dict(id=1, job=12, state="review", files=[self.row], raw=str(self.folder))
        self.state = self.store.start(dict(active=True, title="Show", folder="Show", year="", discs=[self.disc]))
        self.request = dict(id=self.state["id"], disc=1, job=12, row=0, offset=900)

    def test_verified_sources_only(self):
        self.assertEqual(preview.source(self.state, self.request, self.config)[0], self.path)
        self.disc.update(state="verified")
        self.row.update(target="Featurettes/Extra.mkv", output_stamp=self.row["stamp"])
        self.assertEqual(preview.source(self.state, self.request, self.config)[0],
                         self.config["COMPLETED_PATH"] / "tv/Show/Featurettes/Extra.mkv")
        self.row["target"] = "../another.mkv"
        with self.assertRaises(ValueError):
            preview.source(self.state, self.request, self.config)

    @patch.object(preview.subprocess, "Popen")
    def test_busy_stale_or_changed_never_transcodes(self, launch):
        for req, busy in [(self.request, True), (dict(self.request, job=88), False),
                          (dict(self.request, offset=1800), False)]:
            with self.assertRaises(ValueError):
                preview.clip(self.store, req, self.config, lambda: busy)
        self.path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            preview.clip(self.store, self.request, self.config, lambda: False)
        launch.assert_not_called()

    def test_incomplete_series(self):
        self.state["discs"].append(dict(state="checking"))
        with self.assertRaises(ValueError):
            preview.source(self.state, self.request, self.config)


if __name__ == "__main__":
    unittest.main()
