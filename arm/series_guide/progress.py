"""Read-only observations. Presence and size never establish a successful rip."""
from pathlib import Path
import stat
from statistics import median

from .title_selection import split_play_all
from .planning import group_start, position


def exclude_combined(disc):
    """Apply the same conservative selection rule to legacy and new scans."""
    if disc.get("approved_next") or disc.get("capture"):
        return
    _, combined = split_play_all(disc.get("files", []), disc.get("tracks", []))
    ids = {f["index"] for f in combined}
    for item in disc.get("files", []):
        if item.get("index") in ids and not disc.get("saved_names", {}).get(item["name"]):
            item.update(skip=True, play_all_candidate=True,
                        exclusion_reason="Play All: runtime matches the separate titles combined.")


def suggest_episodes(state, disc):
    if disc.get("repair") or disc.get("capture"):
        return
    # A missing episode still occupies its place. A deliberate exclusion or extra does not.
    rows = [f for f in disc.get("files", []) if (not f.get("skip") or f.get("check_error"))
            and not (f.get("a") == 0 and not f.get("unresolved"))]
    if not rows:
        return
    if disc.get("sizes"):
        first = group_start(state, disc)
        for i, f in enumerate(sorted(rows, key=lambda f: f["index"])):
            f.pop("suggestion", None)
            slot = position(disc, first+i) if first else None
            if slot and f.get("unresolved"):
                s, n = slot
                f["suggestion"] = dict(s=s, a=n, b=n, title=state.get("guide", {}).get(str(s), {}).get(str(n), ""))
        return
    first = disc.get("first") if not disc.get("first_unknown") else None
    previous = next((d for d in state["discs"] if d.get("s") == disc.get("s")
                     and d.get("d") == disc.get("d", 0)-1), None)
    if not first and previous:
        mapped = [f for f in previous.get("files", []) if not f.get("skip")]
        if mapped and all(f.get("a") and not f.get("unresolved") for f in mapped):
            first = max(f["b"] for f in mapped)+1
    if not first:
        return
    guide = state.get("guide", {}).get(str(disc.get("s")), {})
    for i, f in enumerate(sorted(rows, key=lambda f: f["index"])):
        n = first+i
        if f.get("unresolved") and str(n) in guide:
            f["suggestion"] = dict(s=disc["s"], a=n, b=n, title=guide[str(n)])


def observe(item, raw, safe, phase, output_name=None):
    observed = dict(stage="Waiting", bytes=None, status="waiting", expected_bytes=item.get("expected_bytes") or None)
    name = output_name or item.get("name", "")
    if safe and name and Path(name).name == name:
        try:
            info = (raw / name).lstat()
            if stat.S_ISREG(info.st_mode):
                observed["bytes"] = info.st_size
        except OSError:
            pass
    if item.get("skip"):
        observed.update(stage="Excluded · RAW preserved", status="excluded")
    elif phase in {"verified", "partial"}:
        observed.update(stage="Saved & verified", status="complete", bytes=(item.get("stamp") or [0, 0, None])[2])
    elif item.get("check_error"):
        observed.update(stage=item["check_error"], status="missing" if observed["bytes"] is None else "partial")
    elif item.get("duration"):
        observed.update(stage="Video and runtime passed · awaiting save", status="complete")
    elif observed["bytes"] is not None:
        observed.update(stage="Writing" if phase == "ripping" else "Present · verification needed",
                        status="writing" if phase == "ripping" else "unchecked")
    elif phase in {"blocked", "review"}:
        observed.update(stage="Missing · no output file", status="missing")
    return observed


def annotate(state, raw_root):
    if not state:
        return
    from .worker import match_output_names
    root = Path(raw_root).resolve()
    for disc in state["discs"]:
        if disc["state"] not in {"verified", "publishing", "partial"}:
            exclude_combined(disc)
        suggest_episodes(state, disc)
        raw = Path(disc.get("raw") or ".")
        safe = not raw.is_symlink() and raw.resolve().parent == root
        matched = {}
        if safe:
            try:
                present = {p.name for p in raw.iterdir() if p.suffix.lower() == ".mkv"}
                matched = match_output_names(disc.get("files", []), present)
            except (OSError, ValueError):
                pass  # Keep exact-name observations if the directory or scan is unavailable.
        for item in disc.get("files", []):
            item["progress"] = observe(item, raw, safe, disc["state"], matched.get(item.get("name")))
            if disc["state"] == "ripping" and disc.get("writing_index") is not None:
                progress = item["progress"]
                if item["index"] == disc["writing_index"]:
                    progress.update(status="writing", stage="Copying")
                elif progress["bytes"] is not None:
                    progress.update(status="unchecked", stage="Written · awaiting verification")
        present = [f for f in disc.get("files", []) if not f.get("skip") and f.get("sec")
                   and f["progress"]["bytes"]]
        if len(present) >= 3 and disc["state"] != "ripping":
            typical = median(f["progress"]["bytes"]/f["sec"] for f in present)
            for f in present:
                if f["progress"]["bytes"]/f["sec"] < typical*.9:
                    f["progress"]["warning"] = ("Smaller per minute than neighboring titles. "
                                                "VBR may explain this; inspect the video.")
