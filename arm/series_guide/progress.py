"""Read-only output observations; never treat file existence as successful completion."""
from pathlib import Path
import stat


def annotate(state, raw_root):
    if not state:
        return
    root = Path(raw_root).resolve()
    for disc in state["discs"]:
        raw = Path(disc.get("raw") or ".")
        safe = not raw.is_symlink() and raw.resolve().parent == root
        for item in disc.get("files", []):
            phase = disc["state"]
            observed = dict(stage="Waiting", bytes=None)
            if phase == "verified":
                observed["stage"] = "Saved & verified"
            elif item.get("duration"):
                observed["stage"] = "Verified · awaiting save"
            elif phase == "verifying":
                observed["stage"] = "Awaiting verification"
            elif phase == "blocked":
                observed["stage"] = "Stopped · check disc"
            name = item.get("name", "")
            if safe and name and Path(name).name == name:
                try:
                    info = (raw / name).lstat()
                    if stat.S_ISREG(info.st_mode):
                        observed["bytes"] = info.st_size
                        if phase == "ripping":
                            observed["stage"] = "Output started"
                except OSError:
                    pass
            item["progress"] = observed
