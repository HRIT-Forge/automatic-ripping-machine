"""Optional first-run settings for the isolated Portainer development image."""
import base64
import json
import os
from pathlib import Path
import re


# Never take credentials, host locations, command strings or login policy from a profile.
FLAGS = frozenset("""
    PREVENT_99 ARM_CHECK_UDF GET_VIDEO_TITLE SKIP_TRANSCODE MANUAL_WAIT ALLOW_DUPLICATES
    RIP_POSTER AUTO_EJECT DELRAWFILES MAINFEATURE NOTIFY_RIP NOTIFY_TRANSCODE NOTIFY_JOBID
""".split())
COUNTS = frozenset("""
    MINLENGTH MAXLENGTH MANUAL_WAIT_TIME MAX_CONCURRENT_TRANSCODES MAX_CONCURRENT_MAKEMKVINFO LOGLIFE
""".split())
CHOICES = {"LOGLEVEL": {"INFO", "DEBUG", "WARNING", "ERROR"}, "RIPMETHOD": {"mkv"},
           "VIDEOTYPE": {"auto", "series", "movie"}, "DEST_EXT": {"mkv"}}


def profile():
    encoded = os.getenv("ARM_DEV_PROFILE")
    if os.getenv("ARM_GUIDED_DEV") != "1" or not encoded:
        return {}, {}
    try:
        data = json.loads(base64.b64decode(encoded, validate=True))
        settings = data["settings"]
        drives = data["drives"]
        if not isinstance(settings, dict) or not isinstance(drives, dict):
            raise ValueError
        for key, value in settings.items():
            if key in FLAGS and type(value) is bool:
                continue
            if key in COUNTS and type(value) is int and 0 <= value <= 99999:
                continue
            if key in CHOICES and value in CHOICES[key]:
                continue
            raise ValueError
        for path, entry in drives.items():
            if not re.fullmatch(r"/dev/sr[0-9]+", path) or type(entry["bd"]) is not bool:
                raise ValueError
            if not all(isinstance(entry[k], str) and 0 < len(entry[k]) <= 100 for k in ("name", "model")):
                raise ValueError
        return settings, drives
    except (ValueError, TypeError, KeyError):
        raise ValueError("Invalid ARM_DEV_PROFILE. Check the development stack settings.") from None


def seed(template, destination):
    """Keep upstream defaults and comments, replacing only approved preference keys."""
    settings, _ = profile()
    settings.update(ARM_NAME="ARM Series DEV", DISABLE_LOGIN=False, EMBY_REFRESH=False)
    lines = template.read_text(encoding="utf-8").splitlines(keepends=True)
    for i, line in enumerate(lines):
        key = line.partition(":")[0]
        if key in settings:
            lines[i] = f"{key}: {json.dumps(settings.pop(key))}\n"
    if settings:
        raise ValueError("Unknown ARM setting. Verify the development template.")
    with destination.open("x", encoding="utf-8") as stream:
        stream.writelines(lines)


if __name__ == "__main__" and os.getenv("ARM_GUIDED_DEV") == "1":
    seed(Path("/opt/arm/setup/arm.yaml"), Path("/etc/arm/config/arm.yaml"))
