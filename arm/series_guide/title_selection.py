"""Conservative Series-only detection of a redundant whole-disc compilation."""


def split_play_all(observations, expected=()):
    """Keep single/double episodes; require at least three shorter titles and a runtime sum match.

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
            or largest["sec"] < max(durations) * 2.5
            or abs(largest["sec"] - sum(durations)) > max(3, len(shorter))):
        return rows, []
    for track in expected:
        if (track.get("a") and largest.get("src") and track.get("src") == largest["src"].lower()
                and track.get("size") == largest.get("size", 0) > 0
                and abs(track.get("sec", 0) - largest["sec"]) <= 1):
            return rows, []
    return shorter, [dict(largest, reason="Likely Play All: runtime matches the sum of the separate titles.")]
