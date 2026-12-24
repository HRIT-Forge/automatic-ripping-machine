"""Output observations do not imply verified or published episodes."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "arm"))
from series_guide.progress import annotate  # noqa: E402


class Progress(unittest.TestCase):
    def test_capture_tracks_one_writer_and_defers_episode_suggestions(self):
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "job"
            raw.mkdir()
            files = [dict(index=i, name=f"title_t0{i}.mkv", unresolved=True) for i in range(3)]
            for item in files[:2]:
                (raw / item["name"]).write_bytes(b"data")
            disc = dict(capture=True, writing_index=1, state="ripping", raw=str(raw), files=files)
            annotate(dict(discs=[disc]), tmp)
            self.assertEqual([f["progress"]["status"] for f in files], ["unchecked", "writing", "waiting"])
            self.assertFalse(any("suggestion" in f for f in files))

    def test_alternate_names_report_progress_without_changing_episode_mapping(self):
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "job"
            raw.mkdir()
            (raw / "B9_t00.mkv").write_bytes(b"copying")
            item = dict(name="title_t00.mkv", a=1, b=1)
            state = dict(discs=[dict(state="ripping", raw=str(raw), files=[item])])
            annotate(state, tmp)
            self.assertEqual(item["progress"]["bytes"], 7)
            self.assertEqual(item["progress"]["status"], "writing")
            self.assertEqual(item["name"], "title_t00.mkv")
            self.assertEqual(item["a"], 1)
            self.assertNotIn("duration", item)
            (raw / "other_t00.mkv").write_bytes(b"ambiguous")
            annotate(state, tmp)
            self.assertIsNone(item["progress"]["bytes"])

    def test_output_bytes_and_verification_are_separate(self):
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "job"
            raw.mkdir()
            (raw / "one.mkv").write_bytes(b"test")
            first, second = dict(name="one.mkv"), dict(name="two.mkv")
            disc = dict(state="ripping", raw=str(raw), files=[first, second])
            state = dict(discs=[disc])
            annotate(state, tmp)
            self.assertEqual(first["progress"], dict(stage="Writing", bytes=4, status="writing", expected_bytes=None))
            self.assertEqual(second["progress"]["stage"], "Waiting")
            disc["state"] = "verifying"
            annotate(state, tmp)
            self.assertEqual(first["progress"]["stage"], "Present · verification needed")
            first["duration"] = 1200
            annotate(state, tmp)
            self.assertEqual(first["progress"]["stage"], "Video and runtime passed · awaiting save")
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

    def test_legacy_failure_excludes_compilation_and_preserves_episode_gap(self):
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "job"
            raw.mkdir()
            files = [dict(index=i, name=f"B{i+1}_t{i:02}.mkv", sec=1200, unresolved=True,
                          expected_bytes=1000) for i in range(6)]
            files.append(dict(index=6, name="B7_t06.mkv", sec=7200))
            for i in (0, 1, 2, 4, 5):
                (raw / files[i]["name"]).write_bytes(b"x"*(800 if i == 4 else 1000))
            disc = dict(s=2, d=3, first_unknown=True, state="blocked", raw=str(raw), files=files)
            previous = dict(s=2, d=2, state="verified", files=[dict(a=7, b=12)])
            state = dict(discs=[previous, disc], guide={"2": {str(i): f"Episode {i}" for i in range(1, 25)}})
            annotate(state, tmp)
            self.assertTrue(files[-1]["skip"])
            self.assertEqual(files[3]["progress"]["status"], "missing")
            self.assertEqual(files[3]["suggestion"]["a"], 16)
            self.assertEqual(files[4]["suggestion"]["a"], 17)
            self.assertIn("VBR", files[4]["progress"]["warning"])
            self.assertEqual(files[4]["progress"]["status"], "unchecked")
            self.assertEqual(files[4]["progress"]["expected_bytes"], 1000)
            disc["state"] = "review"
            files[3].update(skip=True, check_error="Missing · file was not written")
            annotate(state, tmp)
            self.assertEqual(files[4]["suggestion"]["a"], 17)


class FollowUpReport(unittest.TestCase):
    def test_report_retains_gap_and_excludes_play_all_and_recovered_discs(self):
        from series_guide.report import rows, render
        missing = dict(name="B4_t03.mkv", index=3, sec=1477, s=2, a=0, b=0, skip=True,
                       check_error="Missing file", missing_episode=dict(s=2, a=16, b=16, basis="Assigned episode"))
        combined = dict(name="B7_t06.mkv", index=6, sec=8864, skip=True, play_all_candidate=True,
                        check_error="Missing file")
        state = dict(title="Taxi", guide={}, discs=[dict(id=1, s=2, d=3, state="partial", raw="/raw/disc",
                     drive="/dev/sr5", files=[missing, combined]),
                     dict(id=2, s=2, d=4, state="verified", files=[missing])])
        self.assertEqual(len(rows(state)), 1)
        self.assertEqual(rows(state)[0][5], "S02E16")
        self.assertIn("B4_t03.mkv", render(state))
        self.assertNotIn("B7_t06", render(state))
        state["discs"][0].update(state="insert", files=[], attempts=[dict(raw="/raw/old", files=[missing])])
        self.assertEqual(rows(state)[0][8], "/raw/old")
        self.assertEqual(state["discs"][0]["files"], [])


if __name__ == "__main__":
    unittest.main()
