"""Validate individual outputs while retaining useful results from a failed disc."""
from pathlib import Path
import subprocess

from .progress import exclude_combined


def inspect(disc, raw, config):
    from arm.ripper import direct_mkv
    from .worker import check_video, match_output_names
    raw = Path(raw)
    if raw.is_symlink() or raw.resolve().parent != Path(config["RAW_PATH"]).resolve():
        raise ValueError("Unexpected RAW directory. Original files were not changed.")
    exclude_combined(disc)
    files = disc["files"]
    selected = [f for f in files if not f.get("skip")]
    present = {p.name for p in raw.iterdir() if p.suffix.lower() == ".mkv"}
    matched = match_output_names(selected, present)
    excluded = {f["name"] for f in files if f.get("skip")}
    excluded.update(f["name"] for f in disc.get("skipped_titles", []))
    errors = []
    for f in selected:
        scanned = f["name"]
        f.pop("check_error", None)
        f.pop("duration", None)
        f.pop("stamp", None)
        if scanned not in matched:
            f["check_error"] = "Missing · file was not written"
        else:
            try:
                src = raw / matched[scanned]
                stamp = list(direct_mkv._stamp(src))
                measured = check_video(src, f["sec"])
                if stamp != list(direct_mkv._stamp(src)):
                    raise ValueError("File changed during verification")
                f.update(stamp=stamp, duration=measured)
                if src.name != scanned:
                    f.update(scan_name=scanned, name=src.name,
                             match_note="Alternate MakeMKV filename matched by title suffix and verified runtime.")
                    disc["exact"] = False
            except (OSError, ValueError, subprocess.SubprocessError):
                f["check_error"] = "Incomplete or unreadable · video/runtime check failed"
        if f.get("check_error"):
            errors.append(f)
    unlisted = sorted(present - set(matched.values()) - excluded)
    parts = []
    missing = [f["name"] for f in errors if f["check_error"].startswith("Missing")]
    failed = [f["name"] for f in errors if f["name"] not in missing]
    if missing:
        parts.append(f"{len(missing)} of {len(selected)} required files were not written ({', '.join(missing)}).")
    if failed:
        parts.append(f"{len(failed)} files failed video/runtime checks ({', '.join(failed)}).")
    if unlisted:
        parts.append(f"Unmatched files need inspection: {', '.join(unlisted)}.")
    if not selected:
        parts.append("No individual titles are selected.")
    if parts:
        parts.append("Re-rip missing or failed titles, or review the available files. All RAW files are preserved.")
    disc["check_summary"] = " ".join(parts) or "All selected files passed video and runtime checks."
    return errors, unlisted
