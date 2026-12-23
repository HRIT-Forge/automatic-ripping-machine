"""Match a physical disc without inferring episode identities from title order."""
import re
import unicodedata


def integer(value, low=1, high=9999):
    if not re.fullmatch(r"\d{1,5}", str(value)) or not low <= int(value) <= high:
        raise ValueError(f"Expected a number between {low} and {high}.")
    return int(value)


def clean(value, length=100):
    text = unicodedata.normalize("NFC", str(value))
    text = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', " ", text)
    value = re.sub(r"\s+", " ", text).strip(" .")[:length].strip(" .")
    while len(value.encode()) > 120:
        value = value[:-1]
    if not value or not any(c.isalnum() for c in value):
        raise ValueError("A show or feature name is required.")
    return value


def label_numbers(raw):
    """Keep label evidence separate from ARM's title, year and provider searches."""
    label = re.sub(r"[^A-Z0-9]+", " ", str(raw or "").upper()).strip()
    # A year, track number or digit embedded in a show's name is not a disc ID.
    numbers = r"(\d{1,3}|ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN)"
    words = "ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE TEN".split()

    def number(n):
        return int(n) if n.isdigit() else words.index(n)
    pairs = re.findall(r"(?:SEASON|SERIES|S) *" + numbers + r" *(?:DISC|DISK|DVD|BD|D) *" + numbers + r"(?!\d)", label)
    seasons = {number(x) for x, _ in pairs}
    discs = {number(x) for _, x in pairs}
    seasons.update(number(v) for v in re.findall(r"(?:^| )(?:SEASON|SERIES|S) *" + numbers + r"(?= |$)", label))
    discs.update(number(v) for v in re.findall(r"(?:^| )(?:DISC|DISK|DVD|BD|D) *" + numbers + r"(?= |$)", label))
    if re.fullmatch(r"\d{1,2}", label):
        discs.add(int(label))
    return {"s": sorted(seasons), "d": sorted(discs)}


def label_check(disc, labels):
    evidence = []
    for raw in dict.fromkeys(str(v).strip() for v in labels if v):
        parsed = label_numbers(raw)
        if not (parsed["s"] or parsed["d"]):
            continue
        for key, field in (("s", "season"), ("d", "disc")):
            if parsed[key] and parsed[key] != [disc[key]]:
                raise ValueError(f"Label {raw} conflicts with expected {field} {disc[key]}. "
                                 "Check the disc and drive before retrying.")
        evidence.append("Season and disc match" if parsed["s"] and parsed["d"] else
                        ("Disc number matches" if parsed["d"] else "Season matches"))
    return evidence[0] if evidence else "No number in label"


def series_name(title, year):
    show = clean(title, 90)
    return show + (f" ({year})" if year else "")


def disc_media(disc, fallback):
    fmt = re.sub(r"[^a-z0-9]", "", str(disc.get("format", "")).lower())
    if "bluray" in fmt or fmt.startswith(("bd", "uhd")):
        return "bd"
    if fmt.startswith("dvd"):
        return "dvd"
    return fallback


def compatible(state, disc, drive):
    return (disc_media(disc, state.get("media")) != "bd"
            or drive in state.get("bd_drives", []))


def make_session(options, pack, available, bd_drives=None):
    custom = pack.get("provider") == "manual"
    title = clean(options.get("title", "") if custom else pack["title"], 90)
    year = (options.get("year") if custom else pack.get("year")) or ""
    if year:
        year = str(integer(year, 1800, 2200))
    drives = options.get("drives")
    if (not isinstance(drives, list) or not drives or not set(drives) <= set(available)
            or len(set(drives)) != len(drives)):
        raise ValueError("Select available automatic drives.")
    provider = pack["provider"]
    total = integer(options["total"], 1, 300) if options.get("total") else None
    season_count = integer(options["seasonCount"], 1, 300) if options.get("seasonCount") else None
    media = options.get("media") or "any"
    if media not in {"any", "dvd", "bd"}:
        raise ValueError("Choose DVD, Blu-ray or mixed media.")
    discs = []
    if provider == "disc":
        wanted = options.get("selection", [])
        discs = [dict(x) for x in pack["discs"] if f'{x["s"]}.{x["d"]}' in wanted]
        for disc in discs:
            episodes = {(t["s"], e) for t in disc.get("tracks", []) if t.get("a")
                        for e in range(t["a"], t["b"] + 1)}
            if episodes:
                disc["episode_count"] = len(episodes)
    else:
        for row in options.get("seasons", []):
            s = integer(row["s"], 0, 999)
            n = integer(row["count"], 1, 100)
            first = integer(row.get("start", 1))
            start_disc = integer(row.get("disc", 1), 1, 999)
            per = row.get("per")
            counts = per if isinstance(per, list) else [per] * n
            if len(counts) != n:
                raise ValueError("Enter one count for the season or a count for each disc.")
            counts = [integer(value, 1, 100) if value is not None else None for value in counts]
            if len(discs) + n > 300 or start_disc + n - 1 > 999:
                raise ValueError("Check the number of selected discs.")
            for i in range(n):
                d = start_disc + i
                discs.append(dict(s=s, d=d, name=f"Season {s} Disc {d}", tracks=[],
                                  first=first, first_unknown=None in counts[:i], episode_count=counts[i]))
                first += counts[i] or 0
        discs.sort(key=lambda row: (row["s"], row["d"]))
    keys = {(d["s"], d["d"]) for d in discs}
    if not discs or len(keys) != len(discs) or len(discs) > 300:
        raise ValueError("Select 1–300 distinct discs.")
    if total and len(discs) > total:
        raise ValueError("The disc list exceeds the total for your set.")
    if season_count and len({s for s, d in keys if s}) > season_count:
        raise ValueError("The selected discs span more seasons than you entered.")
    for i, disc in enumerate(discs):
        disc.update(id=i+1, state="queued", drive="", job=None, reason="", files=[], label="", evidence="")
    if bd_drives is None:
        bd_drives = available if media == "bd" else []
    capable = [path for path in drives if path in bd_drives]
    if not capable and any(disc_media(d, media) == "bd" for d in discs):
        raise ValueError("Select an available Blu-ray drive for the Blu-ray discs.")
    selection = options.get("titleReview", "mismatch")
    if selection not in ("mismatch", "always"):
        raise ValueError("Choose when to review scanned titles.")
    state = dict(title=title, year=year, folder=series_name(title, year), provider=provider,
                 edition=pack.get("edition") or "Disc order", url=pack.get("url", ""),
                 guide=pack.get("guide", {}), drives=drives, discs=discs, active=True,
                 title_review=selection, review_all=options.get("reviewAll") is not False,
                 total=total, seasonCount=season_count, media=media, bd_drives=capable)
    assign(state)
    return state


BUSY = {"replacing", "confirming", "checking", "selecting", "ripping", "verifying", "publishing"}


def assign(state):
    if not state["active"]:
        return
    occupied = {d["drive"] for d in state["discs"] if d["state"] in BUSY | {"insert", "blocked"}}
    free = [p for p in state["drives"] if p not in occupied]
    queue = [d for d in state["discs"] if d["state"] == "queued"]
    if any(disc_media(d, state.get("media")) == "bd" for d in queue):
        free.sort(key=lambda p: p in state.get("bd_drives", []))
    for disc in queue:
        drive = next((p for p in free if compatible(state, disc, p)), None)
        if drive:
            disc.update(drive=drive, state="insert")
            free.remove(drive)
    if all(d["state"] in {"verified", "partial"} for d in state["discs"]):
        state["active"] = False


def episode_title(session, season, episode):
    return session["guide"].get(str(season), {}).get(str(episode), "")


def suggest(session, disc, observations):
    """Require an unambiguous match to each title before automatic publication."""
    if not observations:
        raise ValueError("The drive reported no usable titles. Check the disc and minimum length.")
    files = []
    matched = set()
    expected = disc["tracks"]
    confident = bool(expected)
    first = disc["first"]
    season_guide = session["guide"].get(str(disc["s"]), {})
    count = disc.get("episode_count")
    different_count = count is not None and len(observations) != count
    for offset, obs in enumerate(sorted(observations, key=lambda t: t["index"])):
        # Source playlist / DVD title, exact scan byte count and duration must agree.
        choices = [t for t in expected if obs["src"] and t["src"] == obs["src"].lower()
                   and t["size"] == obs["size"] > 0 and abs(t["sec"] - obs["sec"]) <= 1 and t["sec"]]
        match = choices[0] if len(choices) == 1 and choices[0]["index"] not in matched else None
        a = first + offset
        b, s = a, disc["s"]
        title = episode_title(session, s, a)
        unresolved = False
        if match:
            matched.add(match["index"])
        if match and match["kind"] != "unknown":
            a, b, s, title = match["a"], match["b"], match["s"], match["title"]
        else:
            confident = False
            # A catalog miss may be an extra, a combined episode or a different
            # edition. Don't silently invent an episode or classify it as an extra.
            if (expected or different_count or disc.get("first_unknown")
                    or (season_guide and str(a) not in season_guide)):
                a = b = 0
                title = ""
                unresolved = True
        files.append(dict(name=obs["name"], index=obs["index"], sec=obs["sec"], s=s, a=a, b=b,
                          expected_bytes=obs.get("size", 0), src=obs.get("src", ""),
                          title=title, unresolved=unresolved, matched=bool(match and match["kind"] != "unknown")))
    missing = [t for t in expected if t["a"] and t["index"] not in matched]
    if missing:
        confident = False
    if len({f["name"] for f in files}) != len(files):
        raise ValueError("The drive reported duplicate track names.")
    note = "" if confident else ("Disc order suggested. Check the episode numbers and extras before approving."
                                 if not expected else "The scan does not fully match the edition. Check every title.")
    if different_count:
        note = f"Found {len(files)} titles for {count} expected episodes. Check for extras or combined episodes."
    if any(f["unresolved"] for f in files):
        note += " Assign each blank row an episode number, a range or X for an extra."
    return files, confident, note


def code(row):
    a, b = row["a"], row["b"]
    return f'S{row["s"]:02d}E{a:02d}' + (f"-E{b:02d}" if b != a else "")


def naming(session, disc, files):
    # All paths are constructed here. The browser never supplies a filename or directory.
    stem = session["title"].replace(" ", "-")
    used = set()
    result = []
    for row in files:
        if row.get("skip"):
            result.append(None)
            continue
        if row.get("unresolved"):
            raise ValueError("Assign each track an episode number, a range or X for an extra.")
        s = integer(row["s"], 0, 999)
        a, b = integer(row["a"], 0), integer(row["b"], 0)
        if a:
            if b < a or b - a > 99:
                raise ValueError("Invalid episode range.")
            nums = {(s, n) for n in range(a, b + 1)}
            if nums & used:
                raise ValueError("Two tracks cover the same episode.")
            used |= nums
            result.append(stem + "-" + code(row) + ".mkv")
        else:
            title = clean(row["title"] or "Extra", 62)
            result.append(f'Featurettes/S{disc["s"]:02d}D{disc["d"]:02d}-T{row["index"]:02d} - {title}.mkv')
    kept = [name for name in result if name is not None]
    if not kept or len(set(kept)) != len(kept):
        raise ValueError("Check the proposed filenames.")
    return result, used


def edit(session, disc, changes):
    if not isinstance(changes, list) or len(changes) != len(disc["files"]):
        raise ValueError("Review every track on this disc.")
    revised = []
    for row, change in zip(disc["files"], changes):
        if integer(change["index"], 0) != row["index"]:
            raise ValueError("The title order changed. Refresh and try again.")
        if change.get("skip") is True:
            revised.append(dict(row, skip=True, a=0, b=0, title="Excluded title", unresolved=False))
            continue
        if row.get("check_error"):
            raise ValueError("A missing or failed file cannot be published. Keep it excluded or re-rip it.")
        s = integer(change["s"], 0, 999)
        a = integer(change["a"], 0)
        b = integer(change["b"], 0) if a else 0
        title = (episode_title(session, s, a) if a else clean(change.get("title") or "Extra", 62))
        if a and not title and (s, a, b) == (row["s"], row["a"], row["b"]):
            title = row["title"]
        revised.append(dict(row, s=s, a=a, b=b, title=title, unresolved=False, skip=False))
    naming(session, disc, revised)
    return revised
