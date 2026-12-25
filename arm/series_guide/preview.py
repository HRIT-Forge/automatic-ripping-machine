"""Short, seekable previews of verified files. No client-supplied paths."""
import fcntl
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time

from . import planning
from .store import pick


def source(state, request, config):
    if not state or state["id"] != request["id"] or any(
            d["state"] not in ("review", "verified", "partial") or d.get("repair") for d in state["discs"]):
        raise ValueError("Finish all discs before previewing during naming.")
    disc = pick(state, request["disc"])
    index = planning.integer(request["row"], 0, len(disc["files"])-1)
    row = disc["files"][index]
    if disc["job"] != request["job"] or row.get("check_error") or row.get("skip"):
        raise ValueError("This title is unavailable.")
    if disc["state"] == "review":
        root = Path(config["RAW_PATH"]).resolve()
        folder = Path(disc["raw"])
        if folder.is_symlink() or folder.resolve().parent != root:
            raise ValueError("Invalid RAW location.")
        path = folder.resolve() / row["name"]
        expected = row.get("stamp")
        if path.parent != folder.resolve():
            raise ValueError("Unexpected RAW title.")
    else:
        root = Path(config["COMPLETED_PATH"]).resolve()
        folder = root / "tv" / state["folder"]
        path = folder / row["target"]
        if (folder.parent != root / "tv" or path.parent not in (folder, folder / "Featurettes")
                or path.resolve() != path):
            raise ValueError("Unexpected saved title.")
        expected = row.get("output_stamp")
    if path.suffix.lower() != ".mkv" or not expected:
        raise ValueError("Only verified MKVs can be previewed.")
    offset = planning.integer(request["offset"], 0, int(row.get("duration") or row["sec"])-1)
    return path, expected, offset


def clip(store, request, config, busy):
    with store.path.with_suffix(".preview.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Another preview is being prepared.") from error
        state, _ = store.view(request["id"])
        path, expected, offset = source(state, request, config)
        if busy():
            raise ValueError("Preview waits until every bay is idle.")
        with path.open("rb") as video, tempfile.TemporaryFile() as output:
            info = os.fstat(video.fileno())
            if (path.is_symlink() or not stat.S_ISREG(info.st_mode)
                    or [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns] != expected):
                raise ValueError("File changed since verification.")
            fd = video.fileno()
            cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(offset), "-threads", "1",
                   "-i", f"/dev/fd/{fd}", "-t", "30", "-map", "0:v:0", "-map", "0:a:0?",
                   "-vf", "scale=640:trunc(640/dar/2)*2,setsar=1", "-pix_fmt", "yuv420p",
                   "-c:v", "libx264", "-preset", "veryfast", "-threads", "2", "-crf", "25",
                   "-c:a", "aac", "-ac", "2", "-b:a", "96k", "-fs", "12000000",
                   "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"]
            with subprocess.Popen(cmd, pass_fds=(fd,), stdout=output, stderr=subprocess.DEVNULL) as proc:
                end = time.monotonic()+35
                try:
                    while proc.poll() is None:
                        try:
                            proc.wait(timeout=.5)
                        except subprocess.TimeoutExpired:
                            if busy() or time.monotonic() > end:
                                raise ValueError("Preview stopped. Check that all bays are idle and retry.")
                finally:
                    if proc.poll() is None:
                        proc.kill()
                if proc.returncode or not output.tell() or busy():
                    raise ValueError("Could not prepare a preview. Check the title and drive activity.")
                output.seek(0)
                return output.read()
