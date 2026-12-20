"""Read optical media identity when a container's udev cache is incomplete."""
import logging
import re
import subprocess


def _medium(properties):
    for prefix, medium in (("ID_CDROM_MEDIA_BD", "bluray"), ("ID_CDROM_MEDIA_DVD", "dvd")):
        if any((key == prefix or key.startswith(prefix + "_")) and value == "1"
               for key, value in properties.items()):
            return medium
    try:
        if int(properties.get("ID_CDROM_MEDIA_TRACK_COUNT_AUDIO", 0)) > 0:
            return "music"
    except (TypeError, ValueError):
        pass
    return "unknown"


def _probe(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors="replace",
                                timeout=15, check=True)
    except (OSError, subprocess.SubprocessError) as error:
        logging.warning("Media identification probe %s failed: %s", command[0], type(error).__name__)
        return {}
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def identify(devpath, properties):
    """Return media type and label; drive capabilities alone never identify a disc."""
    medium = _medium(properties)
    label = properties.get("ID_FS_LABEL", "")
    if not re.fullmatch(r"/dev/sr[0-9]+", devpath):
        return medium, label
    if medium == "unknown":
        medium = _medium(_probe(["/lib/udev/cdrom_id", devpath]))
    if not label:
        label = _probe(["blkid", "-p", "-o", "export", devpath]).get("LABEL", "")
    return medium, label
