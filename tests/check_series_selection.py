"""Series compilation detection and exclusion naming, without optical hardware."""
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "arm"))
from series_guide.title_selection import estimate, needs_review, split_play_all  # noqa: E402
from series_guide import batch, planning, review  # noqa: E402


def observations(durations):
    return [dict(index=i, name=f"title_t{i:02}.mkv", sec=sec, size=sec*1000, src=str(i))
            for i, sec in enumerate(durations)]


class Selection(unittest.TestCase):
    def test_capture_runtime_estimate_is_optional(self):
        disc = {}
        files = observations([120, 1410, 1440, 1430, 4350])
        estimate({}, disc, files)
        self.assertEqual(disc["typical"], 1430)
        self.assertEqual([f["likely_episode"] for f in files], [False, True, True, True, False])
        self.assertTrue(all(f["unresolved"] and not f.get("skip") for f in files))
        estimate({}, disc, observations([150, 1400, 2700]))
        self.assertIsNone(disc["typical"])
        self.assertTrue(needs_review({"title_review": "capture"}, {"episode_count": 3}, [{}]*3))

    def test_scan_variation_versions_and_capture_modes(self):
        disc = {}
        state = dict(title_review="capture", runtime=1800, rip_mode="assisted")
        files = observations([1320, 1440, 1500, 1440])
        estimate(state, disc, files)
        self.assertEqual(disc["typical"], 1440)
        self.assertTrue(all(f["likely_episode"] for f in files))
        self.assertFalse(needs_review(state, disc, files))
        for i, f in enumerate(files):
            f["name"] = f"B{1+i//2}_t{i:02}.mkv"
        self.assertTrue(needs_review(state, disc, files))
        files = observations([1440, 1450, 1460, 2860, 203])
        estimate(state, disc, files)
        self.assertEqual(files[3]["hint"], "Possible double episode")
        self.assertTrue(needs_review(state, disc, files))
        self.assertFalse(needs_review(dict(state, rip_mode="automatic"), disc, files))
        self.assertTrue(needs_review(dict(state, rip_mode="manual"), disc, files))

    def test_double_episode_counts_twice_with_single_filename(self):
        files = [dict(s=1, a=5, b=6), dict(s=1, a=7, b=7)]
        disc = dict(capture=True, files=files, state="verified", id=1)
        state = dict(title="Show", folder="Show", discs=[disc])
        names, used = planning.naming(state, disc, files)
        self.assertEqual(names, ["Show-S01E05.mkv", "Show-S01E07.mkv"])
        self.assertEqual(used, {(1, 5), (1, 6), (1, 7)})
        with TemporaryDirectory() as root:
            folder = Path(root)/"tv"/"Show"
            folder.mkdir(parents=True)
            for row, name in zip(files, names):
                row.update(target=name, name=name)
                (folder/name).write_bytes(b"video")
            result = review.inventory(state, dict(RAW_PATH=root, COMPLETED_PATH=root))
            self.assertEqual(sorted((f["a"], f["b"]) for f in result["files"]), [(5, 6), (7, 7)])

    def test_combined_seasons_finish_out_of_order(self):
        guide = {str(s): {str(n): f"Episode {n}" for n in range(1, size+1)}
                 for s, size in [(1, 6), (2, 22)]}
        opts = dict(drives=["A"], seasons=[dict(s=1, through=2, count=4, per=7)])
        state = planning.make_session(opts, dict(provider="tv", title="Show", guide=guide), ["A"])
        discs = state["discs"]
        for idx, expected in [(1, "S02E02"), (3, "S02E16"), (0, "S01E01")]:
            files, confident, _ = planning.suggest(state, discs[idx], observations([1400]*7))
            self.assertFalse(confident)
            self.assertEqual(planning.code(files[0]), expected)
        self.assertEqual(files[-1]["title"], "Episode 1")
        self.assertEqual(planning.naming(state, discs[0], files)[0][-1], "Show-S02E01.mkv")
        with self.assertRaises(ValueError):
            planning.naming(state, discs[0], [dict(files[-1], s=1, a=7, b=7)])
        opts["seasons"].append(dict(s=2, count=1))
        with self.assertRaises(ValueError):
            planning.make_session(opts, dict(provider="tv", title="Show", guide=guide), ["A"])

    def test_offline_group_requires_boundaries_and_verified_predecessor(self):
        row = dict(s=7, through=8, count=2, start=23)
        opts = dict(drives=["A"], title="Show", seasons=[row])
        with self.assertRaises(ValueError):
            planning.make_session(opts, dict(provider="manual"), ["A"])
        row["totals"] = [24, 6]
        state = planning.make_session(opts, dict(provider="manual"), ["A"])
        first, second = state["discs"]
        for label, confirm in [("SHOW_SEASONS_7_AND_8_D1", False), ("Show S07 S08 Disc 1", False),
                               ("Other S07 S08 D1", True), ("Show S07 S08 D2", True)]:
            self.assertEqual(batch.check_slot("Show", first, [label])["needs_confirmation"], confirm)
        first["files"] = planning.suggest(state, first, observations([1400]*2))[0]
        first["state"] = "partial"
        self.assertIsNone(planning.group_start(state, second))
        first["state"] = "verified"
        files, _, _ = planning.suggest(state, second, observations([1400]*7))
        self.assertEqual(planning.code(files[0]), "S08E01")
        self.assertTrue(files[-1]["unresolved"])

    def test_expected_counts_are_per_disc_and_independent_of_filenames(self):
        opts = dict(title="Taxi", drives=["A"], seasons=[dict(s=1, count=3, per=[8, 8, 6]),
                                                       dict(s=2, count=4, per=6), dict(s=3, count=4)])
        session = planning.make_session(opts, dict(provider="manual"), ["A"])
        discs = session["discs"]
        self.assertEqual([d["first"] for d in discs[:7]], [1, 9, 17, 1, 7, 13, 19])
        self.assertEqual([d["episode_count"] for d in discs[:4]], [8, 8, 6, 6])
        self.assertFalse(needs_review(session, discs[0], [{}]*8))
        self.assertTrue(needs_review(session, discs[0], [{}]*9))
        self.assertTrue(needs_review(session, discs[0], [{}]*7))
        self.assertTrue(needs_review(session, discs[7], [{}]*5))
        self.assertTrue(needs_review(dict(title_review="always"), discs[0], [{}]*8))
        retry = dict(retry_source={"raw": "saved"})
        self.assertTrue(needs_review(session, retry, [{}]*16))
        retry["episode_count"] = 8
        self.assertTrue(needs_review(session, retry, [{}]*16))
        retry["retry_source"]["selection_confirmed"] = True
        self.assertFalse(needs_review(session, retry, [{}]*16))
        opts["seasons"][0]["per"] = [8, 6]
        with self.assertRaises(ValueError):
            planning.make_session(opts, dict(provider="manual"), ["A"])

    def test_inventory_uses_disk_and_only_approved_targets(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "tv" / "Show"
            folder.mkdir(parents=True)
            (folder / "Show-S01E01-E02.mkv").write_bytes(b"saved")
            (folder / "Show-S01E04.mkv").write_bytes(b"outside")
            raw = Path(tmp) / "job"
            raw.mkdir()
            (raw / "raw.mkv").write_bytes(b"waiting")
            state = dict(folder="Show", discs=[
                dict(id=1, state="verified", files=[dict(name="one", target="Show-S01E01-E02.mkv"),
                                                     dict(name="missing", target="Show-S01E03.mkv")]),
                dict(id=2, state="review", raw=str(raw), files=[dict(name="raw.mkv", target="proposal")])])
            result = review.inventory(state, dict(COMPLETED_PATH=tmp, RAW_PATH=tmp))
            self.assertEqual(result["raw"], {2: 1})
            self.assertEqual(sorted((f["a"], f["b"]) for f in result["files"]), [(1, 2), (4, 4)])
            self.assertEqual(result["issues"], ["Outside this session · Show-S01E04.mkv",
                                                "Missing saved file · Show-S01E03.mkv"])

    def test_taxi_s4_d3_with_alternate_episode_versions(self):
        first = [1472, 1472, 1450, 1419, 1438, 1458, 1391, 1412]
        rows = observations([11512]+first+[sec+31 for sec in first])
        kept, skipped = split_play_all(rows)
        self.assertEqual(kept, rows[1:])
        self.assertEqual([r["index"] for r in skipped], [0])
        rows[0]["sec"] += 60
        self.assertEqual(split_play_all(rows), (rows, []))

    def test_taxi_runtime_sum(self):
        for lengths in ([1472, 1471, 1476, 1470, 1477, 1477], [1392, 1508, 1503, 1497, 1504]):
            rows = observations(lengths+[sum(lengths)])
            selected, skipped = split_play_all(rows)
            self.assertEqual(selected, rows[:-1])
            self.assertEqual(skipped[0]["index"], len(lengths))

    def test_preserves_double_episode_and_only_available_compilation(self):
        for lengths in ([1470, 1470, 2940], [1470, 1470, 2940, 1470], [9000], [600, 900, 2000, 3500],
                        [1470, 1470, 1470, 5000], [1470, 1470, 1470, 4410, 4410]):
            rows = observations(lengths)
            self.assertEqual(split_play_all(rows), (rows, []))

    def test_catalog_episode_signature_takes_precedence(self):
        rows = observations([1470, 1470, 1470, 4410])
        self.assertEqual(split_play_all(rows, [dict(rows[-1], a=4)]), (rows, []))

    def test_selected_numbering_does_not_count_compilation(self):
        rows = observations([1470, 4410, 1470, 1470])
        kept, skipped = split_play_all(rows)
        session = dict(title="Show", guide={})
        disc = dict(tracks=[], first=1, s=1, d=1, files=[])
        files, _, _ = planning.suggest(session, disc, kept)
        self.assertEqual([f["a"] for f in files], [1, 2, 3])
        self.assertEqual(skipped[0]["index"], 1)

    def test_review_skip_reserves_no_episode_and_no_destination(self):
        session = dict(title="Show", guide={})
        files = [dict(index=i, name=f"title{i}.mkv", s=1, a=i+1, b=i+1, title="") for i in range(4)]
        disc = dict(s=1, d=1, files=files)
        edited = planning.edit(session, disc, [dict(f, skip=i == 3) for i, f in enumerate(files)])
        names, episodes = planning.naming(session, disc, edited)
        self.assertEqual(names, ['Show-S01E01.mkv', 'Show-S01E02.mkv', 'Show-S01E03.mkv', None])
        self.assertEqual(episodes, {(1, 1), (1, 2), (1, 3)})
        with self.assertRaises(ValueError):
            planning.edit(session, disc, [dict(f, skip=True) for f in files])


if __name__ == "__main__":
    unittest.main()
