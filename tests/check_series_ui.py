"""Exercise the Series view's inventory and settings without initializing Flask or hardware."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


def load_views():
    root = Path(__file__).resolve().parents[1] / "arm"
    package = ModuleType("arm")
    package.__path__ = [str(root)]
    stubs = {name: MagicMock() for name in (
        "flask", "flask_login", "arm.config", "arm.models", "arm.models.job", "arm.models.system_drives", "arm.ui"
    )}
    stubs["arm"] = package
    stubs["arm.config.config"] = stubs["arm.config"].config
    with patch.dict(sys.modules, stubs):
        spec = spec_from_file_location("arm.ui.series", root / "ui" / "series.py")
        views = module_from_spec(spec)
        spec.loader.exec_module(views)
    return views


def drive(path, mode="auto", stale=False, status=None, name="", bd=False):
    return SimpleNamespace(mount=path, name=name, model="Optical", read_bd=bd, drive_mode=mode, stale=stale,
                           job_current=SimpleNamespace(status=status) if status else None)


class SeriesViews(unittest.TestCase):
    def setUp(self):
        self.views = load_views()
        self.views.cfg.arm_config = dict(SKIP_TRANSCODE=True, RIPMETHOD="mkv", MAINFEATURE=False,
                                         MAXLENGTH=99999, DISABLE_LOGIN=False, RAW_PATH="/test/raw/")
        self.drives = self.views.SystemDrives.query.order_by.return_value.all

    def test_box_order_volume_hints_are_unambiguous(self):
        discs = [dict(label="SHOW_S05_D04", s=1, d=25),
                 dict(label="SHOW_S05_D04", user_label="Season 6 Disc 1"),
                 dict(label="SHOW_S05_S06_D01"), dict(label="DVD_26"),
                 dict(label="", attempts=[dict(label="SHOW_S03D02")])]
        self.views._volume_positions(dict(title_review="capture", discs=discs))
        self.assertEqual([d.get("volume_position") for d in discs],
                         ["Season 5 · Disc 4", None, None, None, "Season 3 · Disc 2"])
        self.assertEqual((discs[0]["s"], discs[0]["d"]), (1, 25))

    def test_recorded_sizes_require_matching_runtime(self):
        self.views.Job.query.filter_by.return_value.first.return_value = SimpleNamespace(tracks=[
            SimpleNamespace(track_number=0, filesize=1200, length=1477),
            SimpleNamespace(track_number=1, filesize=9000, length=999),
            SimpleNamespace(track_number=2, filesize=1000, length=None)])
        files = [dict(index=i, sec=1477) for i in range(3)]
        self.views._recorded_sizes(dict(discs=[dict(job=1, files=files)]))
        self.assertEqual(files[0]["expected_bytes"], 1200)
        self.assertNotIn("expected_bytes", files[1])
        self.assertNotIn("expected_bytes", files[2])

    def test_inventory_uses_configured_names_and_mounts(self):
        self.drives.return_value = [
            drive("/dev/sr9", name="Top shelf", bd=True), drive("/dev/sr0", status="ripping"),
            drive("/dev/sr5", mode="manual"), drive("/dev/sr3", mode=None),
            drive("/dev/sr1", stale=True), drive(""), drive("/dev/sr7", status="success")
        ]
        self.assertEqual(self.views.inventory(), [
            dict(path="/dev/sr9", name="Top shelf", bd=True, busy=False),
            dict(path="/dev/sr0", name="Optical", bd=False, busy=True),
            dict(path="/dev/sr7", name="Optical", bd=False, busy=False)
        ])

    def test_start_rechecks_drive_availability_and_media(self):
        data = dict(title="Example", drives=["/dev/sr12"], media="bd", seasons=[dict(s=1, count=2)])
        store = MagicMock()
        store.start.return_value = {"id": "example"}
        for inventory in ([], [drive("/dev/sr12")], [drive("/dev/sr12", bd=True, status="ripping")]):
            self.drives.return_value = inventory
            with self.assertRaisesRegex(ValueError, "available"):
                self.views._start(store, data)
        store.start.assert_not_called()
        self.drives.return_value = [drive("/dev/sr12", bd=True)]
        self.assertEqual(self.views._start(store, data), "example")
        self.assertEqual(store.start.call_args.args[0]["drives"], data["drives"])

    def test_no_paid_requests_when_arm_login_is_disabled(self):
        self.views.cfg.arm_config["DISABLE_LOGIN"] = True
        with patch.object(self.views.advisor, "enabled", return_value=True), \
                patch.object(self.views.advisor, "suggest") as suggest:
            self.assertFalse(self.views.ai_available())
            with self.assertRaisesRegex(ValueError, "login"):
                self.views._lookup("suggest_counts", None, {})
            suggest.assert_not_called()

    def test_saved_bays_cannot_act_as_live_drives(self):
        self.views.cfg.arm_config.update(MINLENGTH=600, COMPLETED_PATH="/test/")
        self.drives.return_value = []
        store = MagicMock()
        store.view.return_value = (None, [])
        saved = {"/dev/sr9": dict(name="Upper shelf", bd=True, model="Sample")}
        with patch.object(self.views.dev_profile, "profile", return_value=({}, saved)):
            entry = self.views.snapshot(store)["drives"][0]
            self.assertTrue(entry["busy"] and entry["offline"])
            data = dict(title="Test", drives=["/dev/sr9"], media="bd", seasons=[dict(s=1, count=1)])
            with self.assertRaisesRegex(ValueError, "available"):
                self.views._start(store, data)
            store.start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
