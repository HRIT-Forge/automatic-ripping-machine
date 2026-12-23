"""Explicit recovery operations. Existing RAW files are never overwritten or deleted."""
from pathlib import Path
from copy import deepcopy
import os
import stat

from . import worker


def recheck(store, token, config, accept_partial=False):
    with store.owned(token, {"blocked", "insert"}) as (state, disc):
        if disc["state"] == "insert":
            if not accept_partial or disc.get("job") is not None or not disc.get("attempts"):
                raise ValueError("No failed attempt is available to review.")
            loading = state.get("loading")
            if loading and loading["queue"] != [disc["id"]]:
                raise ValueError("Stop guiding the other bays before reviewing this attempt.")
            previous = disc["attempts"][-1]
            disc.update(raw=previous.get("raw"), files=deepcopy(previous.get("files")),
                        label=previous.get("label", ""))
            state.pop("loading", None)
        if not disc.get("raw") or not disc.get("files"):
            raise ValueError("No saved scan to check. Re-rip this disc; previous RAW files are kept.")
        raw = disc["raw"]
        disc.update(state="ripping", exact=False, owner=worker.process_identity())
    try:
        worker.verify(store, token, raw, config, accept_partial)
    except Exception as error:
        try:
            store.blocked(token, error)
        except ValueError:
            pass
        if accept_partial:
            raise


def raw_listing(store, token, config):
    session, _ = store.view(token[0])
    disc = next(d for d in session["discs"] if d["id"] == token[1] and d["job"] == token[2])
    raw = Path(disc.get("raw") or ".")
    if raw.is_symlink() or raw.resolve().parent != Path(config["RAW_PATH"]).resolve():
        raise ValueError("No RAW folder is recorded for this attempt.")
    rows = []
    if raw.is_dir():
        for p in sorted(raw.iterdir()):
            info = p.lstat()
            if stat.S_ISREG(info.st_mode):
                rows.append(dict(name=p.name, bytes=info.st_size))
    return dict(path=str(raw), files=rows)


def reuse_verified(disc, files, raw, config, *, scan=None):
    """A fresh scan must agree before a missing-only retry can reuse an output."""
    from arm.ripper import direct_mkv
    prior = disc.get("retry_source")
    if not prior:
        return None
    old = {f["index"]: f for f in prior["files"] if not f.get("skip")}
    # Validate the entire retry scan, including rows unchecked during this review.
    current = {f["index"]: f for f in (files if scan is None else scan)}
    if set(old) != set(current) or any(abs(old[i]["sec"]-current[i]["sec"]) > 1 for i in old):
        raise ValueError("The new scan differs from the previous attempt. Use a full re-rip; partials are preserved.")
    source = Path(prior["raw"])
    if source.is_symlink() or source.resolve().parent != Path(config["RAW_PATH"]).resolve():
        raise ValueError("Previous RAW folder changed. Use a full re-rip.")
    needed = []
    for f in files:
        i = f["index"]
        prev = old[i]
        if not prev.get("duration") or not prev.get("stamp"):
            needed.append(i)
            continue
        if (prev.get("src") and f.get("src") and prev["src"] != f["src"]
                or prev.get("expected_bytes") and f.get("expected_bytes")
                and prev["expected_bytes"] != f["expected_bytes"]):
            raise ValueError("Title signature changed. Use a full re-rip; partials are preserved.")
        src = source / prev["name"]
        if Path(prev["name"]).name != prev["name"] or list(direct_mkv._stamp(src)) != prev["stamp"]:
            raise ValueError("A previous output changed. Recheck the original RAW files.")
        worker.check_video(src, prev["sec"])
        dst = Path(raw) / f["name"]
        os.link(src, dst)  # Exclusive creation on the same RAW volume; never overwrite.
        f["reused_from"] = str(src)
    return needed
