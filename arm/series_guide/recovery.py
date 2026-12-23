"""Explicit recovery operations. Existing RAW files are never overwritten or deleted."""
from pathlib import Path
from copy import deepcopy
import os
import stat
import subprocess

from . import worker


def recheck(store, token, config, accept_partial=False):
    with store.owned(token, {"blocked", "insert"}) as (state, disc):
        if disc.get("repair") and accept_partial and disc["state"] == "insert":
            raise ValueError("Cancel recovery to return to the previously saved episodes.")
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
        disc.pop("approved_next", None)
        disc.update(state="ripping", exact=False, owner=worker.process_identity())
    try:
        if disc.get("attempts") and not disc.get("awaiting_selection"):
            reuse_verified(disc, disc["files"], raw, config, recheck=True)
            with store.owned(token, {"ripping"}) as (_, row):
                row["files"] = disc["files"]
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


def _matches(prev, row, same_label):
    """Match a title on this disc independently of skipped compilations or other groups."""
    if (prev.get("skip") and not prev.get("check_error")) or not prev.get("sec") or not row.get("sec"):
        return False
    if prev.get("src") and row.get("src") and prev["src"] != row["src"]:
        return False
    same_source = bool(prev.get("src") and prev["src"] == row.get("src"))
    if abs(prev["sec"] - row["sec"]) > 1:
        # An unreadable probe can give a placeholder name and a bad runtime.
        # Only the exact new filename may be probed against the corrected runtime.
        return bool(same_label and same_source and prev.get("check_error") and not prev.get("stamp"))
    before, after = prev.get("expected_bytes"), row.get("expected_bytes")
    if before and after and before != after:
        return (same_label and same_source and prev["name"] == row["name"]
                and abs(before - after) <= before * .01)
    return True


def gap_titles(disc, files):
    """Reconcile the saved scan before requesting only previously failed track IDs."""
    repair = disc["repair"]
    original = repair["original"]
    same_label = bool(original.get("label") and original["label"] == disc.get("label"))
    fresh = {f["index"]: f for f in files}
    selected = []
    for old in original["files"]:
        if old.get("skip") and old["index"] not in repair["indices"]:
            continue
        row = fresh.get(old["index"])
        if not row or not _matches(dict(old, skip=False), row, same_label):
            raise ValueError("Scan differs from the saved disc. Check the disc before recovering missing titles.")
        if old["index"] in repair["indices"]:
            # Saved assignments may have been renamed since the original failure.
            row.update(unresolved=True, a=0, b=0, title="")
            selected.append(row)
    if not selected:
        raise ValueError("No missing titles matched the scan.")
    return selected


def _candidate(attempt, row, label, root):
    from arm.ripper import direct_mkv
    if not attempt.get("raw") or (attempt.get("label") and label and attempt["label"] != label):
        return None
    source = Path(attempt["raw"])
    if source.is_symlink() or source.resolve().parent != root or not source.is_dir():
        return None
    matches = [f for f in attempt.get("files") or [] if f["index"] == row["index"]]
    same_label = bool(label and label == attempt.get("label"))
    if len(matches) != 1 or not _matches(matches[0], row, same_label):
        return None
    prev = matches[0]
    recorded = prev.get("stamp")
    if not recorded and not same_label:
        return None
    name = prev["name"] if recorded else row["name"]
    if Path(name).name != name or not name.lower().endswith(".mkv"):
        return None
    if not recorded and prev["name"] == name and not (source / name).exists():
        present = {p.name for p in source.iterdir() if p.suffix.lower() == ".mkv"}
        matched = worker.match_output_names(attempt["files"], present)
        if name not in matched:
            return None
        name = matched[name]
    src = source / name
    try:
        stamp = direct_mkv._stamp(src)
        if recorded and list(stamp) != recorded:
            raise ValueError("A previous output changed. Recheck the original RAW files.")
        try:
            worker.check_video(src, row["sec"])
        except ValueError:
            return None
        if direct_mkv._stamp(src) == stamp:
            return src
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def reuse_verified(disc, files, raw, config, *, scan=None, recheck=False):
    """Look through this disc's attempts newest first. Only link validated selections."""
    prior = disc.get("retry_source")
    history = list(reversed(disc.get("attempts", [])))
    if prior and not recheck:
        # A missing-only retry must still detect a different disc, including
        # changes to verified titles outside the user's new selection.
        old = {f["index"]: f for f in prior["files"] if not f.get("skip")}
        current = {f["index"]: f for f in (files if scan is None else scan)}
        for row in disc.get("skipped_titles", []):
            i = row["index"]
            if (not row.get("manual_skip") and i in old and i not in current
                    and abs(old[i]["sec"] - row["sec"]) <= 1):
                del old[i]
        same_label = bool(disc.get("label") and prior.get("label") == disc["label"])
        if set(old) != set(current) or any(not _matches(old[i], current[i], same_label) for i in old):
            raise ValueError("The new scan differs from the previous attempt. Choose Rescan disc. RAW files are preserved.")
        if not history or history[0].get("raw") != prior.get("raw"):
            history.insert(0, prior)
    root = Path(config["RAW_PATH"]).resolve()
    target = Path(raw)
    if target.is_symlink() or target.resolve().parent != root:
        raise ValueError("Unexpected RAW directory.")
    present = {p.name for p in target.iterdir() if p.suffix.lower() == ".mkv"} if recheck else set()
    existing = worker.match_output_names(files, present) if present else {}
    needed = []
    for row in files:
        name = row["name"]
        if row.get("skip") or name in existing:
            continue
        if Path(name).name != name or not name.lower().endswith(".mkv"):
            raise ValueError("Invalid scanned filename.")
        for attempt in history:
            if recheck and attempt.get("raw") == str(target):
                continue
            src = _candidate(attempt, row, disc.get("label"), root)
            if src:
                os.link(src, target / name)
                row["reused_from"] = str(src)
                break
        else:
            needed.append(row["index"])
    return needed
