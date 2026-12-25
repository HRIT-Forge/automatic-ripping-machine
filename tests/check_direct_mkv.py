"""Run in its own Python process. Only the standard library and ARM sources are needed."""
from concurrent.futures import ThreadPoolExecutor
from importlib.machinery import ModuleSpec
import logging
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if __name__ != "__main__":
    raise ImportError("Run this isolated check with python3 -B tests/check_direct_mkv.py")

# Import the real ripper modules without initializing Flask, the database or optical hardware.
for package in ("arm", "arm.ripper"):
    module = ModuleType(package)
    module.__spec__ = ModuleSpec(package, loader=None, is_package=True)
    module.__path__ = [str(ROOT.joinpath(*package.split(".")))]
    sys.modules[package] = module
for name in ("bcrypt requests apprise psutil netifaces arm.config arm.config.config arm.ui arm.models "
             "arm.ripper.ProcessHandler arm.ripper.apprise_bulk arm.ripper.handbrake arm.ripper.ffmpeg "
             "arm.models.job arm.models.user arm.models.notifications arm.models.track "
             "arm.models.system_drives").split():
    sys.modules[name] = MagicMock()
from arm.ripper import utils, arm_ripper, direct_mkv, makemkv  # noqa: E402

logging.disable(logging.CRITICAL)
utils.cfg.arm_config = {"DELRAWFILES": True, "ALLOW_DUPLICATES": True}
utils.database_updater = lambda values, job: vars(job).update(values)
for name in ("save_disc_poster", "notify", "scan_emby", "set_permissions"):
    setattr(utils, name, MagicMock())


class Tracks(list):
    def filter_by(self, **filters):
        return Tracks(t for t in self if all(getattr(t, k) == v for k, v in filters.items()))


class DirectMKV(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.raw = self.root / "raw" / "Show"
        self.raw.mkdir(parents=True)
        self.final = self.root / "completed" / "tv" / "Show (2020)"
        config = NS(TRANSCODE_PATH=str(self.root / "transcode"), COMPLETED_PATH=str(self.root / "completed"),
                    RAW_PATH=str(self.root / "raw"), SKIP_TRANSCODE=True, NOTIFY_RIP=False, NOTIFY_TRANSCODE=False,
                    MAINFEATURE=False, RIPMETHOD="mkv", EXTRAS_SUB="extras", DEST_EXT="mkv", MINLENGTH=1,
                    MAXLENGTH=99999, MKV_ARGS="", LOGPATH=str(self.root))
        self.job = NS(config=config, video_type="series", title="Show", title_manual=None, year="2020",
                      hasnicetitle=True, disctype="bluray", devpath="/dev/sr0", status="active", drive=NS(mdisc=0),
                      stage="123456", job_id=99, path=None, tracks=Tracks())
        self.first = self.add_track("title_t00.mkv", b"first episode")
        self.recursive = patch.object(utils, "delete_raw_files", side_effect=AssertionError("recursive cleanup"))
        self.recursive.start()
        self.addCleanup(self.recursive.stop)

    def add_track(self, name, payload):
        path = self.raw / name
        path.write_bytes(payload)
        self.job.tracks.append(NS(filename=name, ripped=True, source="MakeMKV", main_feature=False))
        return path

    def rip(self, before_transfer=None):
        def disc(job):
            if before_transfer:
                before_transfer()
            return str(self.raw)
        with patch.object(makemkv, "makemkv", side_effect=disc):
            arm_ripper.rip_visual_media(False, self.job, "test.log", 0)

    def test_same_disk_series(self):
        self.add_track("title_t01.mkv", b"second")
        self.rip()
        self.assertEqual((self.final / self.first.name).read_bytes(), b"first episode")
        self.assertEqual((self.final / "title_t01.mkv").read_bytes(), b"second")
        self.assertFalse(self.raw.exists())

    def test_movie_and_extras(self):
        self.job.video_type = "movie"
        self.add_track("bonus.mkv", b"short")
        self.rip()
        final = Path(self.job.path)
        self.assertEqual((final / "Show (2020).mkv").read_bytes(), b"first episode")
        self.assertEqual((final / "extras" / "bonus.mkv").read_bytes(), b"short")

    def test_empty_track_db_after_good_rip(self):
        self.job.tracks.clear()
        with self.assertRaisesRegex(utils.RipperException, "No tracks selected"):
            self.rip()
        self.assertEqual(self.first.read_bytes(), b"first episode")

    def test_unlisted_episode_blocks_entire_job(self):
        other = self.raw / "title_t01.mkv"
        other.write_bytes(b"second")
        with self.assertRaisesRegex(utils.RipperException, "Unlisted"):
            self.rip()
        self.assertTrue(self.first.is_file() and other.is_file())
        self.assertEqual(list(self.final.iterdir()), [])

    def test_wrong_episode_is_never_substituted(self):
        other = self.first.rename(self.raw / "title_t01.mkv")
        with self.assertRaisesRegex(utils.RipperException, "Missing MKVs"):
            self.rip()
        self.assertEqual(other.read_bytes(), b"first episode")

    def test_invalid_or_missing_names(self):
        self.final.mkdir(parents=True)
        for name in (None, "", "  ", "../title_t00.mkv", "broken.mp4"):
            with self.subTest(name=name), self.assertRaisesRegex(utils.RipperException, "invalid MKV"):
                self.job.tracks[0].filename = name
                direct_mkv.transfer(self.job, self.raw, self.final, "Show (2020)")
        self.assertTrue(self.first.is_file())

    def test_duplicate_track_name(self):
        self.job.tracks.append(self.job.tracks[0])
        with self.assertRaisesRegex(utils.RipperException, "Duplicate"):
            self.rip()
        self.assertTrue(self.first.is_file())

    def test_manual_selection_does_not_require_unselected_files(self):
        self.job.tracks.append(NS(filename="unselected.mkv", ripped=True, process=False))
        self.job.tracks[0].process = True
        self.job.tracks[0].track_number = "0"
        self.job.tracks[0].length = 2500
        self.job.no_of_titles = 2
        with patch.object(makemkv, "run", return_value=iter(())), \
             patch.object(makemkv, "progress_log", return_value=str(self.root / "progress")):
            makemkv.process_single_tracks(self.job, str(self.raw), "manual")
        self.rip()
        self.assertEqual((self.final / self.first.name).read_bytes(), b"first episode")

    def test_destination_vanishes_before_verification(self):
        def publish(src, dst, allow_link):
            dst.write_bytes(src.read_bytes())
            if src.name == "title_t01.mkv":
                (self.final / self.first.name).unlink()
        other = self.add_track("title_t01.mkv", b"second")
        with patch.object(direct_mkv, "_publish", publish), self.assertRaises(utils.RipperException):
            self.rip()
        self.assertEqual(self.first.read_bytes(), b"first episode")
        self.assertEqual(other.read_bytes(), b"second")

    def test_zero_length_file(self):
        self.first.write_bytes(b"")
        with self.assertRaises(utils.RipperException):
            self.rip()
        self.assertTrue(self.first.is_file())

    def test_collision(self):
        dest = self.final / self.first.name
        with self.assertRaises(utils.RipperException):
            self.rip(lambda: dest.write_bytes(b"earlier disc"))
        self.assertEqual(dest.read_bytes(), b"earlier disc")
        self.assertEqual(self.first.read_bytes(), b"first episode")

    def test_late_collision(self):
        dest = self.final / self.first.name

        def competing_job(src, path):
            path.write_bytes(b"other job")
            raise FileExistsError(str(path))
        with patch.object(os, "link", competing_job), self.assertRaises(utils.RipperException):
            self.rip()
        self.assertEqual(dest.read_bytes(), b"other job")
        self.assertEqual(self.first.read_bytes(), b"first episode")

    def test_disk_full_on_second_track(self):
        second = self.add_track("title_t01.mkv", b"second")
        with patch.object(os, "link", side_effect=OSError("different mount")), \
             patch.object(os, "fsync", side_effect=[None, OSError("disk full")]), \
             self.assertRaisesRegex(utils.RipperException, "disk full"):
            self.rip()
        self.assertEqual(self.first.read_bytes(), b"first episode")
        self.assertEqual(second.read_bytes(), b"second")
        self.assertFalse((self.final / second.name).exists())

    def test_copy_fallback(self):
        with patch.object(os, "link", side_effect=OSError("different mount")):
            self.rip()
        self.assertEqual((self.final / self.first.name).read_bytes(), b"first episode")
        self.assertFalse(self.raw.exists())

    def test_corruption_same_size(self):
        def corrupt(fd):
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, b"X")
        with patch.object(os, "link", side_effect=OSError("different mount")), \
             patch.object(os, "fsync", corrupt), self.assertRaisesRegex(utils.RipperException, "verification failed"):
            self.rip()
        self.assertEqual(self.first.read_bytes(), b"first episode")
        self.assertFalse((self.final / self.first.name).exists())

    def test_delraw_disabled_keeps_independent_copy(self):
        with patch.dict(utils.cfg.arm_config, DELRAWFILES=False):
            self.rip()
        (self.final / self.first.name).write_bytes(b"changed")
        self.assertEqual(self.first.read_bytes(), b"first episode")

    def test_sidecar_survives(self):
        other = self.raw / "unrelated.txt"
        other.write_bytes(b"notes")
        self.rip()
        self.assertEqual(other.read_bytes(), b"notes")

    def test_manual_title_supplied_before_start(self):
        self.final.mkdir(parents=True)
        (self.final / self.first.name).write_bytes(b"earlier disc")
        self.job.title_manual = "Show"
        self.rip()
        self.assertEqual((self.final / self.first.name).read_bytes(), b"earlier disc")
        self.assertEqual((Path(self.job.path) / self.first.name).read_bytes(), b"first episode")

    def test_late_title_and_nonempty_old_directory(self):
        self.final.mkdir(parents=True)
        (self.final / self.first.name).write_bytes(b"earlier disc")
        self.job.title = "Unknown"

        def rename():
            (Path(self.job.path) / "preserve.txt").write_bytes(b"keep")
            self.job.title_manual = "Show"
        self.rip(rename)
        self.assertEqual((self.final / self.first.name).read_bytes(), b"earlier disc")
        self.assertEqual((self.final.parent / "Unknown (2020)" / "preserve.txt").read_bytes(), b"keep")
        self.assertEqual((Path(self.job.path) / self.first.name).read_bytes(), b"first episode")

    def test_eight_drives_same_title(self):
        count = 8
        barrier = Barrier(count)

        def reserve(n):
            job = NS(config=self.job.config, title="Same", stage=str(n))
            barrier.wait(timeout=10)
            return makemkv.setup_rawpath(job, str(self.raw.parent / job.title))
        with ThreadPoolExecutor(max_workers=count) as executor:
            paths = list(executor.map(reserve, range(count)))
        self.assertEqual(len(set(paths)), count)
        self.assertTrue(all(Path(p).is_dir() for p in paths))

    def test_raw_reservation_failure_stops_rip(self):
        with patch.object(os, "makedirs", side_effect=PermissionError("access denied")), \
             self.assertRaises(PermissionError):
            makemkv.setup_rawpath(self.job, str(self.raw.parent / "new"))

    def test_series_preflight_filters_combined_title_before_mapping(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.store import Store
        store = Store(self.root / "arm.db")
        opts = dict(title="Show", drives=["/dev/sr0"], seasons=[dict(s=1, count=1, per=3)])
        store.start(planning.make_session(opts, dict(provider="manual"), opts["drives"]))
        token = store.claim("/dev/sr0", 1, "Show_S1D1")
        store.begin_load(token)
        titles = {i: dict(index=i, name=f"t{i}.mkv", sec=sec, src=str(i), size=1000*sec)
                  for i, sec in enumerate([1470, 1471, 1472, 4413])}
        self.job._series = dict(store=store, token=token, titles=titles)
        worker.preflight(self.job, self.raw, "auto")
        self.assertEqual(self.job._series["selected_indices"], [0, 1, 2])
        disc = store.view()[0]["discs"][0]
        self.assertEqual([f["name"] for f in disc["files"]], ["t0.mkv", "t1.mkv", "t2.mkv"])
        self.assertEqual(disc["skipped_titles"][0]["name"], "t3.mkv")
        self.assertFalse(disc["exact"])

    def test_missing_retry_reviews_unselected_scan_before_reuse(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.store import Store
        store = Store(self.root / "arm.db")
        opts = dict(title="Show", drives=["/dev/sr0"], seasons=[dict(s=1, count=1, per=8)])
        store.start(planning.make_session(opts, dict(provider="manual"), opts["drives"]))
        token = store.claim("/dev/sr0", 1, "Show_S1D1")
        store.begin_load(token)
        titles = {i: dict(index=i, name=f"title_t{i:02d}.mkv", sec=1400+i, src=str(i), size=1000)
                  for i in range(16)}
        with store.owned(token, {"checking"}) as (_, disc):
            disc.update(state="blocked", raw=str(self.raw), files=list(titles.values()))
            disc["files"][0].update(duration=1400, stamp=list(direct_mkv._stamp(self.first)))
        new = self.raw.parent / "retry"
        new.mkdir()

        def retry(job):
            with patch("arm.series_guide.tray.eject_rejected", return_value="requested"):
                store.retry(*token, lambda: [dict(path="/dev/sr0", busy=False, bd=False)], mode="missing")
            claimed = store.claim("/dev/sr0", job, "Show_S1D1")
            store.begin_load(claimed)
            self.job._series = dict(store=store, token=claimed, titles=titles, selection_timeout=2)
            return claimed

        token = retry(2)

        def choose(_):
            self.assertEqual(list(new.iterdir()), [])
            self.assertEqual(store.view()[0]["discs"][0]["state"], "selecting")
            store.select_titles(token, list(range(8)))

        with patch.object(worker.time, "sleep", side_effect=choose), patch.object(worker, "check_video"):
            worker.preflight(self.job, new, "auto")
        self.assertEqual(self.job._series["selected_indices"], list(range(1, 8)))
        self.assertTrue((new / self.first.name).samefile(self.first))
        disc = store.view()[0]["discs"][0]
        self.assertEqual(len(disc["skipped_titles"]), 8)
        self.assertTrue(disc["selection_confirmed"])
        store.blocked(token, "interrupted")
        token = retry(3)
        (self.raw.parent / "another").mkdir()
        with patch.object(worker, "check_video"), \
                patch.object(worker.time, "sleep", side_effect=AssertionError("already confirmed")):
            worker.preflight(self.job, self.raw.parent / "another", "auto")
        self.assertEqual(self.job._series["selected_indices"], list(range(1, 8)))

    def test_choose_interleaved_titles_before_copying(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.store import Store

        store = Store(self.root / "arm.db")
        drives = ["/dev/sr0", "/dev/sr1"]
        opts = dict(title="Show", drives=drives, seasons=[dict(s=1, count=2, per=[8, 6])])
        store.start(planning.make_session(opts, dict(provider="manual"), drives))
        token = store.claim(drives[0], 1, "Show_S1D1")
        store.begin_load(token)
        titles = {i: dict(index=i, name=f"title_t{i:02d}.mkv", sec=1400+i, src=str(i), size=1000)
                  for i in range(16)}
        self.job._series = dict(store=store, token=token, titles=titles)
        self.job.tracks = Tracks(NS(track_number=str(i), filename=f["name"], length=f["sec"], process=False)
                                 for i, f in titles.items())
        self.job.no_of_titles = 16
        picks = [0, 3, 4, 5, 8, 11, 12, 15]

        def choose(_):
            run.assert_not_called()
            self.assertEqual(store.view()[0]["discs"][0]["state"], "selecting")
            self.assertTrue(store.claim(drives[1], 2, "Show_S1D2"))
            for bad in ([], [1, 1], [16], [True], ["2"]):
                with self.assertRaises(ValueError):
                    store.select_titles(token, bad)
            store.select_titles(token, picks)
            with self.assertRaises(ValueError):
                store.select_titles(token, [1])

        with patch.object(makemkv, "get_track_info", return_value=True), \
                patch.object(utils, "get_drive_mode", return_value="auto"), \
                patch.object(worker.time, "sleep", side_effect=choose), \
                patch.object(makemkv, "progress_log", return_value=str(self.root / "progress")), \
                patch.object(makemkv, "run", side_effect=lambda *args: iter(())) as run:
            makemkv.makemkv_mkv(self.job, str(self.raw))
        commands = [c.args[0] for c in run.call_args_list]
        self.assertEqual([int(c[c.index("dev:/dev/sr0")+1]) for c in commands], picks)
        disc = store.view()[0]["discs"][0]
        self.assertEqual([f["index"] for f in disc["files"]], picks)
        self.assertEqual(len(disc["skipped_titles"]), 8)
        self.assertTrue(all(f["unresolved"] for f in disc["files"]))
        with self.assertRaises(ValueError):
            store.select_titles(token, [2])

    def test_batch_selection_is_atomic_and_reserves_numbers_before_copy(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.store import Store
        store = Store(self.root / "arm.db")
        drives = ["/dev/sr0", "/dev/sr1"]
        opts = dict(title="Show", year=2020, drives=drives, titleReview="batch",
                    seasons=[dict(s=1, through=2, totals=[2, 4], count=2)])
        state = store.start(planning.make_session(opts, dict(provider="manual"), drives))
        key = state["id"]
        tokens = [store.claim(path, i+1, f"Show_S1D{i+1}") for i, path in enumerate(drives)]
        for token in tokens:
            store.begin_load(token)
            with store.owned(token, {"checking"}) as (_, d):
                files = [dict(name=f"title_t{i:02d}.mkv", index=i, sec=1400, s=1, a=0, b=0,
                              title="", unresolved=True) for i in range(4)]
                d.update(state="selecting", files=files, raw=str(self.raw), skipped_titles=[])
        first = dict(disc=1, job=1, choices=[dict(index=i, s=1, a=n) for n, i in enumerate([0, 2], 1)])
        second = dict(disc=2, job=2, choices=[dict(index=0, s=2, a=1)])
        for invalid in [[second], [first, dict(second, job=3)], [first, first],
                        [first, dict(second, choices=[dict(index=0, s=2, a=2)])]]:
            with self.assertRaises(ValueError):
                store.approve_scans(key, invalid)
            self.assertTrue(all(store.selection_pending(t) for t in tokens))
        store.approve_scans(key, [first, second])
        config = dict(vars(self.job.config), DELRAWFILES=False)
        Path(config["COMPLETED_PATH"]).mkdir()
        with patch.object(worker, "check_video", return_value=1400), patch.object(worker, "process_identity", return_value=[1, 1]):
            rows = worker._wait_for_titles(store, tokens[1], 1)
            self.assertEqual(planning.code(rows[0]), "S02E01")
            self.assertTrue(worker.verify(store, tokens[1], self.raw, config))
            worker.publish(store, tokens[1], config)
            self.assertTrue((self.final / "Show-S02E01.mkv").exists())
            rows = worker._wait_for_titles(store, tokens[0], 1)
            self.assertEqual([planning.code(f) for f in rows], ["S01E01", "S01E02"])
            with self.assertRaisesRegex(ValueError, "not written"):
                worker.verify(store, tokens[0], self.raw, config)
        self.assertEqual([d["state"] for d in store.view()[0]["discs"]], ["blocked", "verified"])
        self.assertFalse((self.final / "Show-S01E01.mkv").exists())

    def test_timeout_preserves_extras_and_versions_skips_clear_compilation(self):
        from arm.series_guide import planning, worker, tray
        from arm.series_guide.store import Store
        store = Store(self.root / "arm.db")
        drives = ["/dev/sr0"]
        opts = dict(title="Show", drives=drives, total=1, titleReview="capture", ripMode="assisted")
        store.start(planning.make_session(opts, dict(provider="manual"), drives))
        token = store.claim(drives[0], 1, "VOL")
        store.begin_load(token)
        titles = {i: dict(index=i, name=f"title_t{i:02d}.mkv", sec=sec, src=str(i), size=10000)
                  for i, sec in enumerate([1400, 1420, 1410, 4230, 740])}
        self.job._series = dict(store=store, token=token, titles=titles, selection_timeout=0)
        for i, name in enumerate(("A1_t00.mkv", "A1_t01.mkv", "A2_t02.mkv", "title_t03.mkv", "A2_t04.mkv")):
            titles[i]["name"] = name
        worker.preflight(self.job, self.raw, "auto")
        self.assertEqual(self.job._series["selected_indices"], [0, 1, 2, 4])
        disc = store.view()[0]["discs"][0]
        self.assertTrue(disc["timeout_used"])
        self.assertEqual([f["index"] for f in disc["skipped_titles"]], [3])

    def test_edited_selection_then_add_only_selected_extras(self):
        from arm.series_guide import planning, worker, tray
        from arm.series_guide.store import Store
        store = Store(self.root / "arm.db")
        drives = ["/dev/sr0"]
        opts = dict(title="Show", drives=drives, total=1, titleReview="capture", ripMode="assisted")
        store.start(planning.make_session(opts, dict(provider="manual"), drives))
        token = store.claim(drives[0], 1, "VOL")
        store.begin_load(token)
        titles = {i: dict(index=i, name=f"title_t{i:02d}.mkv", sec=sec, src=str(i), size=10000)
                  for i, sec in enumerate([1400, 1420, 1410, 4230, 630])}
        self.job._series = dict(store=store, token=token, titles=titles, selection_timeout=0)
        with patch.object(worker.time, "sleep", side_effect=lambda _: store.select_titles(token, [0, 1, 2])), \
                patch.object(worker.time, "monotonic", return_value=0):
            self.job._series["selection_timeout"] = 30
            worker.preflight(self.job, self.raw, "auto")
        self.assertEqual(self.job._series["selected_indices"], [0, 1, 2])
        for i in (1, 2):
            (self.raw / titles[i]["name"]).write_bytes(b"episode")
        with patch.object(worker, "check_video", side_effect=lambda path, sec: sec):
            worker.verify(store, token, self.raw, vars(self.job.config))
        disc = store.view()[0]["discs"][0]
        self.assertFalse(disc["timeout_used"])
        self.assertEqual([f["index"] for f in disc["skipped_titles"]], [3, 4])
        inventory = MagicMock(return_value=[dict(path=drives[0], busy=False)])
        with patch.object(tray, "open_empty", return_value="requested"):
            store.retry(*token, inventory, "additional", drives[0], [4])
            store.restore_capture((token[0], token[1], None))
            self.assertEqual(store.view()[0]["discs"][0]["job"], 1)
            store.retry(*token, inventory, "additional", drives[0], [4])
        token = store.claim(drives[0], 2, "VOL")
        store.begin_load(token)
        self.job._series = dict(store=store, token=token, titles=titles, selection_timeout=0)
        new = self.raw.parent / "another"
        new.mkdir()
        with patch.object(worker, "check_video", side_effect=lambda path, sec: sec):
            worker.preflight(self.job, new, "auto")
            self.assertEqual(self.job._series["selected_indices"], [4])
            self.assertTrue((new / "title_t00.mkv").samefile(self.raw / "title_t00.mkv"))
            (new / titles[4]["name"]).write_bytes(b"extra")
            worker.verify(store, token, new, vars(self.job.config))
        self.assertEqual([f["index"] for f in store.view()[0]["discs"][0]["files"]], [0, 1, 2, 4])

    def test_automatic_capture_copies_all_scanned_titles_without_waiting(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.store import Store
        store = Store(self.root / "arm.db")
        drives = ["/dev/sr0"]
        opts = dict(title="Show", drives=drives, total=1, titleReview="capture", ripMode="automatic")
        store.start(planning.make_session(opts, dict(provider="manual"), drives))
        token = store.claim(drives[0], 1, "VOL")
        store.begin_load(token)
        titles = {i: dict(index=i, name=f"title_t{i:02d}.mkv", sec=sec, src=str(i), size=10000)
                  for i, sec in enumerate([1400, 1420, 1410, 4230])}
        self.job._series = dict(store=store, token=token, titles=titles)
        with patch.object(worker, "_wait_for_titles", side_effect=AssertionError):
            worker.preflight(self.job, self.raw, "auto")
        self.assertEqual(self.job._series["selected_indices"], [0, 1, 2, 3])
        self.assertEqual(store.view()[0]["discs"][0]["state"], "ripping")

    def test_capture_defers_all_names_until_every_disc_is_verified(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.store import Store
        store = Store(self.root / "arm.db")
        drives = ["/dev/sr0"]
        opts = dict(drives=drives, total=2, titleReview="capture")
        pack = dict(provider="tv", title="Show", year=2020, runtime=1440,
                    guide={"1": {"1": "Pilot"}, "2": {"1": "Return"}})
        state = store.start(planning.make_session(opts, pack, drives))
        config = dict(vars(self.job.config), DELRAWFILES=False)
        Path(config["COMPLETED_PATH"]).mkdir()
        items = []
        key = state["id"]
        for n in (1, 2):
            token = store.claim(drives[0], n, f"SHOW_SEASONS_7_AND_8_D{n}")
            self.assertFalse(store.begin_load(token))
            raw = self.raw if n == 1 else self.raw.with_name("Show2")
            raw.mkdir(exist_ok=True)
            titles = {i: dict(index=i, name=f"title_t{i:02d}.mkv", sec=sec, src=str(i), size=10000)
                      for i, sec in enumerate([1400, 218, 1420])}
            self.job._series = dict(store=store, token=token, titles=titles)

            def choose(_):
                disc = store.view()[0]["discs"][n-1]
                self.assertEqual(disc["state"], "selecting")
                self.assertEqual([f["likely_episode"] for f in disc["files"]], [True, False, True])
                self.assertTrue(all(not f["a"] and f["unresolved"] for f in disc["files"]))
                store.select_titles(token, [0, 1] if n == 1 else [0])

            with patch.object(worker.time, "sleep", side_effect=choose):
                worker.preflight(self.job, raw, "auto")
            for i in self.job._series["selected_indices"]:
                (raw / titles[i]["name"]).write_bytes(b"selected")
            with patch.object(worker, "check_video", side_effect=lambda path, sec: sec):
                self.assertFalse(worker.verify(store, token, raw, config))
            changes = [dict(index=0, s=n, a=1, b=1)]
            if n == 1:
                changes.append(dict(index=1, s=1, a=0, b=0, title="Behind the scenes"))
                with self.assertRaisesRegex(ValueError, "Finish ripping"):
                    store.reserve_outputs(token, changes)
            items.append(dict(disc=n, job=n, changes=changes))
            self.assertFalse(self.final.exists())
        duplicate = dict(items[1], changes=[dict(index=0, s=1, a=1, b=1)])
        with self.assertRaisesRegex(ValueError, "same episode"):
            store.prepare_names(key, [items[0], duplicate])
        previews = store.prepare_names(key, items)
        self.assertEqual(previews[1], ["Show-S02E01.mkv"])
        self.assertIn("Featurettes/Disc-01-T01", previews[0][1])
        with self.assertRaisesRegex(ValueError, "together"):
            store.reserve_outputs(token, duplicate["changes"])
        with patch.object(worker, "process_identity", return_value=[1, 1]):
            for item in items:
                worker.publish(store, (key, item["disc"], item["job"]), config, item["changes"])
        self.assertTrue(all((self.final / name).is_file() for names in previews for name in names))
        self.assertFalse(store.view(key)[0]["active"])

        from arm.series_guide.rename import rename
        first = items[0]["changes"]
        rename(store, (key, 1, 1), config, [dict(first[0], b=2), first[1]], previews[0])
        updated = store.view(key)[0]["discs"][0]["files"][0]
        self.assertEqual((updated["target"], updated["b"]), ("Show-S01E01.mkv", 2))

    def series_name_verification(self):
        from arm.series_guide import planning
        from arm.series_guide.store import Store
        store = Store(self.root / "arm.db")
        opts = dict(title="Show", year=2020, drives=["/dev/sr0"], seasons=[dict(s=1, count=1)])
        store.start(planning.make_session(opts, dict(provider="manual"), opts["drives"]))
        token = store.claim("/dev/sr0", 1, "Show_S1D1")
        rows = [dict(name=f"B{i+1}_t{i:02d}.mkv", index=i, sec=1200+i,
                     s=1, a=i+1, b=i+1, title="", unresolved=False) for i in range(2)]
        with store.owned(token, {"checking"}) as (_, disc):
            disc.update(state="ripping", raw=str(self.raw), files=rows, exact=True)
        return store, token, vars(self.job.config)

    def test_series_alias_names_are_verified_reviewed_and_published(self):
        from arm.series_guide import worker
        store, token, config = self.series_name_verification()
        self.add_track("title_t01.mkv", b"second episode")
        with patch.object(worker, "check_video", side_effect=lambda p, sec: float(sec)) as probe:
            self.assertFalse(worker.verify(store, token, self.raw, config))
        self.assertEqual([c.args[0].name for c in probe.call_args_list], ["title_t00.mkv", "title_t01.mkv"])
        disc = store.view()[0]["discs"][0]
        self.assertEqual(disc["state"], "review")
        self.assertEqual([f["scan_name"] for f in disc["files"]], ["B1_t00.mkv", "B2_t01.mkv"])
        self.assertFalse(disc["exact"])
        config["DELRAWFILES"] = False
        Path(config["COMPLETED_PATH"]).mkdir()
        with patch.object(worker, "process_identity", return_value=[1, 1]):
            worker.publish(store, token, config, [dict(index=i, s=1, a=i+1, b=i+1) for i in range(2)])
        self.assertEqual((self.final / "Show-S01E01.mkv").read_bytes(), b"first episode")
        self.assertEqual((self.final / "Show-S01E02.mkv").read_bytes(), b"second episode")

    def test_series_aliases_do_not_hide_missing_titles(self):
        from arm.series_guide import worker
        store, token, config = self.series_name_verification()
        with patch.object(worker, "check_video", return_value=1200), \
                self.assertRaisesRegex(ValueError, r"1 of 2 required files were not written.*B2_t01"):
            worker.verify(store, token, self.raw, config)
        files = store.view()[0]["discs"][0]["files"]
        self.assertEqual(files[0]["name"], "title_t00.mkv")
        self.assertEqual(files[0]["duration"], 1200)
        self.assertNotIn("duration", files[1])

    def test_series_alias_requires_successful_video_check(self):
        from arm.series_guide import worker
        store, token, config = self.series_name_verification()
        with patch.object(worker, "check_video", side_effect=ValueError("Video or duration check failed")), \
                self.assertRaisesRegex(ValueError, "runtime"):
            worker.verify(store, token, self.raw, config)
        file = store.view()[0]["discs"][0]["files"][0]
        self.assertEqual(file["name"], "B1_t00.mkv")
        self.assertNotIn("scan_name", file)

    def test_series_alias_refuses_ambiguity_and_unrelated_names(self):
        from arm.series_guide import worker
        rows = [dict(name="B1_t00.mkv"), dict(name="B2_t01.mkv")]
        for present in ({"title_t00.mkv", "other_t00.mkv"}, {"episode1.mkv", "episode2.mkv"}):
            self.assertEqual(worker.match_output_names(rows, present), {})
        self.assertEqual(worker.match_output_names(rows, {"title_t00.mkv", "B2_t01.mkv"}),
                         {"B1_t00.mkv": "title_t00.mkv", "B2_t01.mkv": "B2_t01.mkv"})
        duplicate_titles = [dict(name="A_t00.mkv"), dict(name="B_t00.mkv")]
        self.assertEqual(worker.match_output_names(duplicate_titles, {"title_t00.mkv"}), {})

    def test_series_alias_rejects_symlink(self):
        from arm.series_guide import worker
        store, token, config = self.series_name_verification()
        (self.raw / "title_t01.mkv").symlink_to(self.first)
        with patch.object(worker, "check_video", return_value=1200), \
                self.assertRaisesRegex(ValueError, "failed video/runtime"):
            worker.verify(store, token, self.raw, config)

    def test_series_selection_never_requests_play_all(self):
        from arm.series_guide import worker
        self.job._series = dict(selected_indices=[0, 1, 2])
        self.job.no_of_titles = 4
        self.job.tracks = Tracks(NS(track_number=str(i), filename=f"title{i}.mkv", length=1200, process=False)
                                 for i in range(4))
        self.job.config.MINLENGTH = 600
        with patch.object(makemkv, "get_track_info", return_value=True), \
                patch.object(utils, "get_drive_mode", return_value="auto"), \
                patch.object(worker, "preflight"), \
                patch.object(makemkv, "progress_log", return_value=str(self.root / "progress")), \
                patch.object(makemkv, "run", side_effect=lambda *args: iter(())) as run:
            makemkv.makemkv_mkv(self.job, str(self.raw))
            commands = [c.args[0] for c in run.call_args_list]
            self.assertEqual([c[c.index("dev:/dev/sr0")+1] for c in commands], ["0", "1", "2"])
            self.assertTrue(all("all" not in c for c in commands))
            self.job._series["selected_indices"] = [0, 9]
            run.reset_mock()
            with self.assertRaises(utils.RipperException):
                makemkv.makemkv_mkv(self.job, str(self.raw))
            run.assert_not_called()

    def test_legacy_play_all_is_not_required_and_partial_accept_keeps_raw(self):
        from arm.series_guide import worker, recovery
        store, token, config = self.series_name_verification()
        self.first.rename(self.raw / "B1_t00.mkv")
        lengths = [1477, 1479, 1476, 1477, 1480, 1475]
        rows = [dict(name=f"B{i+1}_t{i:02}.mkv", index=i, sec=sec, s=2, a=13+i, b=13+i,
                     title="", unresolved=False) for i, sec in enumerate(lengths+[sum(lengths)])]
        for i in (1, 2, 4, 5):
            self.add_track(rows[i]["name"], b"episode")
        with store.owned(token, {"ripping"}) as (_, disc):
            disc.update(files=rows, s=2, exact=False)
        config["DELRAWFILES"] = True
        with patch.object(worker, "check_video", side_effect=lambda p, sec: float(sec)):
            with self.assertRaisesRegex(ValueError, "1 of 6 required files were not written.*B4_t03"):
                worker.verify(store, token, self.raw, config)
            disc = store.view()[0]["discs"][0]
            self.assertTrue(disc["files"][-1]["skip"])
            self.assertNotIn("B7_t06", disc["reason"])
            from arm.series_guide import tray
            with patch.object(tray, "eject_rejected", return_value="requested"):
                store.retry(*token, lambda: [dict(path="/dev/sr0", busy=False, bd=True)], "missing")
            token = token[0], token[1], None
            with patch.object(worker, "process_identity", return_value=[1, 1]):
                recovery.recheck(store, token, config, accept_partial=True)
        disc = store.view()[0]["discs"][0]
        self.assertEqual(disc["state"], "review")
        self.assertTrue(disc["incomplete"])
        self.assertIsNone(store.view()[0].get("loading"))
        self.assertEqual(disc["files"][3]["missing_episode"]["a"], 16)
        self.assertTrue(disc["files"][3]["skip"])
        Path(config["COMPLETED_PATH"]).mkdir()
        changes = [dict(index=f["index"], s=f["s"], a=f["a"], b=f["b"], skip=f.get("skip", False))
                   for f in disc["files"]]
        with patch.object(worker, "process_identity", return_value=[1, 1]):
            worker.publish(store, token, config, changes)
        self.assertEqual(store.view()[0]["discs"][0]["state"], "partial")
        self.assertEqual(len(list(self.raw.glob("*.mkv"))), 5)
        self.assertEqual(len(list(self.final.glob("*.mkv"))), 5)
        self.assertFalse((self.final / "Show-S02E16.mkv").exists())
        self.assertTrue((self.final / "Show-S02E17.mkv").exists())
        from arm.series_guide.report import rows as report_rows
        self.assertEqual(report_rows(store.view()[0])[0][5], "S02E16")
        self.assertFalse(store.view()[0]["active"])

        # A completed session can be reopened for a gap without publishing the saved tracks again.
        inventory = lambda: [dict(path="/dev/sr0", busy=False, bd=True)]
        original = {p: p.stat().st_ino for p in self.final.glob("*.mkv")}
        with patch.object(tray, "open_empty", return_value="requested"):
            store.retry(*token, inventory, "gaps")
            store.cancel_repair((token[0], token[1], None))
            self.assertEqual(store.view()[0]["discs"][0]["state"], "partial")
            self.assertFalse(store.view()[0]["active"])
            store.retry(*token, inventory, "gaps")
        token = store.claim("/dev/sr0", 88, "Show_S2D1")
        store.begin_load(token)
        new = self.raw.parent / "repair"
        new.mkdir()
        titles = {r["index"]: dict(index=r["index"], name=r["name"], sec=r["sec"], src="", size=1000)
                  for r in rows}
        self.job._series = dict(store=store, token=token, titles=titles, selection_timeout=0)
        worker.preflight(self.job, new, "auto")
        self.assertEqual(self.job._series["selected_indices"], [3])
        self.assertFalse(list(new.iterdir()))
        (new / rows[3]["name"]).write_bytes(b"recovered")
        with patch.object(worker, "check_video", return_value=1477):
            self.assertFalse(worker.verify(store, token, new, config))
        self.assertTrue(store.view()[0]["discs"][0]["files"][0]["unresolved"])
        with patch.object(worker, "process_identity", return_value=[1, 1]):
            with self.assertRaisesRegex(ValueError, "already saved"):
                worker.publish(store, token, config, [dict(index=3, s=2, a=15, b=15)])
            worker.publish(store, token, config, [dict(index=3, s=2, a=16, b=16)])
        finished = store.view()[0]
        self.assertFalse(finished["active"])
        self.assertEqual(finished["discs"][0]["state"], "verified")
        self.assertEqual(len(finished["discs"][0]["files"]), 7)
        self.assertEqual(report_rows(finished), [])
        self.assertEqual((self.final / "Show-S02E16.mkv").read_bytes(), b"recovered")
        self.assertTrue(all(p.stat().st_ino == n for p, n in original.items()))

    def test_missing_retry_reuses_only_verified_files_after_matching_scan(self):
        from arm.series_guide import worker, recovery
        store, token, config = self.series_name_verification()
        with patch.object(worker, "check_video", return_value=1200):
            with self.assertRaises(ValueError):
                worker.verify(store, token, self.raw, config)
        with patch("arm.series_guide.tray.eject_rejected", return_value="requested"):
            store.retry(*token, lambda: [dict(path="/dev/sr0", busy=False, bd=False)], mode="missing")
        disc = store.view()[0]["discs"][0]
        new = self.raw.parent / "retry"
        new.mkdir()
        rows = [dict(name=f"B{i+1}_t{i:02}.mkv", index=i, sec=1200+i) for i in range(2)]
        with patch.object(worker, "check_video", return_value=1200):
            needed = recovery.reuse_verified(disc, rows, new, config)
        self.assertEqual(needed, [1])
        self.assertTrue((new / "B1_t00.mkv").samefile(self.first))
        self.assertTrue(self.first.exists())
        self.assertFalse((new / "B2_t01.mkv").exists())
        rows[1]["sec"] = 1800
        with self.assertRaisesRegex(ValueError, "scan differs"):
            recovery.reuse_verified(disc, rows, new, config)

    def test_legacy_group_recovery_uses_fresh_runtime_and_searches_past_empty_attempt(self):
        from arm.series_guide import recovery, worker
        store, token, config = self.series_name_verification()
        old = self.raw.parent / "old"
        old.mkdir()
        empty = self.raw.parent / "empty"
        empty.mkdir()
        rows = [dict(index=i, name=f"{chr(66+i)}1_t{i:02}.mkv", src=str(i+1), sec=sec,
                     expected_bytes=992647168) for i, sec in enumerate(
                         [1467, 1475, 1444, 1472, 1373, 1431, 1469, 1474], 1)]
        legacy = [dict(index=0, name="B10_t00.mkv", sec=11605)]
        for row in rows:
            path = old / row["name"]
            path.write_bytes(b"video")
            if row["index"] == 5:
                legacy.append(dict(row, name="title_t05.mkv", sec=1304, expected_bytes=849618944,
                                   check_error="Incomplete or unreadable"))
            else:
                legacy.append(dict(row, expected_bytes=992626688, duration=row["sec"],
                                   stamp=list(direct_mkv._stamp(path))))
        other = [dict(r, index=r["index"]+8, name="other"+r["name"]) for r in rows]
        prior = dict(raw=str(old), label="Show_S1D1", files=legacy+other)
        disc = dict(label=prior["label"], retry_source=prior, skipped_titles=[legacy[0]])
        retry = self.raw.parent / "retry"
        retry.mkdir()

        def probe(path, sec):
            if path.name == "G1_t05.mkv":
                self.assertEqual(sec, 1373)
                raise ValueError("Unreadable")
            return sec

        with patch.object(worker, "check_video", side_effect=probe):
            self.assertEqual(recovery.reuse_verified(disc, rows, retry, config, scan=rows+other), [5])
        self.assertEqual(len(list(retry.iterdir())), 7)
        self.assertFalse((retry / "G1_t05.mkv").exists())
        self.first.rename(self.root / "unused.mkv")
        with store.owned(token, {"ripping"}) as (_, current):
            current.update(state="blocked", files=rows, selection_confirmed=True,
                           attempts=[prior, dict(prior, raw=str(empty))])
        with patch.object(worker, "check_video", side_effect=lambda path, sec: sec), \
                patch.object(worker, "process_identity", return_value=[1, 1]):
            recovery.recheck(store, token, config)
        result = store.view()[0]["discs"][0]
        self.assertEqual(result["state"], "review")
        self.assertEqual(len(list(self.raw.iterdir())), 8)
        self.assertTrue(all((old / r["name"]).samefile(self.raw / r["name"]) for r in rows))

    def test_missing_retry_refuses_changed_previous_file(self):
        from arm.series_guide import recovery
        disc = dict(retry_source=dict(raw=str(self.raw), files=[dict(index=0, name=self.first.name,
                    sec=1200, duration=1200, stamp=list(direct_mkv._stamp(self.first)))]))
        self.first.write_bytes(b"changed file")
        with self.assertRaisesRegex(ValueError, "output changed"):
            recovery.reuse_verified(disc, [dict(index=0, name="B1_t00.mkv", sec=1200)], self.raw, vars(self.job.config))

    def test_skipped_raw_output_is_retained_and_not_published(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.store import Store
        store = Store(self.root / "arm.db")
        opts = dict(title="Show", year=2020, drives=["/dev/sr0"], seasons=[dict(s=1, count=1)])
        store.start(planning.make_session(opts, dict(provider="manual"), opts["drives"]))
        token = store.claim("/dev/sr0", 1, "Show_S1D1")
        store.begin_load(token)
        combined = self.add_track("play_all.mkv", b"combined episodes")
        rows = [dict(name=f.name, index=i, s=1, a=i, b=i, title="", stamp=list(direct_mkv._stamp(f)))
                for i, f in enumerate((self.first, combined), 1)]
        with store.owned(token, {"checking"}) as (_, disc):
            disc.update(state="review", raw=str(self.raw), files=rows)
        config = dict(vars(self.job.config), DELRAWFILES=True)
        Path(config["COMPLETED_PATH"]).mkdir()
        worker.publish(store, token, config, [rows[0], dict(rows[1], skip=True)])
        self.assertEqual({p.name for p in self.final.iterdir()}, {"Show-S01E01.mkv"})
        self.assertEqual(combined.read_bytes(), b"combined episodes")
        self.assertFalse(self.first.exists())
        disc = store.view()[0]["discs"][0]
        self.assertTrue(disc["files"][1]["skip"])
        self.assertIsNone(disc["files"][1]["target"])
        self.assertEqual(disc["state"], "verified")

    def test_rename_disc_two_before_approving_disc_one(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.rename import rename
        from arm.series_guide.store import Store

        store = Store(self.root / "arm.db")
        opts = dict(title="Show", year=2020, drives=["/dev/sr0", "/dev/sr1"], seasons=[dict(s=1, count=2)])
        store.start(planning.make_session(opts, dict(provider="manual"), opts["drives"]))
        token = store.claim("/dev/sr1", 2, "Show_S1D2")
        store.begin_load(token)
        second = self.add_track("next.mkv", b"second episode")
        rows = [dict(name=f.name, index=i, s=1, a=i, b=i, title="", stamp=list(direct_mkv._stamp(f)))
                for i, f in enumerate((self.first, second), 1)]
        with store.owned(token, {"checking"}) as (_, disc):
            disc.update(state="review", raw=str(self.raw), files=rows)
        config = dict(vars(self.job.config), DELRAWFILES=True)
        Path(config["COMPLETED_PATH"]).mkdir()
        worker.publish(store, token, config, rows)
        self.assertFalse(self.raw.exists())
        one, two, three = [self.final / f"Show-S01E0{i}.mkv" for i in (1, 2, 3)]
        previous = [one.name, two.name]
        shifted = [dict(row, a=i, b=i) for i, row in enumerate(rows, 2)]
        three.write_bytes(b"unrelated")
        with self.assertRaisesRegex(ValueError, "already exists"):
            rename(store, token, config, shifted, previous)
        self.assertEqual(three.read_bytes(), b"unrelated")
        three.unlink()
        with patch.object(store, "_save", side_effect=OSError("disk full")), self.assertRaises(OSError):
            rename(store, token, config, shifted, previous)
        self.assertEqual(set(self.final.iterdir()), {one, two})
        self.assertEqual(one.read_bytes(), b"first episode")
        self.assertEqual(two.read_bytes(), b"second episode")
        rename(store, token, config, shifted, previous)
        self.assertEqual(set(self.final.iterdir()), {two, three})
        self.assertEqual(two.read_bytes(), b"first episode")
        self.assertEqual(three.read_bytes(), b"second episode")
        with self.assertRaisesRegex(ValueError, "changed"):
            rename(store, token, config, rows, previous)
        with store.update(token[0]) as state:
            state["active"] = False
            state["discs"][0].update(state="verified", files=[rows[0]])
            disc = state["discs"][1]
            self.assertEqual([f["target"] for f in disc["files"]], [two.name, three.name])
            disc["state"] = "partial"
            for row in disc["files"]:
                del row["output_stamp"]  # Legacy approvals only have RAW stamps.
        previous = [two.name, three.name]
        with self.assertRaisesRegex(ValueError, "overlap"):
            rename(store, token, config, rows, previous)
        swapped = [dict(shifted[0], a=3, b=3), dict(shifted[1], a=2, b=2)]
        rename(store, token, config, swapped, previous)
        self.assertEqual(two.read_bytes(), b"second episode")
        self.assertEqual(three.read_bytes(), b"first episode")
        state = store.view()[0]
        self.assertFalse(state["active"])
        self.assertEqual(state["discs"][1]["state"], "partial")

        # Adjust one assignment on a partial disc. Keep the other MKV untouched.
        four = self.final / "Show-S01E04.mkv"
        unchanged = direct_mkv._stamp(two)
        change_one = [dict(swapped[0], a=4, b=4), swapped[1]]
        foreign = self.final / "Other-S01E03-E04.mkv"
        foreign.write_bytes(b"unrelated")
        with self.assertRaisesRegex(ValueError, "overlaps"):
            rename(store, token, config, change_one, [three.name, two.name])
        foreign.unlink()
        rename(store, token, config, change_one, [three.name, two.name])
        self.assertEqual(direct_mkv._stamp(two), unchanged)
        self.assertEqual(four.read_bytes(), b"first episode")
        self.assertFalse(three.exists())

    def test_partial_series_save_pins_names_and_retries_without_duplicates(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.store import Store

        store = Store(self.root / "arm.db")
        opts = dict(title="Show", year=2020, drives=["/dev/sr0"], seasons=[dict(s=1, count=1)])
        store.start(planning.make_session(opts, dict(provider="manual"), opts["drives"]))
        token = store.claim("/dev/sr0", 1, "Show_S1D1")
        store.begin_load(token)
        second = self.add_track("next.mkv", b"second episode")
        rows = [dict(name=f.name, index=i, s=1, a=i, b=i, title="", stamp=list(direct_mkv._stamp(f)))
                for i, f in enumerate((self.first, second), 1)]
        with store.owned(token, {"checking"}) as (_, disc):
            disc.update(state="review", raw=str(self.raw), files=rows)
        config = dict(vars(self.job.config), DELRAWFILES=True)
        Path(config["COMPLETED_PATH"]).mkdir()
        publish = direct_mkv._publish

        def fail_second(src, dst, delete):
            if src == second:
                raise OSError("disk full")
            publish(src, dst, delete)

        with patch.object(direct_mkv, "_publish", fail_second), self.assertRaisesRegex(OSError, "disk full"):
            worker.publish(store, token, config, rows)
        self.assertTrue(self.first.exists() and second.exists())
        changed = [dict(row, a=row["a"]+2, b=row["b"]+2) for row in rows]
        with self.assertRaisesRegex(ValueError, "same name"):
            worker.publish(store, token, config, changed)
        with self.assertRaisesRegex(ValueError, "same name"):
            worker.publish(store, token, config, [dict(rows[0], skip=True), rows[1]])
        worker.publish(store, token, config, rows)
        self.assertEqual({p.name for p in self.final.iterdir()}, {"Show-S01E01.mkv", "Show-S01E02.mkv"})
        self.assertEqual(store.view()[0]["discs"][0]["state"], "verified")

    def test_series_refuses_to_copy_when_job_status_cannot_be_committed(self):
        from arm.series_guide import worker
        store = MagicMock()
        store.claim.return_value = ("session", 1, 99)
        store.owned.return_value.__enter__.return_value = (
            dict(title="Taxi", year="1978", media="bd"), dict(s=3, d=3, format="Blu-ray"))
        self.job.label = "TAXI"
        with patch.object(worker, "Store", return_value=store), \
                patch.object(worker, "process_identity", return_value=[1, 2]), \
                patch.object(worker, "wait_for_load"), patch.object(worker.shutil, "which", return_value="ffprobe"), \
                patch.object(utils, "database_updater", return_value=False), \
                patch.object(makemkv, "makemkv") as process:
            with self.assertRaisesRegex(utils.RipperException, "database remained locked"):
                worker.run(self.job, dict(DBFILE="unused"))
            process.assert_not_called()
            store.blocked.assert_called_once()

    def test_replacement_cancels_worker_before_processing(self):
        from arm.series_guide import worker
        from arm.series_guide.store import ReplacementRequested
        store = MagicMock()
        store.claim.return_value = ("session", 1, 99)
        self.job.drive = MagicMock()
        self.job.label = "WRONG_DISC"
        with patch.object(worker, "Store", return_value=store), \
                patch.object(worker, "process_identity", return_value=[1, 2]), \
                patch.object(worker, "wait_for_load", side_effect=ReplacementRequested), \
                patch.object(makemkv, "makemkv") as process:
            def eject(token):
                self.assertTrue(self.job.ejected)
                self.job.drive.release_current_job.assert_called_once_with()
            store.eject_replacement.side_effect = eject
            with self.assertRaises(utils.DriveEmptyException):
                worker.run(self.job, dict(DBFILE="unused"))
            store.eject_replacement.assert_called_once_with(("session", 1, 99))
            store.blocked.assert_not_called()
            process.assert_not_called()

    def test_eight_series_drives_and_one_retry(self):
        from arm.series_guide import planning, worker
        from arm.series_guide.store import Store

        drives = [f"/dev/sr{i}" for i in range(8)]
        dbfile = self.root / "arm.db"
        store = Store(dbfile)
        options = dict(title="Signal Ridge", drives=drives, seasons=[dict(s=1, count=9)])
        session = store.start(planning.make_session(options, dict(provider="manual"), drives))
        barrier = Barrier(len(drives))

        def claim(i):
            barrier.wait(timeout=10)
            return Store(dbfile).claim(drives[i], 100+i, f"S01D{(i+1 if i != 7 else 1):02}")

        with ThreadPoolExecutor(max_workers=len(drives)) as executor:
            tokens = list(executor.map(claim, range(len(drives))))
        self.assertEqual([t[1] for t in tokens], list(range(1, 9)))
        with self.assertRaises(ValueError):
            store.claim(drives[7], 999, "S01D08")
        job = NS(config=self.job.config, _series=dict(store=store, token=tokens[7], titles={}))
        with self.assertRaisesRegex(ValueError, "conflicts") as exc:
            worker.preflight(job, self.raw, "auto")
        store.blocked(tokens[7], exc.exception)
        with patch("arm.series_guide.tray.eject_rejected", return_value="requested"):
            store.retry(*tokens[7], lambda: [dict(path=drives[7], busy=False, bd=False)])
        retry = store.claim(drives[7], 108, "8")
        self.assertEqual(retry[:2], tokens[7][:2])
        with self.assertRaisesRegex(ValueError, "Stale"):
            store.blocked(tokens[7], "late failure")
        current, _ = store.view(session["id"])
        self.assertEqual([d["job"] for d in current["discs"]], [*range(100, 107), 108, None])
        self.assertEqual(current["discs"][-1]["state"], "queued")
        self.assertIsNone(store.claim("/dev/sr8", 109, "MOVIE"))

    def exercise_probe(self, attempts):
        self.job.tracks.clear()

        def add(job, no, seconds, aspect, fps, main, source, name, *extra):
            job.tracks.append(NS(filename=name, ripped=True, source=source))
        with patch.object(makemkv, "makemkv_info", side_effect=attempts) as probe, \
             patch.object(makemkv, "sleep") as pause, patch.object(utils, "put_track", side_effect=add), \
             patch.object(utils, "get_drive_mode", return_value="auto"), \
             patch.object(makemkv, "run", return_value=iter(())) as rip:
            makemkv.makemkv_mkv(self.job, str(self.raw))
        self.assertEqual(probe.call_count, len(attempts))
        self.assertEqual(pause.call_count, len(attempts) - 1)
        self.assertEqual(rip.call_count, 1)

    def test_empty_probe_then_success(self):
        ok = [makemkv.parse_line(row)[1] for row in
              ("TCOUNT:1", 'TINFO:0,9,0,"0:42:30"', 'TINFO:0,27,0,"title_t00.mkv"')]
        self.exercise_probe([[makemkv.Titles(0)], ok])
        self.assertEqual(len(self.job.tracks), 1)
        self.rip()
        self.assertEqual((self.final / self.first.name).read_bytes(), b"first episode")

    def test_two_empty_probes_then_good_rip(self):
        self.exercise_probe([[makemkv.Titles(0)], [makemkv.Titles(0)]])
        with self.assertRaisesRegex(utils.RipperException, "Originals kept"):
            self.rip()
        self.assertEqual(self.first.read_bytes(), b"first episode")

    def test_first_probe_has_data_no_retry(self):
        ok = [makemkv.parse_line(row)[1] for row in
              ("TCOUNT:1", 'TINFO:0,9,0,"0:42:30"', 'TINFO:0,27,0,"title_t00.mkv"')]
        self.exercise_probe([ok])
        self.assertEqual(len(self.job.tracks), 1)


unittest.main()
