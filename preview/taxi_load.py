"""Offline DVD volume-label replay. No title metadata or disc contents."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "arm"))
from series_guide import batch, planning  # noqa: E402

# Simulated devices use a different order from the bay numbers. Bays 3 and 8
# have the same generic label and require separate confirmations.
READINGS = [
    (1, "TAXI_SEASON1_DISC1"),
    (0, "Taxi_Season1_Disc2"),
    (3, "TAXI"),
    (2, "Taxi_Season2_Disc1"),
    (5, "Taxi_Season2_Disc2"),
    (7, "Taxi_Season2_Disc3"),
    (4, "TAXI_SEASON2_DISC4"),
    (6, "TAXI"),
]
MEDIA = [dict(drive=f"/dev/sr{n}", labels=[label, label.upper()]) for n, label in READINGS]
DRIVES = [r["drive"] for r in MEDIA]
REQUESTS = dict(zip(DRIVES, [(1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (2, 3), (2, 4), (3, 1)]))
CONFIRMED = {"/dev/sr3": (1, 3), "/dev/sr6": (3, 1)}


def starting_state():
    return planning.make_session(dict(title="Taxi", year=1978, drives=DRIVES,
                                      seasons=[dict(s=s, count=n) for s, n in [(1, 3), (2, 4), (3, 1)]]),
                                 dict(provider="manual"), DRIVES)


def example():
    state = starting_state()
    readings = []
    for disc, medium in zip(state["discs"], MEDIA):
        label = medium["labels"][0]
        readings.append(dict(label=label, **batch.check_slot(state["title"], disc, [label])))
        # This replay covers position only. Don't include estimated episode offsets.
        disc.pop("first")
    state.update(id="taxi", replay=True, loaded=False, readings=readings, total=17,
                 layout=[3, 4, 4, 3, 3], episodeCounts=[22, 24, 20, 24, 24],
                 orderNote="Check season 1 before naming files. The two parts of Memories of Cab 804 "
                           "are episodes 11–12 in aired order and 21–22 in TheTVDB’s DVD order.",
                 references=[
                     dict(title="Wikipedia · Release", url="https://en.wikipedia.org/wiki/Taxi_(TV_series)#Home_media"),
                     dict(title="Wikipedia · Episodes", url="https://en.wikipedia.org/wiki/List_of_Taxi_episodes"),
                     dict(title="TheTVDB · DVD order", url="https://www.thetvdb.com/series/taxi/allseasons/dvd"),
                     dict(title="TVmaze · Aired order", url="https://www.tvmaze.com/shows/2218/taxi/episodes")])
    return state


def build(path):
    ui = ROOT / "arm/ui"
    page = (ui / "templates/series.html").read_text(encoding="utf8")
    css = (ui / "static/css/series.css").read_text(encoding="utf8")
    js = (ui / "static/js/series.js").read_text(encoding="utf8")
    simulator = (ROOT / "preview/simulator.js").read_text(encoding="utf8")
    data = json.dumps(example(), ensure_ascii=True).replace("<", "\\u003c")
    page = re.sub(r'<meta name="csrf-token".*\n', '', page)
    page = re.sub(r'<title>.*</title>', '<title>Taxi · Guided loading · ARM</title>', page)
    page = re.sub(r'<link rel="stylesheet".*', lambda _: f"<style>{css}</style>", page)
    script = "<script>window.armSeriesExample=" + data + ";</script>\n"
    script += "<script>" + simulator + "</script>\n<script>" + js + "</script>"
    page = re.sub(r'<script defer src=.*</script>', lambda _: script, page)
    assert "{{" not in page and "window.armSeriesExample=" in page
    Path(path).write_bytes(page.encode("utf8"))


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else ROOT / "ARM-Taxi-Drive-Preview.html")
