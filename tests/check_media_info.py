"""Check media identification without Flask, optical devices or external commands."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = spec_from_file_location("media_info", Path(__file__).resolve().parents[1] / "arm/ripper/media_info.py")
media_info = module_from_spec(spec)
spec.loader.exec_module(media_info)


def output(text):
    return SimpleNamespace(stdout=text)


class MediaInfo(unittest.TestCase):
    def test_complete_cache_needs_no_probe(self):
        with patch.object(media_info.subprocess, "run") as run:
            self.assertEqual(media_info.identify("/dev/sr1", {
                "ID_CDROM_MEDIA_DVD": "1", "ID_FS_LABEL": "SHOW_S1D1"}), ("dvd", "SHOW_S1D1"))
        run.assert_not_called()

    def test_missing_cache_uses_media_probe_and_volume_label(self):
        with patch.object(media_info.subprocess, "run", side_effect=[
                output("ID_CDROM_DVD=1\nID_CDROM_MEDIA_DVD=1\n"), output("TYPE=udf\nLABEL=SHOW_S1D1\n")]) as run:
            self.assertEqual(media_info.identify("/dev/sr1", {"ID_CDROM_DVD": "1"}), ("dvd", "SHOW_S1D1"))
        self.assertEqual(run.call_args_list[0].args[0], ["/lib/udev/cdrom_id", "/dev/sr1"])
        self.assertEqual(run.call_args_list[1].args[0], ["blkid", "-p", "-o", "export", "/dev/sr1"])
        self.assertTrue(all(c.kwargs["timeout"] == 15 and c.kwargs["check"] for c in run.call_args_list))

    def test_drive_capabilities_and_filesystem_do_not_prove_video_media(self):
        with patch.object(media_info.subprocess, "run", side_effect=[
                output("ID_CDROM_DVD=1\nID_CDROM_BD=1\n"), output("TYPE=udf\nLABEL=DATA\n")]):
            self.assertEqual(media_info.identify("/dev/sr1", {}), ("unknown", "DATA"))

    def test_zero_media_flags_do_not_identify_a_disc(self):
        with patch.object(media_info.subprocess, "run", return_value=output("")):
            self.assertEqual(media_info.identify("/dev/sr1", {
                "ID_CDROM_MEDIA_DVD": "0", "ID_CDROM_MEDIA_TRACK_COUNT_AUDIO": "0"}), ("unknown", ""))

    def test_bluray_recordable_dvd_and_audio(self):
        for properties, expected in (({"ID_CDROM_MEDIA_BD": "1"}, "bluray"),
                                     ({"ID_CDROM_MEDIA_DVD_RW": "1"}, "dvd"),
                                     ({"ID_CDROM_MEDIA_TRACK_COUNT_AUDIO": "12"}, "music")):
            with self.subTest(expected=expected):
                self.assertEqual(media_info.identify("/dev/sr1", dict(properties, ID_FS_LABEL="X")), (expected, "X"))

    def test_failed_or_timed_out_probe_leaves_media_unknown(self):
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("probe", 15),
                      subprocess.CalledProcessError(2, "probe")):
            with self.subTest(error=error), patch.object(media_info.subprocess, "run", side_effect=error):
                self.assertEqual(media_info.identify("/dev/sr1", {}), ("unknown", ""))

    def test_missing_label_does_not_repeat_media_probe(self):
        with patch.object(media_info.subprocess, "run", return_value=output("LABEL=SHOW\n")) as run:
            self.assertEqual(media_info.identify("/dev/sr1", {"ID_CDROM_MEDIA_DVD": "1"}), ("dvd", "SHOW"))
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][0], "blkid")

    def test_non_optical_path_is_not_probed(self):
        with patch.object(media_info.subprocess, "run") as run:
            self.assertEqual(media_info.identify("/dev/sda", {}), ("unknown", ""))
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
