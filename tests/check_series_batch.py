"""Offline batch planning. All labels and title observations here are synthetic."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "arm"), str(ROOT)]
from series_guide import batch, planning, worker  # noqa: E402
from series_guide.store import Store  # noqa: E402
from preview import taxi_load  # noqa: E402


def discs(labels):
    devices = [1, 2, 0, 3, 4, 5, 7, 6]
    return [dict(drive=f"/dev/sr{drive}", labels=[label] if isinstance(label, str) else label)
            for drive, label in zip(devices, labels)]


def guide(counts):
    return dict(provider="tv", title="Taxi", year="1978",
                guide={str(s): {str(ep): f"Episode {ep}" for ep in range(1, count + 1)}
                       for s, count in enumerate(counts, 1)})


class TaxiLoad(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "arm.db")
        self.key = self.store.start(taxi_load.starting_state())["id"]
        self.tokens = [self.store.claim(m["drive"], i+1, m["labels"][0])
                       for i, m in enumerate(taxi_load.MEDIA)]

    def requests(self):
        state, _ = self.store.view()
        return [dict(disc=d["id"], job=d["job"], s=d["s"], d=d["d"], drive=d["drive"],
                     position=f'Season {d["s"]}, Disc {d["d"]}') for d in state["discs"]]

    def test_actual_eight_label_replay(self):
        pending = [self.store.begin_load(t) for t in self.tokens]
        self.assertEqual(pending, [False, False, True, False, False, False, False, True])
        self.assertEqual([r["needs_confirmation"] for r in taxi_load.example()["readings"]], pending)
        requests = self.requests()
        for i in (2, 7):
            self.assertEqual((requests[i]["s"], requests[i]["d"]), taxi_load.CONFIRMED[requests[i]["drive"]])
            self.store.confirm_load(self.key, requests[i])
        result, _ = self.store.view()
        self.assertEqual([d["source"] for d in result["discs"]].count("user"), 2)
        self.assertTrue(all(d["state"] == "checking" for d in result["discs"]))
        self.assertEqual([d["label"] for d in result["discs"]], [m["labels"][0] for m in taxi_load.MEDIA])

    def test_correct_two_swapped_discs(self):
        for t in self.tokens:
            self.store.begin_load(t)
        req = self.requests()
        self.store.confirm_load(self.key, dict(req[2], position="S03D01"))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.store.confirm_load(self.key, req[7])
        self.assertEqual(self.requests()[7]["position"], "Season 1, Disc 3")
        self.store.confirm_load(self.key, self.requests()[7])
        result, _ = self.store.view()
        self.assertEqual([(d["s"], d["d"], d["drive"], d["job"]) for d in result["discs"] if d["source"] == "user"],
                         [(3, 1, "/dev/sr3", 3), (1, 3, "/dev/sr6", 8)])

    def test_invalid_and_late_confirmation(self):
        token = self.tokens[2]
        self.store.begin_load(token)
        req = self.requests()[2]
        for bad in ["S2D1", "S99D02", "S01D00", "Taxi", "Season 2, Disc 3 trailing"]:
            with self.assertRaises(ValueError):
                self.store.confirm_load(self.key, dict(req, position=bad))
            self.assertTrue(self.store.load_pending(token))
        self.store.blocked(token, "retry")
        with patch("series_guide.tray.eject_rejected", return_value="requested"):
            self.store.retry(*token, lambda: [dict(path="/dev/sr3", busy=False, bd=True)])
        new = self.store.claim("/dev/sr3", 100, "TAXI")
        self.store.begin_load(new)
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.store.confirm_load(self.key, req)
        self.assertTrue(self.store.load_pending(new))

    def test_only_uncertain_jobs_wait(self):
        with self.assertRaisesRegex(ValueError, "timed out"):
            worker.wait_for_load(self.store, self.tokens[2], 0)
        worker.wait_for_load(self.store, self.tokens[0], 0)
        self.assertFalse(self.store.load_pending(self.tokens[0]))
        self.assertTrue(self.store.load_pending(self.tokens[2]))

    def test_concurrent_independent_waiters(self):
        # Pause both ambiguity handlers at their first poll, then release them
        # independently. A database lock held across the sleep would deadlock.
        from threading import Event, local
        ready = Barrier(3)
        done = {2: Event(), 7: Event()}
        thread = local()

        def fake_sleep(_):
            ready.wait(timeout=5)
            self.assertTrue(done[thread.bay].wait(timeout=5))

        def await_disc(i):
            thread.bay = i
            worker.wait_for_load(self.store, self.tokens[i], 20)

        with patch.object(worker.time, "sleep", side_effect=fake_sleep), ThreadPoolExecutor(2) as pool:
            futures = {i: pool.submit(await_disc, i) for i in done}
            ready.wait(timeout=5)
            for i in (0, 1, 3, 4, 5, 6):
                worker.wait_for_load(self.store, self.tokens[i], 0)
            self.assertTrue(all(not f.done() for f in futures.values()))
            for i in (7, 2):
                self.store.confirm_load(self.key, self.requests()[i])
                done[i].set()
                futures[i].result(timeout=5)
                if i == 7:
                    self.assertFalse(futures[2].done())

    def test_scanner_conflict_after_confirmation(self):
        token = self.tokens[2]
        self.store.begin_load(token)
        self.store.confirm_load(self.key, self.requests()[2])
        job = SimpleNamespace(config=SimpleNamespace(MAXLENGTH=99999),
                              _series=dict(store=self.store, token=token, titles={}, probe="TAXI_S2D3"))
        with self.assertRaisesRegex(ValueError, "conflicts"):
            worker.preflight(job, "synthetic", "auto")

    def test_number_conflict_prompts_before_rip(self):
        with self.store.owned(self.tokens[0], {"checking"}) as (_, disc):
            disc["label"] = "TAXI_SEASON2_DISC3"
        self.assertTrue(self.store.begin_load(self.tokens[0]))
        state, _ = self.store.view()
        self.assertEqual(state["discs"][0]["source"], "conflict")
        with self.assertRaises(ValueError):
            self.store.reserve_outputs(self.tokens[0], [])


class Batch(unittest.TestCase):
    @staticmethod
    def observation(n):
        return dict(name=f"track_{n:02d}.mkv", index=n, sec=1450, size=3000, src=f"{n+1:02d}")

    def test_unmapped_title_after_finale(self):
        state = guide([22])
        tracks = [dict(self.observation(i), kind=kind, s=1, a=a, b=a, title="")
                  for i, (a, kind) in enumerate([(22, "episode"), (0, "unknown"), (0, "extra")])]
        disc = dict(s=1, d=4, first=22, tracks=tracks)
        files, exact, reason = planning.suggest(state, disc, [self.observation(i) for i in range(3)])
        self.assertFalse(exact)
        self.assertIn("blank", reason)
        self.assertEqual([f["a"] for f in files], [22, 0, 0])
        self.assertEqual([f["unresolved"] for f in files], [False, True, False])
        with self.assertRaisesRegex(ValueError, "Assign each track"):
            planning.naming(state, disc, files)
        disc["files"] = files
        changes = [dict(index=i, s=1, a=a, b=a, title="Behind the scenes") for i, a in enumerate([22, 0, 0])]
        edited = planning.edit(state, disc, changes)
        names, used = planning.naming(state, disc, edited)
        self.assertEqual(used, {(1, 22)})
        self.assertEqual(names[1], "Featurettes/S01D04-T01 - Behind the scenes.mkv")

    def test_guide_ends_before_the_titles_do(self):
        state = guide([22])
        disc = dict(s=1, d=4, first=22, tracks=[])
        files, exact, _ = planning.suggest(state, disc, [self.observation(0), self.observation(1)])
        self.assertFalse(exact)
        self.assertEqual([f["a"] for f in files], [22, 0])
        self.assertTrue(files[-1]["unresolved"])

    def test_combined_episode_requires_review(self):
        state = batch.preview_session(guide([6]), discs(["Taxi S1 D1"]), {(1, 1): 6})
        disc = state["discs"][0]
        files, exact, reason = planning.suggest(state, disc, [self.observation(n) for n in range(5)])
        self.assertFalse(exact)
        self.assertIn("5 titles for 6 expected episodes", reason)
        self.assertTrue(all(f["unresolved"] for f in files))
        disc["files"] = files
        changes = [dict(index=i, s=1, a=i+1, b=i+1+(i == 4)) for i in range(5)]
        names, used = planning.naming(state, disc, planning.edit(state, disc, changes))
        self.assertEqual(len(used), 6)
        self.assertEqual(names[-1], "Taxi-S01E05-E06.mkv")

    def test_mixed_labels(self):
        samples = discs(["Taxi_Season_One_Disc_Three", "TAXIS02D1", "taxi_s1_d1", "Taxi S1 Disk 2",
                         "Taxi S2D2", "Taxi S2 BD 3", "Taxi S2 DVD 4", "Taxi_S03_D001"])
        rows = batch.inspect_batch("Taxi", samples)
        self.assertFalse(any(r["reason"] for r in rows), rows)
        self.assertEqual([(r["s"], r["d"]) for r in rows],
                         [(1, 3), (2, 1), (1, 1), (1, 2), (2, 2), (2, 3), (2, 4), (3, 1)])

    def test_hold_missing_generic_wrong_and_conflicting(self):
        samples = discs(["", "S1D1", "Taxi_1978", "Taxi_D2", "Taxi_S1D3_EXTRA", "Other_Show_S2D1",
                         ["Taxi S2 D2", "Taxi S2 D3"], ["Taxi S2", "D4"]])
        self.assertTrue(all(r["reason"] for r in batch.inspect_batch("Taxi", samples)))
        with self.assertRaisesRegex(ValueError, "Resolve"):
            batch.preview_session(guide([22, 24]), samples, {})

    def test_hold_both_duplicates_even_if_spelled_differently(self):
        samples = discs([["Taxi S01D2", "Taxi S01D2"], "Taxi Season One DVD Two", "Taxi S02D02"])
        rows = batch.inspect_batch("Taxi", samples)
        self.assertEqual([bool(r["reason"]) for r in rows], [True, True, False])
        with self.assertRaisesRegex(ValueError, "per drive"):
            batch.inspect_batch("Taxi", samples + samples)

    def test_missing_predecessor_or_bad_count(self):
        for label, counts in (("Taxi S01D02", {(1, 2): 1}), ("Taxi S01D01", {(1, 1): 23}),
                              ("Taxi S01D01", {})):
            with self.subTest(label=label, counts=counts), self.assertRaises(ValueError):
                batch.preview_session(guide([22]), discs([label]), counts)

    def test_catalog_order_can_differ_from_bay_order(self):
        pack = dict(title="Taxi", provider="disc",
                    discs=[dict(s=1, d=d, first=1, tracks=[]) for d in (3, 2, 1)])
        state = batch.preview_session(pack, discs(["Taxi S1D1", "Taxi S1D3"]), {})
        self.assertEqual([(d["d"], d["drive"]) for d in state["discs"]], [(3, "/dev/sr2"), (1, "/dev/sr1")])
        with self.assertRaisesRegex(ValueError, "edition"):
            batch.preview_session(pack, discs(["Taxi S2D1"]), {})

    def test_eight_shuffled_drives_concurrent(self):
        # Deliberately mix season and tray order. Count episodes, including both
        # halves of a double, and let the final disc have a different length.
        slots = [(2, 3), (1, 4), (1, 1), (1, 3), (2, 1), (2, 4), (1, 2), (2, 2)]
        media = discs([f"TAXI_S{s:02d}_D{d:02d}" for s, d in slots])
        counts = {(s, d): n for s, season in enumerate([[6, 6, 5, 5], [6, 6, 6, 6]], 1)
                  for d, n in enumerate(season, 1)}
        state = batch.preview_session(guide([22, 24]), media, counts)
        barrier = Barrier(8)
        with TemporaryDirectory() as temp:
            store = Store(Path(temp) / "test.db")
            store.start(state)

            def claim(i):
                medium = media[i]
                barrier.wait(timeout=10)
                token = store.claim(medium["drive"], 100+i, medium["labels"][0])
                titles = {n: dict(name=f"track_{n:02d}.mkv", index=n, sec=1450, size=0, src="")
                          for n in range(counts[slots[i]])}
                job = SimpleNamespace(config=SimpleNamespace(MAXLENGTH=99999),
                                      _series=dict(store=store, token=token, titles=titles))
                worker.preflight(job, temp, "auto")

            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(claim, range(8)))
            result, _ = store.view()
        self.assertEqual([d["first"] for d in result["discs"]], [1, 7, 13, 18, 1, 7, 13, 19])
        outputs = set()
        for disc in result["discs"]:
            index = disc["job"] - 100
            self.assertEqual(slots[index], (disc["s"], disc["d"]))
            self.assertEqual(media[index]["drive"], disc["drive"])
            self.assertFalse(disc["exact"])
            names, _ = planning.naming(result, disc, disc["files"])
            outputs.update(names)
        self.assertEqual(outputs, {f"Taxi-S{s:02d}E{e:02d}.mkv" for s, n in ((1, 22), (2, 24))
                                   for e in range(1, n+1)})


if __name__ == "__main__":
    unittest.main()
