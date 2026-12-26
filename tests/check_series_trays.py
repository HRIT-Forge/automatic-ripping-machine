"""No device access. Simulate ARM inventory, Linux optical status and concurrent users."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "arm"), str(ROOT)]
from series_guide import planning, tray  # noqa: E402
from series_guide.store import ReplacementRequested, Store  # noqa: E402


class Operation(unittest.TestCase):
    def test_only_empty_optical_tray_can_move(self):
        for status in (0, 1, 2, 3, 4, -1, 9):
            with self.subTest(status=status), patch.object(tray.os, "fstat") as metadata:
                metadata.return_value = SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=1)
                ioctl = Mock(return_value=status)
                args = (8, 5, ioctl, lambda _: 11, lambda _: 5)
                if status in {1, 2}:
                    result = tray._open_if_empty(*args)
                    self.assertEqual(result, "requested" if status == 1 else "already_open")
                else:
                    with self.assertRaises(ValueError):
                        tray._open_if_empty(*args)
                expected = [call(8, tray.CDROM_DRIVE_STATUS, tray.CDSL_CURRENT)]
                if status == 1:
                    expected.append(call(8, tray.CDROMEJECT, 0))
                self.assertEqual(ioctl.call_args_list, expected)

    def test_explicit_replacement_can_eject_disc_but_not_unknown_status(self):
        with patch.object(tray.os, "fstat", return_value=SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=1)):
            for status in (0, 1, 2, 3, 4):
                ioctl = Mock(return_value=status)
                if status in (1, 2, 4):
                    tray._open_if_empty(8, 1, ioctl, lambda _: 11, lambda _: 1, replace=True)
                    self.assertEqual(ioctl.call_count, 1 if status == 2 else 2)
                else:
                    with self.assertRaises(ValueError):
                        tray._open_if_empty(8, 1, ioctl, lambda _: 11, lambda _: 1, replace=True)
                    self.assertEqual(ioctl.call_count, 1)

    def test_reject_mismapped_device_before_ioctl(self):
        for mode, major, minor in [(stat.S_IFCHR, 21, 1), (stat.S_IFBLK, 8, 1), (stat.S_IFBLK, 11, 0)]:
            with patch.object(tray.os, "fstat", return_value=SimpleNamespace(st_mode=mode, st_rdev=0)):
                ioctl = Mock()
                with self.assertRaisesRegex(ValueError, "mapping"):
                    tray._open_if_empty(8, 1, ioctl, lambda _: major, lambda _: minor)
                ioctl.assert_not_called()
        for path in ("/dev/sg6", "/dev/sda", "/dev/sr0/../sr1", "sr1"):
            with self.assertRaises(ValueError):
                tray.open_empty(path)


class Guide(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = Store(Path(root.name)/"arm.db")
        self.paths = ["/dev/sr7", "/dev/sr1", "/dev/sr5"]
        self.drives = [dict(path=p, busy=False, bd=True) for p in self.paths]
        options = dict(title="Taxi", media="bd", drives=self.paths, seasons=[dict(s=1, count=5)])
        self.key = self.store.start(planning.make_session(options, dict(provider="manual"), self.paths))["id"]
        mock = patch.object(tray, "open_empty", return_value="requested")
        self.hardware = mock.start()
        self.addCleanup(mock.stop)

    def test_saved_series_exclusions_and_tray_selection(self):
        first, second, third = self.paths

        def start(choices):
            options = dict(title="Example", drives=[p for p in choices if choices[p]],
                           titleReview="capture", total=5)
            state = planning.make_session(options, dict(provider="manual"), self.paths)
            self.key = self.store.start(state, choices)["id"]

        with self.assertRaises(ValueError):
            start({first: False, second: True})
        self.assertEqual(self.store.excluded_bays(), set())
        self.store.pause(self.key, False, [])
        start({first: False, second: True, third: True})
        self.store = Store(self.store.path)
        self.assertEqual(self.store.excluded_bays(), {first})
        self.assertIsNone(self.store.claim(first, 99, "OTHER"))
        self.request(1)
        self.hardware.assert_called_once_with(second)
        self.store.pause(self.key, False, [])
        start({second: False, third: True})  # first is temporarily unavailable
        self.assertEqual(self.store.excluded_bays(), {first, second})
        self.store.pause(self.key, False, [])
        start({first: True, third: True})
        self.assertEqual(self.store.excluded_bays(), {second})

    def test_old_capture_resumes_with_labels_and_keeps_raw_and_jobs(self):
        with self.store.update(self.key) as state:
            state["title_review"] = "capture"
            state["discs"][0].update(state="review", job=88, raw="/saved", label="VOL1")
        self.request(2)
        edit = dict(disc=1, s=1, d=1, job=88, previous="", label=" Season 7 and 8 ")
        self.store.label_discs(self.key, [edit])
        with self.assertRaises(ValueError):
            self.store.label_discs(self.key, [dict(edit, label="Wrong")])
        self.store.recover(lambda _: False)
        self.assertIsNone(self.loading())
        self.store.pause(self.key, False, [])
        self.store.pause(self.key, True, self.paths)
        disc = Store(self.store.path).view()[0]["discs"][0]
        self.assertEqual((disc["state"], disc["job"], disc["raw"], disc["label"], disc["user_label"]),
                         ("review", 88, "/saved", "VOL1", "Season 7 and 8"))
        self.hardware.assert_called_once()

    def test_labels_follow_position_across_job_changes(self):
        with self.store.update(self.key) as state:
            state["title_review"] = "capture"
            state["discs"][0]["capture"] = True
        edit = dict(disc=1, s=1, d=1, previous="", label="Season 4 Disc 1")
        self.store.label_discs(self.key, [edit])
        before_scan = dict(edit, previous=edit["label"], label="S4 D1", job=None)
        token = self.store.claim(self.paths[0], 42, "VOL_123")
        self.store.begin_load(token)
        self.store.label_discs(self.key, [before_scan])
        with self.assertRaises(ValueError):
            self.store.label_discs(self.key, [dict(before_scan, label="Stale")])
        with self.assertRaises(ValueError):
            self.store.label_discs(self.key, [dict(edit, d=2, previous="S4 D1")])
        disc = self.store.view()[0]["discs"][0]
        self.assertEqual((disc["job"], disc["state"], disc["label"], disc["user_label"]),
                         (42, "checking", "VOL_123", "S4 D1"))
        self.hardware.assert_not_called()

    def capture_session(self):
        self.store.pause(self.key, False, [])
        options = dict(title="Show", drives=self.paths, titleReview="capture", total=10)
        state = planning.make_session(options, dict(provider="manual"), self.paths)
        self.key = self.store.start(state)["id"]

    def test_duplicate_guard_precedes_assignment_and_override_is_single_use(self):
        self.capture_session()
        a, b, c = self.paths
        first = self.store.claim(a, 55, "VOL")
        with self.store.owned(first, {"checking"}) as (state, d):
            d.update(state="review")
            state["rip_mode"] = "automatic"
            planning.assign(state)
        self.assertEqual(self.store.claim(a, 63, " vol "), "duplicate")
        self.assertEqual(self.store.claim(b, 64, "NEXT")[1], 2)
        with self.assertRaises(ValueError):
            self.store.duplicate_decision(self.key, a, 55, True)
        self.store.duplicate_decision(self.key, a, 63, True)
        self.assertEqual(self.store.claim(a, 65, "VOL")[1], 3)
        self.assertEqual(self.store.claim(c, 66, "VOL"), "duplicate")

    def test_resize_preserves_job_ids_and_labels(self):
        self.capture_session()
        with self.store.update(self.key) as state:
            state["discs"][0]["id"], state["discs"][9]["id"] = 10, 1
            state["discs"][2]["user_label"] = "Season 3"
        token = self.store.claim(self.paths[0], 35, "VOL")
        with self.assertRaises(ValueError):
            self.store.resize(self.key, 10, 2)
        self.store.resize(self.key, 10, 3)
        with self.assertRaises(ValueError):
            self.store.resize(self.key, 10, 4)
        with self.store.owned(token, {"checking"}) as (_, disc):
            self.assertEqual(disc["id"], 10)
        self.store.resize(self.key, 3, 4)
        self.assertEqual(self.store.view(self.key)[0]["discs"][-1]["id"], 11)

    def test_cancel_only_owned_job_preserves_partial_raw(self):
        self.capture_session()
        a = self.store.claim(self.paths[0], 55, "A", [123, 1])
        b = self.store.claim(self.paths[1], 56, "B", [124, 2])
        stopped = []

        def cancel(token, release=False):
            self.store.cancel(token, lambda d: stopped.append(d["job"]), lambda p: bool(p), release)
        with self.assertRaises(ValueError):
            cancel((self.key, a[1], 56))
        cancel(a)
        self.assertIs(self.store.blocked(a, "Interrupted"), False)
        self.store.settle(self.key, lambda p: False)
        self.assertEqual(stopped, [55])
        self.assertEqual(self.store.claim(self.paths[0], 57, "C")[1], 1)
        with self.store.owned(b, {"checking"}) as (_, d):
            d.update(state="ripping", files=[dict(index=1)], raw="/raw/job56")
        cancel(b)
        self.store.settle(self.key, lambda p: False)
        with self.store.owned(b, {"blocked"}) as (_, d):
            self.assertEqual(d["raw"], "/raw/job56")
        cancel(b, True)
        self.assertEqual(self.store.view(self.key)[0]["cancelled"][-1]["raw"], "/raw/job56")

    def test_upgrade_disc_order_session_ignores_empty_reservations(self):
        self.capture_session()
        with self.store.update(self.key) as state:
            state.pop("free_bays")
            for d in state["discs"][:3]:
                d.update(state="review", job=d["id"]+40, user_label=str(d["id"]))
            for i, path in enumerate(reversed(self.paths), 4):
                state["discs"][i].update(state="insert", drive=path)
        self.store.recover(lambda _: False)
        discs = self.store.view()[0]["discs"]
        self.assertEqual([(d["d"], d["drive"]) for d in discs if d["state"] == "insert"], [(4, self.paths[0])])
        self.assertEqual([d["job"] for d in discs[:3]], [41, 42, 43])
        self.assertEqual(self.store.claim(self.paths[-1], 99, "D4")[1], 4)
        self.hardware.assert_not_called()

    def test_guided_first_pass_then_free_order_and_any_bay(self):
        self.capture_session()
        tokens = []
        for i, path in enumerate(self.paths, 1):
            run = self.loading()
            self.request(i, run["run"] if run else None)
            token = self.store.claim(path, 40+i, f"VOL{i}")
            self.assertEqual(token[1], i)
            self.assertFalse(self.store.begin_load(token))
            tokens.append(token)
        self.assertIsNone(self.loading())
        self.assertEqual(self.hardware.call_args_list, [call(p) for p in self.paths])
        for i in [2, 0, 1]:
            with self.store.owned(tokens[i], {"checking"}) as (state, disc):
                disc.update(state="review")
                planning.assign(state)
        state = self.store.view()[0]
        self.assertEqual(state["free_bays"], [self.paths[i] for i in [2, 0, 1]])
        self.assertEqual(state["discs"][3]["drive"], self.paths[2])
        self.assertEqual(sum(d["state"] == "insert" for d in state["discs"]), 1)
        self.request(4)
        token = self.store.claim(self.paths[1], 44, "VOL4")
        self.assertEqual(token[1], 4)
        self.assertFalse(self.store.begin_load(token))
        self.assertIsNone(self.loading())
        with self.assertRaises(ValueError):
            self.store.claim(self.paths[1], 45, "duplicate")
        self.assertEqual(self.store.claim(self.paths[2], 46, "VOL5")[1], 5)

    def test_concurrent_capture_uses_consecutive_positions(self):
        self.capture_session()
        with ThreadPoolExecutor(max_workers=3) as pool:
            tokens = list(pool.map(lambda i: self.store.claim(self.paths[i], 70+i, str(i)), [2, 1, 0]))
        self.assertEqual(sorted(t[1] for t in tokens), [1, 2, 3])
        for token in tokens:
            self.assertFalse(self.store.begin_load(token))

    def test_retry_keeps_slot_and_does_not_skip_next(self):
        self.capture_session()
        token = self.store.claim(self.paths[2], 55, "A")
        self.store.blocked(token, "failed")
        self.store.retry(*token, lambda: self.drives, "all", self.paths[0])
        self.assertEqual(self.store.claim(self.paths[2], 56, "B")[1], 2)
        retry = self.store.claim(self.paths[0], 57, "A")
        self.assertEqual(retry[1], 1)
        self.assertFalse(self.store.begin_load(retry))
        self.assertEqual(self.store.claim(self.paths[1], 58, "C")[1], 3)

    def test_reorder_preserves_job_identity_and_files(self):
        self.capture_session()
        token = self.store.claim(self.paths[1], 54, "VOL")
        request = dict(disc=1, position=2, order=[[i, 54 if i == 1 else None] for i in range(1, 11)])
        with self.assertRaises(ValueError):
            self.store.reorder(self.key, request)
        with self.store.owned(token, {"checking"}) as (state, disc):
            disc.update(state="review", raw="/saved", user_label="Printed", files=[dict(name="title.mkv")])
            planning.assign(state)
        self.store.reorder(self.key, request)
        with self.store.owned(token, {"review"}) as (state, disc):
            self.assertEqual((disc["d"], disc["label"], disc["user_label"], disc["raw"], disc["files"][0]["name"]),
                             (2, "VOL", "Printed", "/saved", "title.mkv"))
            self.assertEqual(state["discs"][0]["state"], "insert")
        with self.assertRaises(ValueError):
            self.store.reorder(self.key, request)
        self.assertEqual(self.store.claim(self.paths[0], 55, "Other")[1], 2)
        self.hardware.assert_not_called()

    def test_manage_bays_without_moving_trays(self):
        self.capture_session()
        a, b, c = self.paths
        self.store.claim(c, 30, "VOL")
        self.request(2)

        def change(**kw):
            self.store.change_bay(self.key, kw, lambda: self.drives)

        with self.assertRaises(ValueError):
            change(drive=a, disc=2, target=c, action="move", run=self.loading()["run"])
        change(drive=a, disc=2, target=b, action="move", run=self.loading()["run"])
        self.assertIsNone(self.loading())
        self.assertEqual(self.store.view()[0]["discs"][1]["drive"], b)
        change(drive=b, disc=2, action="disable")
        state = self.store.view()[0]
        self.assertEqual(state["discs"][1]["drive"], a)
        self.assertEqual(state["discs"][0]["job"], 30)
        with self.assertRaises(ValueError):
            self.store.claim(b, 100, "wrong")
        change(drive=b, action="enable")
        self.assertEqual(self.store.claim(b, 101, "next")[1], 2)
        self.hardware.assert_called_once()

    def loading(self):
        return self.store.view()[0].get("loading")

    def request(self, number, run=None, **kwargs):
        r = dict(disc=number, s=1, d=number, run=run, attempt=0)
        self.store.open_next(self.key, dict(r, **kwargs), lambda: self.drives)

    def insert(self, number, label):
        token = self.store.claim(self.paths[number-1], 90+number, label)
        self.store.begin_load(token)
        return token

    def test_replacement_keeps_assignment_and_rejects_stale_actions(self):
        self.request(1)
        before = self.loading()
        token = self.insert(1, "WRONG_DISC")
        request = dict(disc=1, job=91, s=1, d=1, drive=self.paths[0], position="S1D1")
        with patch.object(tray, "eject_rejected") as eject:
            with self.assertRaises(ValueError):
                self.store.request_replacement(self.key, dict(request, drive="/dev/sr6"))
            self.store.request_replacement(self.key, request)
            eject.assert_not_called()
            with self.assertRaises(ReplacementRequested):
                self.store.load_pending(token)
            for action in (self.store.request_replacement, self.store.confirm_load):
                with self.assertRaises(ValueError):
                    action(self.key, request)
            self.store.eject_replacement(token)
            eject.assert_called_once_with(self.paths[0])
            with self.assertRaises(ValueError):
                self.store.eject_replacement(token)
        disc = self.store.view()[0]["discs"][0]
        self.assertEqual((disc["state"], disc["drive"], disc["s"], disc["d"]),
                         ("insert", self.paths[0], 1, 1))
        self.assertEqual(disc["attempts"][0]["label"], "WRONG_DISC")
        self.assertEqual(self.loading(), before)
        new = self.store.claim(self.paths[0], 101, "TAXI_SEASON1_DISC1")
        self.assertFalse(self.store.begin_load(new))
        with self.assertRaises(ValueError):
            self.store.load_pending(token)

    def test_failed_replacement_cannot_resume_ripping(self):
        token = self.insert(1, "")
        self.store.request_replacement(self.key, dict(disc=1, job=91, s=1, d=1, drive=self.paths[0]))
        with patch.object(tray, "eject_rejected", side_effect=ValueError("tray stuck")):
            with self.assertRaises(ValueError):
                self.store.eject_replacement(token)
        with self.assertRaises(ReplacementRequested):
            self.store.load_pending(token)
        self.store.blocked(token, "tray stuck")
        self.assertEqual(self.store.view()[0]["discs"][0]["state"], "blocked")

    def test_one_drive_at_a_time(self):
        self.request(1, drive="/dev/sg6")
        run = self.loading()["run"]
        with self.assertRaises(ValueError):
            self.request(2, run)
        self.insert(1, "TAXI_SEASON1_DISC1")
        self.request(2, run)
        self.insert(2, "TAXI")
        with self.assertRaises(ValueError):
            self.request(3, run)
        self.store.confirm_load(self.key, dict(disc=2, job=92, s=1, d=2, drive=self.paths[1], position="S1D2"))
        self.request(3, run)
        self.insert(3, "TAXI_S1D3")
        self.assertIsNone(self.loading())
        self.assertEqual(self.hardware.call_args_list, [call(p) for p in self.paths])

    def test_restart_drops_abandoned_claim_without_releasing_live_worker(self):
        self.request(1)
        lost = self.store.claim(self.paths[0], 71, "TAXI", owner=[3, 1.0])
        live = self.store.claim(self.paths[1], 72, "TAXI", owner=[4, 2.0])
        self.store.begin_load(lost)
        self.store.recover(lambda owner: owner == [4, 2.0])
        self.assertIsNone(self.loading())
        self.assertEqual([d["state"] for d in self.store.view()[0]["discs"][:2]], ["blocked", "checking"])
        with patch.object(tray, "eject_rejected", return_value="requested"):
            self.store.retry(*lost, lambda: self.drives)
        self.assertIsNotNone(self.store.claim(self.paths[0], 73, "TAXI"))
        self.assertFalse(self.store.load_pending(live))
        self.hardware.assert_called_once()

    def test_restart_keeps_interrupted_publication_for_review(self):
        token = self.insert(1, "TAXI_S1D1")
        with self.store.owned(token, {"checking"}) as (_, disc):
            disc.update(state="publishing", saved_names={"title.mkv": "Taxi-S01E01.mkv"})
        self.store.recover(lambda owner: False)
        disc = self.store.view()[0]["discs"][0]
        self.assertEqual(disc["state"], "review")
        self.assertIn("title.mkv", disc["saved_names"])
        self.store.pause(self.key, False, [])

    def test_mixed_media_rechecks_the_actual_disc_format(self):
        self.store.pause(self.key, False, [])
        options = dict(drives=self.paths, selection=["1.1", "1.2", "1.3"], media="any")
        discs = [dict(s=1, d=n, format=fmt, tracks=[], first=1) for n, fmt in
                 enumerate(["Blu-ray", "DVD", "BD50"], 1)]
        pack = dict(provider="disc", title="Example", discs=discs)
        with self.assertRaisesRegex(ValueError, "Blu-ray"):
            planning.make_session(options, pack, self.paths, [])
        state = planning.make_session(options, pack, self.paths, self.paths[1:2])
        self.assertEqual([d["drive"] for d in state["discs"]], [self.paths[1], self.paths[0], ""])
        self.key = self.store.start(state)["id"]
        self.drives[1]["bd"] = False
        with self.assertRaisesRegex(ValueError, "available"):
            self.request(1)
        self.hardware.assert_not_called()
        token = self.store.claim(self.paths[0], 20, "Example")
        self.store.begin_load(token)
        with self.assertRaisesRegex(ValueError, "DVD-only"):
            self.store.confirm_load(self.key, dict(disc=2, job=20, drive=self.paths[0], s=1, d=2, position="S1D3"))

    def test_wrong_bay_never_advances_the_expected_bay(self):
        self.request(1)
        self.insert(2, "TAXI_S1D2")
        self.assertEqual(self.loading()["queue"], [1, 3])
        self.assertEqual(self.store.view()[0]["discs"][1]["state"], "confirming")
        with self.assertRaises(ValueError):
            self.request(3, self.loading()["run"])
        self.hardware.assert_called_once_with(self.paths[0])

    def test_two_browsers_one_physical_request(self):
        def click(_):
            try:
                self.request(1)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(click, range(2))), 1)
        self.hardware.assert_called_once()

    def test_unavailable_and_stale(self):
        for values in [dict(busy=True), dict(bd=False), dict(path="/dev/sr8")]:
            prior = self.drives[0]
            self.drives[0] = dict(prior, **values)
            with self.assertRaises(ValueError):
                self.request(1)
            self.drives[0] = prior
        with self.assertRaises(ValueError):
            self.request(1, attempt=1)
        with self.assertRaises(ValueError):
            self.request(2)
        self.hardware.assert_not_called()
        self.assertIsNone(self.loading())

    def test_stop_is_manual_and_does_not_move_trays(self):
        self.request(1)
        run = self.loading()["run"]
        self.store.stop_loading(self.key, run)
        with self.assertRaises(ValueError):
            self.request(1, run)
        self.insert(1, "TAXI_S1D1")
        self.hardware.assert_called_once()
        self.assertIsNone(self.loading())

    def test_failed_open_keeps_manual_loading(self):
        self.hardware.side_effect = ValueError("Occupied")
        with self.assertRaisesRegex(ValueError, "Occupied"):
            self.request(1)
        self.assertIsNone(self.loading())
        self.assertEqual(self.store.view()[0]["discs"][0]["state"], "insert")

    def test_retry_opens_only_assigned_bay_and_preserves_attempt(self):
        token = self.insert(2, "TAXI_S1D2")
        with self.store.owned(token, {"checking"}) as (_, disc):
            disc.update(raw="/raw/attempt", files=[dict(name="partial.mkv")])
        self.store.blocked(token, "Missing files")
        with patch.object(tray, "eject_rejected", return_value="requested") as eject:
            self.store.retry(*token, lambda: self.drives)
            with self.assertRaises(ValueError):
                self.store.retry(*token, lambda: self.drives)
            eject.assert_called_once_with(self.paths[1])
        state, _ = self.store.view()
        disc = state["discs"][1]
        self.assertEqual(state["loading"]["queue"], [2])
        self.assertEqual(state["loading"]["tray"], "requested")
        self.assertEqual(disc["attempts"][0]["raw"], "/raw/attempt")
        self.assertEqual(disc["attempts"][0]["files"], [dict(name="partial.mkv")])
        self.assertEqual(disc["drive"], self.paths[1])
        self.insert(2, "TAXI_S1D2")
        self.assertIsNone(self.loading())
        self.hardware.assert_not_called()

    def test_retry_in_another_bay_preserves_raw_and_requeues_waiting_disc(self):
        for mode in ("all", "missing"):
            with self.subTest(mode=mode):
                token = self.insert(2, "TAXI_S1D2")
                with self.store.owned(token, {"checking"}) as (_, disc):
                    disc.update(raw="/raw/old", files=[dict(name="partial.mkv")])
                self.store.blocked(token, "Read error")
                with patch.object(tray, "eject_rejected") as eject:
                    self.store.retry(*token, lambda: self.drives, mode, self.paths[0])
                    eject.assert_not_called()
                self.hardware.assert_called_with(self.paths[0])
                state, _ = self.store.view()
                self.assertEqual(state["discs"][0]["state"], "queued")
                self.assertIsNone(state["discs"][0]["drive"])
                disc = state["discs"][1]
                self.assertEqual(disc["drive"], self.paths[0])
                self.assertEqual(disc["attempts"][-1]["drive"], self.paths[1])
                self.assertEqual(disc["attempts"][-1]["raw"], "/raw/old")
                self.assertEqual(bool(disc["retry_source"]), mode == "missing")
                self.assertEqual(state["loading"]["queue"], [2])
                with self.store.update(self.key) as state:
                    state.pop("loading")
                    state["discs"][0].update(state="insert", drive=self.paths[0])
                    state["discs"][1].update(state="insert", drive=self.paths[1])

    def test_other_retry_bay_rejects_occupied_busy_incompatible_and_failed_open(self):
        token = self.insert(2, "TAXI_S1D2")
        self.store.blocked(token, "Read error")
        before = self.store.view()[0]
        for state_name in ("ripping", "blocked"):
            with self.store.update(self.key) as state:
                state["discs"][0]["state"] = state_name
            unchanged = self.store.view()[0]
            with self.assertRaises(ValueError):
                self.store.retry(*token, lambda: self.drives, drive=self.paths[0])
            self.assertEqual(self.store.view()[0], unchanged)
        with self.store.update(self.key) as state:
            state["discs"][0]["state"] = "insert"
        for changes in (dict(busy=True), dict(bd=False), dict(path="/dev/sr99")):
            rows = [dict(d, **changes) if d["path"] == self.paths[0] else d for d in self.drives]
            with self.assertRaises(ValueError):
                self.store.retry(*token, lambda: rows, drive=self.paths[0])
            self.assertEqual(self.store.view()[0], before)
        self.hardware.assert_not_called()
        self.hardware.side_effect = ValueError("Bay contains a disc")
        with self.assertRaisesRegex(ValueError, "contains a disc"):
            self.store.retry(*token, lambda: self.drives, drive=self.paths[0])
        self.assertEqual(self.store.view()[0], before)

    def test_pending_missing_retry_can_change_bay_without_losing_attempt(self):
        token = self.insert(2, "TAXI_S1D2")
        with self.store.owned(token, {"checking"}) as (_, disc):
            disc.update(raw="/raw/old", files=[dict(name="good.mkv", duration=42, stamp=[1, 2, 3, 4])])
        self.store.blocked(token, "Missing one file")
        with patch.object(tray, "eject_rejected", return_value="requested"):
            self.store.retry(*token, lambda: self.drives, "missing")
        previous = self.store.view()[0]["discs"][1]["attempts"]
        self.store.retry(self.key, 2, None, lambda: self.drives, "missing", self.paths[0])
        state, _ = self.store.view()
        disc = state["discs"][1]
        self.assertEqual(disc["attempts"], previous)
        self.assertEqual(disc["retry_source"]["raw"], "/raw/old")
        self.assertEqual(disc["drive"], self.paths[0])
        self.assertEqual(state["loading"]["queue"], [2])
        self.hardware.assert_called_once_with(self.paths[0])

    def test_retry_failures_preserve_blocked_attempt(self):
        token = self.insert(2, "TAXI_S1D2")
        self.store.blocked(token, "Missing files")
        before = self.store.view()[0]
        with patch.object(tray, "eject_rejected", return_value="requested") as eject:
            for rows in ([], [dict(path=self.paths[1], busy=True, bd=True)],
                         [dict(path=self.paths[1], busy=False, bd=False)]):
                with self.assertRaises(ValueError):
                    self.store.retry(*token, lambda: rows)
                self.assertEqual(self.store.view()[0], before)
            eject.assert_not_called()
            eject.side_effect = ValueError("Tray stuck")
            with self.assertRaisesRegex(ValueError, "Tray stuck"):
                self.store.retry(*token, lambda: self.drives)
            self.assertEqual(self.store.view()[0], before)
        self.request(1)
        old_run = self.loading()["run"]
        with patch.object(tray, "eject_rejected", return_value="requested") as eject:
            self.store.retry(*token, lambda: self.drives)
            eject.assert_called_once_with(self.paths[1])
        self.assertNotEqual(self.loading()["run"], old_run)
        self.assertEqual(self.loading()["queue"], [2])
        self.assertEqual(self.store.view()[0]["discs"][0]["state"], "insert")

    def test_explicit_switch_preserves_other_jobs_and_rejects_stale_guide(self):
        self.request(1)
        old_run = self.loading()["run"]
        self.request(2, old_run, switch=True)
        switched = self.loading()["run"]
        self.assertNotEqual(switched, old_run)
        self.assertEqual(self.loading()["queue"], [2, 1, 3])
        before = self.store.view()[0]
        with self.assertRaises(ValueError):
            self.request(3, old_run, switch=True)
        self.assertEqual(self.store.view()[0], before)
        token = self.store.claim(self.paths[1], 92, "TAXI_S1D2")
        self.store.begin_load(token)
        self.request(3, switched, switch=True)
        self.assertEqual(self.store.view()[0]["discs"][1]["state"], "checking")
        self.assertEqual(self.loading()["queue"], [3, 1])

    def test_switch_failure_keeps_previous_guide(self):
        self.request(1)
        before = self.store.view()[0]
        self.hardware.side_effect = ValueError("Tray occupied")
        with self.assertRaisesRegex(ValueError, "occupied"):
            self.request(2, self.loading()["run"], switch=True)
        self.assertEqual(self.store.view()[0], before)


if __name__ == "__main__":
    unittest.main()
