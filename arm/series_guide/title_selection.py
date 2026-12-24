"""Conservative Series-only detection of a redundant whole-disc compilation."""


def split_play_all(observations, expected=()):
    """Keep single/double episodes; require a run of at least three shorter titles to sum exactly.

    This is a heuristic, not an episode identity check. Known catalog episode
    signatures take precedence. Ambiguous scans remain available for review.
    """
    rows = list(observations)
    if len(rows) < 4 or any(not r.get("sec") for r in rows):
        return rows, []
    largest = max(rows, key=lambda r: r["sec"])
    if largest.get("matched"):
        return rows, []
    shorter = [r for r in rows if r is not largest]
    durations = [r["sec"] for r in shorter]
    if (min(durations) < 600 or max(durations) > min(durations) * 2.2
            or largest["sec"] < max(durations) * 2.5):
        return rows, []
    # Some discs expose another version of each episode after the first set.
    # Match a leading or trailing set, avoiding mixtures across version groups.
    ordered = sorted(shorter, key=lambda row: row.get("index", 0))
    sums_match = False
    for start in range(len(ordered)-2):
        total = 0
        for end in range(start, len(ordered)):
            total += ordered[end]["sec"]
            count = end-start+1
            if ((start == 0 or end == len(ordered)-1) and count >= 3
                    and abs(largest["sec"]-total) <= max(3, count)):
                sums_match = True
                break
        if sums_match:
            break
    if not sums_match:
        return rows, []
    for track in expected:
        if (track.get("a") and largest.get("src") and track.get("src") == largest["src"].lower()
                and track.get("size") == largest.get("size", 0) > 0
                and abs(track.get("sec", 0) - largest["sec"]) <= 1):
            return rows, []
    return shorter, [dict(largest, reason="Likely Play All: runtime matches the sum of the separate titles.")]


def needs_review(session, disc, files):
    """A count mismatch is a reason to ask, never a reason to discard a title."""
    prior = disc.get("retry_source") or {}
    if prior.get("selection_confirmed") or prior.get("excluded_indices"):
        return False  # Only an explicit choice can stand in for review on a retry.
    count = disc.get("episode_count")
    return session.get("title_review") in {"always", "batch", "capture"} or not count or len(files) != count


def estimate(state, disc, files):
    """Use guide runtime or a repeating cluster. Leave every title available."""
    from statistics import median
    typical = state.get("runtime")
    source = "Series runtime"
    if not typical:
        lengths = [f["sec"] for f in files if not f.get("possible_play_all")]
        clusters = [[n for n in lengths if abs(n-center) <= max(60, center*.1)] for center in lengths]
        best = max(clusters, key=len, default=[])
        if len(best) >= 2 and len(best) > len(lengths)/2:
            typical, source = round(median(best)), "Estimated from this disc"
    disc.update(typical=typical, runtime_source=source)
    for f in files:
        f.update(a=0, b=0, title="", unresolved=True)
        if f.get("possible_play_all"):
            hint = "Possible Play All"
        elif not typical:
            hint = "Check runtime"
        elif abs(f["sec"]-typical) <= max(60, typical*.16):
            hint = "Likely episode"
        else:
            hint = "Possible extra" if f["sec"] < typical else "Check long title"
        f.update(hint=hint, likely_episode=hint == "Likely episode")
