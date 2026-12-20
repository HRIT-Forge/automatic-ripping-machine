"""Open only the empty optical tray assigned by a Series session."""
import os
import re
import stat

# Linux UAPI, include/uapi/linux/cdrom.h
CDROM_DRIVE_STATUS, CDSL_CURRENT, CDROMEJECT = 0x5326, 0x7fffffff, 0x5309
CDS_NO_DISC, CDS_TRAY_OPEN = 1, 2


def _open_if_empty(fd, number, ioctl, major, minor):
    device = os.fstat(fd)
    if (not stat.S_ISBLK(device.st_mode) or major(device.st_rdev) != 11
            or minor(device.st_rdev) != number):
        raise ValueError("The optical device mapping changed. Check ARM's drive settings.")
    status = ioctl(fd, CDROM_DRIVE_STATUS, CDSL_CURRENT)
    if status == CDS_TRAY_OPEN:
        return "already_open"
    if status != CDS_NO_DISC:
        raise ValueError("This drive is occupied or cannot confirm an empty tray. Check it manually.")
    ioctl(fd, CDROMEJECT, 0)
    return "requested"


def open_empty(path):
    match = re.fullmatch(r"/dev/sr(0|[1-9][0-9]*)", path)
    if not match:
        raise ValueError("Guided opening requires an ARM optical drive at /dev/srN.")
    try:
        from fcntl import ioctl
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_EXCL | os.O_NOFOLLOW)
        try:
            return _open_if_empty(fd, int(match[1]), ioctl, os.major, os.minor)
        finally:
            os.close(fd)
    except (OSError, ImportError) as error:
        raise ValueError("ARM could not open the tray. Check the drive or load manually.") from error
