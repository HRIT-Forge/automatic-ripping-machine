"""Series compilation detection and exclusion naming, without optical hardware."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "arm"))
from series_guide.title_selection import split_play_all  # noqa: E402
from series_guide import planning  # noqa: E402


def observations(durations):
    return [dict(index=i, name=f"title_t{i:02}.mkv", sec=sec, size=sec*1000, src=str(i))
            for i, sec in enumerate(durations)]


class Selection(unittest.TestCase):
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
