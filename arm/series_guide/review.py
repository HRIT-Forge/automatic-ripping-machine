"""On-demand inventory for manual Series review. Never change files or assignments."""
from pathlib import Path
import re

from .progress import annotate


def inventory(state, config):
    root = Path(config["COMPLETED_PATH"]).resolve()
    folder = root / "tv" / state["folder"]
    if folder.parent != root / "tv" or folder.resolve() != folder or not root.is_dir():
        raise ValueError("Cannot inspect the completed TV folder.")
    annotate(state, config["RAW_PATH"])
    saved = {}
    raw = {}
    for disc in state["discs"]:
        if disc["state"] in {"verified", "partial"}:
            for row in disc["files"]:
                if not row.get("skip") and row.get("target"):
                    saved[row["target"]] = row
        else:
            raw[disc["id"]] = sum(bool(f["progress"].get("bytes")) and not f.get("skip")
                                  for f in disc.get("files", []))
    files, issues = [], []
    for directory in (folder, folder / "Featurettes"):
        if directory.is_symlink():
            raise ValueError("Cannot inspect a linked media folder.")
        if not directory.exists():
            continue
        for path in directory.iterdir():
            if path.suffix.lower() != ".mkv":
                continue
            name = str(path.relative_to(folder))
            row = saved.pop(name, None)
            if path.is_symlink() or not path.is_file() or not path.stat().st_size:
                issues.append(f"Check file · {name}")
                continue
            size = path.stat().st_size
            if row is None:
                issues.append(f"Outside this session · {name}")
            elif row.get("stamp") and row["stamp"][2] != size:
                issues.append(f"Size changed · {name}")
            match = re.search(r"S(\d{1,3})E(\d{1,4})(?:-E(\d{1,4}))?\.mkv$", name, re.I)
            if directory == folder and match:
                season, start, end = int(match[1]), int(match[2]), int(match[3] or match[2])
                if (row and row.get("s") == season and row.get("a") == start and row.get("b") == start+1
                        and end == start and not match[3] and (not row.get("stamp") or row["stamp"][2] == size)):
                    end = row["b"]
                if start and start <= end <= start + 99:
                    files.append(dict(name=name, s=season, a=start, b=end, size=size))
                    continue
                issues.append(f"Check episode range · {name}")
    issues.extend(f"Missing saved file · {name}" for name in saved)
    return dict(files=files, raw=raw, issues=issues)
