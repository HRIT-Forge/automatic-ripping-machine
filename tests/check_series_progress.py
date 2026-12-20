"""Output observations do not imply verified or published episodes."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "arm"))
from series_guide.progress import annotate  # noqa: E402


class Progress(unittest.TestCase):
    def test_output_bytes_and_verification_are_separate(self):
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "job"
            raw.mkdir()
            (raw / "one.mkv").write_bytes(b"test")
            first, second = dict(name="one.mkv"), dict(name="two.mkv")
            disc = dict(state="ripping", raw=str(raw), files=[first, second])
            state = dict(discs=[disc])
            annotate(state, tmp)
            self.assertEqual(first["progress"], dict(stage="Output started", bytes=4))
            self.assertEqual(second["progress"]["stage"], "Waiting")
            disc["state"] = "verifying"
            annotate(state, tmp)
            self.assertEqual(first["progress"]["stage"], "Awaiting verification")
            first["duration"] = 1200
            annotate(state, tmp)
            self.assertEqual(first["progress"]["stage"], "Verified · awaiting save")
            disc["state"] = "verified"
            annotate(state, tmp)
            self.assertEqual(second["progress"]["stage"], "Saved & verified")

    def test_refuses_outside_paths_and_linked_outputs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "job"
            raw.mkdir()
            (root / "outside").write_bytes(b"secret")
            (raw / "link.mkv").symlink_to(root / "outside")
            items = [dict(name="../outside"), dict(name="link.mkv")]
            state = dict(discs=[dict(state="ripping", raw=str(raw), files=items)])
            annotate(state, tmp)
            self.assertTrue(all(item["progress"]["bytes"] is None for item in items))


if __name__ == "__main__":
    unittest.main()
