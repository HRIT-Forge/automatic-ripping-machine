"""Read-only proposals for a batch of already loaded TV discs.

No database, device access, or ripper calls. A volume label can identify a
disc slot but never the titles on the disc or the edition of a show.
"""
from collections import Counter, defaultdict
import re

from . import planning

_NUMBER = r"(?:[0-9]{1,3}|ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN)"
_SLOT = re.compile(
    rf"(?P<show>.*?)(?:SEASON|SERIES|S) *{_NUMBER} *(?:DISC|DISK|DVD|BD|D) *{_NUMBER}"
)


_GROUP_SLOT = re.compile(
    r"(.+?) *(?:SEASONS?|S) *([0-9]{1,3}) +(?:AND +)?(?:S *)?([0-9]{1,3}) *(?:DISC|DISK|DVD|D) *([0-9]{1,3})"
)


def _key(text):
    return "".join(c for c in str(text).casefold() if c.isalnum())


def _identity(show, labels):
    seasons, discs = set(), set()
    tagged = False
    for label in labels:
        parsed = planning.label_numbers(label)
        seasons.update(parsed["s"])
        discs.update(parsed["d"])
        # Only a complete label with the chosen show's own prefix can identify
        # a slot. Don't mix independent fragments from two different labels.
        if not (parsed["s"] and parsed["d"]):
            continue
        match = _SLOT.fullmatch(re.sub(r"[\W_]+", " ", label.upper()).strip())
        if not match:
            return None, "Check the complete volume label"
        prefix = match["show"]
        if _key(prefix) and _key(prefix) != _key(show):
            return None, "Check the show name"
        tagged |= bool(_key(prefix))
    if len(seasons) > 1 or len(discs) > 1:
        return None, "Conflicting label numbers"
    if not tagged or not seasons or not discs or 0 in discs:
        return None, "Confirm the show, season and disc"
    return (next(iter(seasons)), next(iter(discs))), ""


def inspect_batch(show, media):
    """Keep input order for display. Do not infer disc order from bay order."""
    planning.clean(show, 90)
    rows = []
    seen = set()
    for medium in media:
        drive = medium["drive"]
        if not drive or drive in seen:
            raise ValueError("Expected one entry per drive.")
        seen.add(drive)
        labels = list(dict.fromkeys(str(v).strip() for v in medium["labels"] if v and str(v).strip()))
        slot, reason = _identity(show, labels)
        s, d = slot or (None, None)
        rows.append(dict(drive=drive, labels=labels, s=s, d=d, reason=reason))
    counts = Counter((r["s"], r["d"]) for r in rows if not r["reason"])
    for row in rows:
        if counts[row["s"], row["d"]] > 1:
            row["reason"] = "Two drives claim the same disc"
    return rows


def check_slot(show, disc, labels):
    """An uncertain label holds just this drive for an explicit decision."""
    labels = [str(v).strip() for v in labels if v and str(v).strip()]
    try:
        evidence = planning.label_check(disc, labels)
    except ValueError:
        return dict(evidence="The label disagrees with the requested disc. Check the printed disc.",
                    needs_confirmation=True, source="conflict")
    if disc.get("through") and len(labels) == 1:
        group = _GROUP_SLOT.fullmatch(re.sub(r"[\W_]+", " ", labels[0].upper()).strip())
        if (group and _key(group[1]) == _key(show)
                and tuple(map(int, group.groups()[1:])) == (disc["s"], disc["through"], disc["d"])):
            return dict(evidence="Both seasons and disc match", needs_confirmation=False, source="label")
    slot, reason = _identity(show, labels)
    if slot == (disc["s"], disc["d"]):
        return dict(evidence=evidence, needs_confirmation=False, source="label")
    if labels and all(_key(label) == _key(show) for label in labels):
        reason = "Only the show name appears on the disc"
    return dict(evidence=reason or evidence, needs_confirmation=True, source="prompt")


def parse_position(text):
    if not isinstance(text, str) or len(text) > 80:
        raise ValueError("Enter a season and disc number.")
    match = re.fullmatch(r"\s*(?:season|s)\s*([0-9]{1,3})\s*[,._ -]?\s*(?:disc|disk|d)\s*([0-9]{1,3})\s*",
                         text, re.I)
    if not match or int(match[2]) == 0:
        raise ValueError("Use Season 1, Disc 3 or S01D03.")
    return int(match[1]), int(match[2])


def confirm_position(state, disc, text):
    """Keep each live drive/job token stable when correcting its requested position."""
    s, d = parse_position(text)
    target = next((r for r in state["discs"] if (r["s"], r["d"]) == (s, d)), None)
    if target is None:
        raise ValueError("That disc is outside this session. Check your selected discs.")
    if target is not disc:
        if disc.get("repair") or target.get("repair"):
            raise ValueError("Keep the original disc assignment during gap recovery.")
        if target["state"] not in {"queued", "insert", "confirming"}:
            raise ValueError("That disc is already being processed or saved. Check the bay.")
        if (not planning.compatible(state, target, disc["drive"]) or
                (target["drive"] and not planning.compatible(state, disc, target["drive"]))):
            raise ValueError("This swap would put a Blu-ray in a DVD-only drive.")
        # Physical state, labels, job IDs, and RAW paths belong to the drive.
        # Only the requested catalog entries move.
        for key in ("s", "d", "first", "first_unknown", "name", "tracks", "format", "episode_count", "through", "sizes"):
            if key in disc or key in target:
                left, right = disc.pop(key, None), target.pop(key, None)
                if left is not None:
                    target[key] = left
                if right is not None:
                    disc[key] = right
        if target["state"] == "confirming":
            target.update(evidence="The requested disc changed. Check the printed disc.")
    disc.update(source="user", needs_confirmation=False, evidence="You confirmed the disc", state="checking")


def guided_batch(show, media, prompts):
    """Compare each actual drive to its original prompt. Never reassign on a mismatch."""
    if len(media) != len(prompts) or len(set(prompts.values())) != len(prompts):
        raise ValueError("Each bay needs a distinct requested disc.")
    rows = inspect_batch(show, media)
    for row in rows:
        if row["drive"] not in prompts:
            raise ValueError("The drive list changed. Check the bay assignments.")
        s, d = prompts[row["drive"]]
        row.update(s=planning.integer(s, 0, 999), d=planning.integer(d, 1, 999))
        row.update(check_slot(show, row, row["labels"]))
        row["reason"] = row["evidence"] if row["source"] != "label" else ""
    return rows


def preview_session(pack, media, episode_counts, prompts=None, confirmed=None):
    """Build an in-memory draft. Counts must describe episodes, not files.

    Start a fresh sequence for each season. Stop at a gap rather than
    silently assigning every subsequent episode to the wrong disc.
    """
    if prompts is None:
        rows = inspect_batch(pack["title"], media)
    else:
        rows = guided_batch(pack["title"], media, prompts)
        for row in rows:
            if row["needs_confirmation"] and (confirmed or {}).get(row["drive"]) == (row["s"], row["d"]):
                row.update(reason="", source="user", needs_confirmation=False)
    if not rows or any(row["reason"] for row in rows):
        raise ValueError("Resolve missing, conflicting or duplicate labels first.")
    ordered = sorted(rows, key=lambda r: (r["s"], r["d"]))
    drives = [r["drive"] for r in ordered]
    slots = [(r["s"], r["d"]) for r in ordered]
    opts = dict(title=pack["title"], year=pack.get("year"), drives=drives)
    if pack["provider"] == "disc":
        wanted = set(slots)
        selected = [d for d in pack["discs"] if (d["s"], d["d"]) in wanted]
        if len(selected) != len(slots):
            raise ValueError("Check the selected physical edition.")
        # make_session preserves catalog order, even for a non-sequential box set.
        by_slot = dict(zip(slots, drives))
        opts["drives"] = [by_slot[d["s"], d["d"]] for d in selected]
        opts["selection"] = [f"{s}.{d}" for s, d in slots]
    else:
        opts["seasons"] = []
        last = defaultdict(int)
        first = defaultdict(lambda: 1)
        for s, d in slots:
            if d != last[s] + 1:
                raise ValueError(f"Need the preceding disc counts for season {s}, disc {d}.")
            count = planning.integer(episode_counts.get((s, d)), 1, 100)
            guide = pack.get("guide", {}).get(str(s), {})
            if guide and any(str(n) not in guide for n in range(first[s], first[s]+count)):
                raise ValueError(f"Season {s}, disc {d} extends beyond the episode guide.")
            opts["seasons"].append(dict(s=s, disc=d, count=1, start=first[s], per=count))
            first[s] += count
            last[s] = d
    state = planning.make_session(opts, pack, drives)
    evidence = {row["drive"]: row for row in rows}
    for disc in state["discs"]:
        row = evidence[disc["drive"]]
        labels = row["labels"]
        disc["evidence"] = planning.label_check(disc, labels)
        disc["source"] = row.get("source", "label")
        if disc["source"] == "user":
            disc["evidence"] = "You confirmed the requested disc"
        disc["label"] = labels[0] if labels else ""
        if pack["provider"] != "disc":
            disc["episode_count"] = int(episode_counts[disc["s"], disc["d"]])
    return state
