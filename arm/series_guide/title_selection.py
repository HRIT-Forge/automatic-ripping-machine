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
    return session.get("title_review") in {"always", "batch"} or not count or len(files) != count
