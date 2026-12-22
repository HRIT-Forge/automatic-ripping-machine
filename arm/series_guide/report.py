"""Downloadable manual follow-up for unresolved disc outputs, never Play All."""
import csv
from io import StringIO
from copy import deepcopy

from .progress import exclude_combined, suggest_episodes


FIELDS = ("Series", "Season", "Disc", "Status", "File", "Episode", "Episode basis", "Problem", "RAW folder", "Drive")


def rows(session):
    result = []
    state = deepcopy(session)
    for disc in state["discs"]:
        if disc["state"] == "verified":
            continue
        attempt = disc
        if disc["state"] == "insert" and disc.get("attempts"):
            attempt = dict(disc, **{k: disc["attempts"][-1].get(k) for k in ("files", "raw", "reason")})
        attempt["files"] = attempt.get("files") or []
        exclude_combined(attempt)
        suggest_episodes(state, attempt)
        failed = [f for f in attempt["files"] if f.get("check_error") and not f.get("play_all_candidate")]
        for f in failed:
            episode = f.get("missing_episode") or f.get("suggestion") or f
            a, b = episode.get("a"), episode.get("b")
            code = f'S{episode.get("s", disc["s"]):02d}E{a:02d}' if a else "Unassigned; inspect manually"
            if a and b and b != a:
                code += f"-E{b:02d}"
            basis = episode.get("basis") or ("Suggested order; confirm DVD order" if f.get("unresolved")
                                             else "Assigned episode")
            result.append([state["title"], disc["s"], disc["d"], disc["state"], f["name"], code, basis,
                           f["check_error"], attempt.get("raw", ""), disc.get("drive", "")])
        if not failed and disc["state"] == "blocked":
            result.append([state["title"], disc["s"], disc["d"], "blocked", "Inspect disc", "", "",
                           disc.get("reason", "Check disc"), attempt.get("raw", ""), disc.get("drive", "")])
    return result


def render(session):
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(FIELDS)
    for row in rows(session):
        # Keep external disc labels and filenames literal when opened in a spreadsheet.
        writer.writerow(["'"+value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                         else value for value in row])
    return output.getvalue()
