"""Search by show, then load either a physical release or an episode guide."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
import re
from statistics import median
import unicodedata
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

GITHUB = "https://api.github.com/repos/TheDiscDb/data"
RAW = "https://raw.githubusercontent.com/TheDiscDb/data"
TV = "https://api.tvmaze.com"
LIMIT = 300


def _read(url):
    request = Request(url, headers={"User-Agent": "ARM-Series-Guide/1.0 "
                                    "(https://github.com/automatic-ripping-machine/automatic-ripping-machine)",
                                    "Accept": "application/json"})
    with urlopen(request, timeout=8) as response:
        data = response.read(10_000_001)
    if len(data) > 10_000_000:
        raise ValueError("Catalog response too large")
    return json.loads(data)


@lru_cache(maxsize=12)
def _directory():
    revision = _read(GITHUB + "/commits/main")["sha"]
    folders = _read(f"{GITHUB}/contents/data/series?ref={revision}")
    return revision, [row for row in folders if row.get("type") == "dir"]


def _fold(value):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKD", value).casefold()))


def _path(rev, path):
    return RAW + "/" + rev + "/" + quote(path, safe="/")


@lru_cache(maxsize=80)
def _editions(rev, sha, folder):
    # Only paths from the series subtree are used. Never fetch a URL supplied by a client.
    tree = _read(f"{GITHUB}/git/trees/{sha}?recursive=1")
    if tree.get("truncated"):
        raise ValueError("Release catalog is incomplete")
    items = [x["path"] for x in tree["tree"] if x["type"] == "blob"]
    meta = _read(_path(rev, folder + "/metadata.json"))
    out = []
    for name in sorted(i for i in items if i.endswith("/release.json")):
        prefix = name.rsplit("/", 1)[0]
        discs = [i for i in items if i.startswith(prefix + "/")
                 and re.fullmatch(r"disc\d+\.json", i[len(prefix) + 1:], re.I)]
        if not discs or len(discs) > LIMIT:
            continue
        discs.sort(key=lambda s: int(re.search(r"(\d+)\.json$", s, re.I).group(1)))
        out.append(dict(provider="disc", title=meta["Title"], year=meta.get("Year"),
                        edition=prefix.replace("-", " ").title(), count=len(discs), folder=folder,
                        files=discs, rev=rev, release=name, url="https://thediscdb.com/series/" +
                        quote(str(meta.get("Slug", ""))) + "/releases/" + quote(prefix)))
    return out


def _physical(query):
    revision, folders = _directory()
    hits = [r for r in folders if all(word in _fold(r["name"]) for word in _fold(query).split())]
    hits.sort(key=lambda r: (not _fold(r["name"]).startswith(_fold(query)), len(r["name"])))

    def get(row):
        try:
            return _editions(revision, row["sha"], row["path"])
        except (OSError, ValueError, KeyError, TypeError):
            return []
    with ThreadPoolExecutor(4) as pool:
        return [option for options in pool.map(get, hits[:8]) for option in options]


def _shows(query):
    results = _read(TV + "/search/shows?q=" + quote(query, safe=""))
    out = []
    for row in results[:10]:
        show = row["show"]
        network = (show.get("network") or show.get("webChannel") or {}).get("name")
        out.append(dict(provider="tv", title=show["name"], year=(show.get("premiered") or "")[:4],
                        show=int(show["id"]), edition=network or show.get("language") or "Episode guide",
                        url="https://www.tvmaze.com/shows/" + str(int(show["id"]))))
    return out


def _wiki(**params):
    args = dict(action="query", format="json", formatversion=2, **params)
    return _read("https://en.wikipedia.org/w/api.php?" + urlencode(args))["query"]


def _wikipedia(query):
    """Surface reference articles and explicit set totals, never infer a track map."""
    terms = _fold(query)
    hits = _wiki(list="search", srsearch=f'intitle:"{terms}" television episodes', srlimit=10, srprop="")["search"]
    out = []
    for hit in hits:
        title = hit["title"]
        folded = _fold(title)
        if folded not in (terms, f"list of {terms} episodes") and not (
                folded.startswith(terms+" ") and folded.endswith(("tv series", "television series"))):
            continue
        out.append(dict(provider="reference", title=title, url="https://en.wikipedia.org/wiki/" +
                        quote(title.replace(" ", "_"), safe="()"), sets=[]))
    for article in out:
        if article["title"].lower().startswith("list of "):
            continue
        try:
            pages = _wiki(prop="extracts", explaintext=1, titles=article["title"])["pages"]
            extract = pages[0].get("extract", "")
            for episodes, discs in re.findall(r"\b(\d{1,4})\s+episodes\b[^.\n]{0,90}?\b(\d{1,3})[ -]discs?\b",
                                              extract, re.I):
                facts = dict(episodes=int(episodes), discs=int(discs))
                if facts not in article["sets"]:
                    article["sets"].append(facts)
        except (OSError, KeyError, IndexError, TypeError, ValueError):
            pass
        break
    return out[:4]


def search(query):
    query = str(query).strip()
    if not 2 <= len(query) <= 100 or not _fold(query):
        raise ValueError("Enter at least two letters or numbers.")
    rows, warnings = [], []
    with ThreadPoolExecutor(3) as pool:
        providers = (("TheDiscDb", _physical), ("TVmaze", _shows), ("Wikipedia", _wikipedia))
        futures = [(name, pool.submit(fn, query)) for name, fn in providers]
        for name, future in futures:
            try:
                rows.extend(future.result())
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                warnings.append(name + " is unavailable. You can enter your own disc order.")
    return rows, warnings


def seconds(value):
    parts = str(value).split(".")[0].split(":")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return 0
    h, m, s = map(int, parts)
    return h * 3600 + m * 60 + s


def disc(data):
    label = str(data.get("Name") or data.get("Slug") or "Disc " + str(data["Index"]))
    sn = re.search(r"(?:season|series|\bs)\s*[-_. ]?(\d+)", label, re.I)
    dn = re.search(r"(?:disc|disk|dvd|bd|\bd)\s*[-_. ]?(\d+)", label, re.I)
    tracks = []
    for t in data["Titles"]:
        item = t.get("Item") or {}
        season = str(item.get("Season") or "")
        episode = str(item.get("Episode") or "").strip()
        is_episode = str(item.get("Type", "")).casefold() == "episode"
        ep = re.fullmatch(r"(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?", episode)
        start = int(ep[1]) if is_episode and ep else 0
        end = int(ep[2] or start) if start else 0
        if end < start or end - start > 99:
            start = end = 0
        kind = "episode" if start else ("extra" if item.get("Type") == "Extra" else "unknown")
        tracks.append(dict(index=int(t["Index"]), src=str(t.get("SourceFile") or "").strip().lower(),
                           size=int(t.get("Size") or 0), sec=seconds(t.get("Duration")),
                           s=int(season) if season.isdigit() else None, a=start, b=end, kind=kind,
                           title=str(item.get("Title") or "")[:150]))
    seasons = {t["s"] for t in tracks if t["a"] and t["s"] is not None}
    if not sn and len(seasons) != 1:
        raise ValueError(f"Season unclear for {label}. Use disc order instead.")
    s = int(sn[1]) if sn else next(iter(seasons))
    for t in tracks:
        if t["s"] is None:
            t["s"] = s
    return dict(s=s, d=int(dn[1]) if dn else int(data["Index"]), name=label,
                tracks=tracks, format=str(data.get("Format") or ""), first=min(
                    (t["a"] for t in tracks if t["a"]), default=1))


def load(option):
    basic = {k: option[k] for k in ("title", "year", "edition", "provider", "url")}
    if option["provider"] == "tv":
        eps = _read(TV + "/shows/" + str(int(option["show"])) + "/episodes")
        seasons = {}
        for ep in eps:
            if ep.get("number") and ep.get("season") is not None:
                seasons.setdefault(str(ep["season"]), {})[str(ep["number"])] = str(ep.get("name") or "")
        lengths = [e["runtime"] for e in eps if e.get("number") and e.get("runtime")]
        return dict(basic, guide=seasons, runtime=round(median(lengths)*60) if lengths else None)

    def read(relative):
        return _read(_path(option["rev"], option["folder"] + "/" + relative))
    release = read(option["release"])
    basic["edition"] = " · ".join(str(x) for x in (
        release.get("Title") or option["edition"], release.get("Year"), release.get("Locale"),
        ("UPC " + str(release["Upc"])) if release.get("Upc") else None) if x)
    with ThreadPoolExecutor(5) as pool:
        discs = [disc(d) for d in pool.map(read, option["files"])]
    if not discs or len({(d["s"], d["d"]) for d in discs}) != len(discs):
        raise ValueError("Disc numbering is incomplete. Select the episode guide or use disc order.")
    return dict(basic, discs=discs)
