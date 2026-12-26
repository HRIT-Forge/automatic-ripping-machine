"""One durable assignment per disc. Database locks are never held while ripping or copying."""
from contextlib import contextmanager, closing
import json
from pathlib import Path
import secrets
import sqlite3
import time

from . import batch, planning as plan, tray


class ReplacementRequested(Exception):
    """The waiting worker must eject this rejected disc without processing it."""


def pick(state, number):
    identity = plan.integer(number)
    for disc in state["discs"]:
        if disc["id"] == identity:
            return disc
    raise ValueError("Disc no longer available. Refresh Series.")


def advance_loading(state, disc):
    """Only an identified job in the prompted drive releases the next tray."""
    run = state.get("loading")
    if run and run["queue"][0] == disc["id"]:
        run["queue"].pop(0)
        run["tray"] = None
        if run.get("follow"):
            following = plan.next_capture(state)
            if following and following["state"] == "insert":
                run["queue"] = [following["id"]]
        if not run["queue"]:
            state.pop("loading")


class Store:
    def __init__(self, dbfile):
        self.path = Path(dbfile).with_name("arm-series.sqlite3")

    @contextmanager
    def _db(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            if write:
                db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS batch (id TEXT PRIMARY KEY, active INTEGER, data TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS catalog (id TEXT PRIMARY KEY, expires REAL, data TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS excluded_bays (path TEXT PRIMARY KEY)")
            yield db

    def cache(self, item):
        key = secrets.token_hex(16)
        with self._db(True) as db:
            db.execute("DELETE FROM catalog WHERE expires < ?", (time.time(),))
            db.execute("INSERT INTO catalog VALUES (?,?,?)", (key, time.time()+86400, json.dumps(item)))
        return key

    def cached(self, key):
        with self._db() as db:
            row = db.execute("SELECT data FROM catalog WHERE id=? AND expires>?", (key, time.time())).fetchone()
            if not row:
                raise ValueError("Search expired. Please choose the edition again.")
            return json.loads(row[0])

    def _save(self, db, state):
        db.execute("UPDATE batch SET data=?, active=? WHERE id=?",
                   (json.dumps(state), int(state["active"]), state["id"]))

    @contextmanager
    def update(self, key, reopen=False):
        with self._db(True) as db:
            row = db.execute("SELECT data FROM batch WHERE id=?", (key,)).fetchone()
            if not row:
                raise ValueError("Unknown series session.")
            state = json.loads(row[0])
            if reopen and not state["active"]:
                if db.execute("SELECT 1 FROM batch WHERE active AND id!=?", (key,)).fetchone():
                    raise ValueError("Pause the other series before recovering this disc.")
                state["active"] = True
            yield state
            self._save(db, state)

    def excluded_bays(self):
        with self._db() as db:
            return {row[0] for row in db.execute("SELECT path FROM excluded_bays")}

    def start(self, state, choices=None):
        with self._db(True) as db:
            if db.execute("SELECT 1 FROM batch WHERE active").fetchone():
                raise ValueError("Pause the active session first.")
            # Only save explicit choices. Busy or incompatible bays retain their defaults.
            if choices is not None:
                if any(choices.get(path) is not True for path in state["drives"]):
                    raise ValueError("Check the selected Series drives.")
                for path, enabled in choices.items():
                    if enabled:
                        db.execute("DELETE FROM excluded_bays WHERE path=?", (path,))
                    else:
                        db.execute("INSERT OR IGNORE INTO excluded_bays VALUES (?)", (path,))
            state["id"] = secrets.token_hex(12)
            db.execute("INSERT INTO batch VALUES (?,1,?)", (state["id"], json.dumps(state)))
        return state

    def view(self, key=None):
        with self._db() as db:
            rows = db.execute("SELECT data FROM batch ORDER BY active DESC,rowid DESC")
            history, current = [], None
            for data, in rows:
                state = json.loads(data)
                done = sum(d["state"] == "verified" for d in state["discs"])
                history.append(dict(id=state["id"], title=state["title"], year=state["year"], active=state["active"],
                                    done=done, total=len(state["discs"])))
                if (not key and current is None) or state["id"] == key:
                    current = state
            return current, history

    def pause(self, key, active, available):
        with self._db(True) as db:
            row = db.execute("SELECT data FROM batch WHERE id=?", (key,)).fetchone()
            if not row:
                raise ValueError("Session not found.")
            state = json.loads(row[0])
            if any(d["state"] in plan.BUSY for d in state["discs"]):
                raise ValueError("Let the active jobs finish before changing sessions.")
            if active:
                if db.execute("SELECT 1 FROM batch WHERE active AND id!=?", (key,)).fetchone():
                    raise ValueError("Pause the other session first.")
                if not set(state["drives"]).difference(state.get("disabled_drives", [])) <= set(available):
                    raise ValueError("One or more selected drives are unavailable.")
            state["active"] = active
            state.pop("loading", None)
            plan.assign(state)
            self._save(db, state)

    def label_discs(self, key, edits):
        """User labels belong to the box position, independent of the media fingerprint."""
        with self.update(key) as state:
            if not isinstance(edits, list) or not edits or len(edits) > len(state["discs"]):
                raise ValueError("Check the disc labels.")
            for edit in edits:
                disc = pick(state, edit["disc"])
                # A scan can claim the slot while the label dialog is open.
                # Check the position and previous text, independent of the job.
                if (disc.get("user_label", "") != edit["previous"]
                        or disc["d"] != edit["d"] or disc["s"] != edit["s"]):
                    raise ValueError("A disc or label changed. Reopen the labels and try again.")
                label = edit["label"]
                if not isinstance(label, str) or len(label) > 120 or any(ord(c) < 32 for c in label):
                    raise ValueError("Use a single line of up to 120 characters.")
                disc["user_label"] = label.strip()
                if disc.get("repair"):
                    disc["repair"]["original"]["user_label"] = label.strip()

    def resize(self, key, previous, total):
        total = plan.integer(total, 1, 300)
        with self.update(key) as state:
            discs = state["discs"]
            if (state.get("title_review") != "capture" or len(discs) != previous
                    or any(d.get("draft") or d.get("saved_names") or d["state"] in
                           ("publishing", "verified", "partial") for d in discs)):
                raise ValueError("Disc count changed or naming has started. Refresh Series.")
            tail = discs[total:]
            if any(d["state"] not in ("queued", "insert") or d["job"] is not None or any(
                    d.get(k) for k in ("user_label", "label", "raw", "attempts", "files")) for d in tail):
                raise ValueError("Only unused, unlabeled positions at the end can be removed.")
            if any(d["id"] in (state.get("loading") or {}).get("queue", []) for d in tail):
                state.pop("loading")
            identity = state.get("next_id", max(d["id"] for d in discs)+1)
            del discs[total:]
            while len(discs) < total:
                discs.append(plan.empty_capture(plan.integer(identity), len(discs)+1))
                identity += 1
            state.update(total=total, next_id=identity)
            plan.assign(state)

    def duplicate_decision(self, key, drive, job, allow):
        with self.update(key) as state:
            hold = state.get("duplicates", {}).get(drive)
            if not hold or hold["job"] != job:
                raise ValueError("The disc changed. Refresh Series.")
            if allow:
                hold["until"] = time.time()+300
            else:
                del state["duplicates"][drive]

    @staticmethod
    def _release(state, disc):
        state.setdefault("cancelled", []).append(dict(disc))
        fresh = plan.empty_capture(disc["id"], disc["d"])
        disc.clear()
        disc.update(fresh)
        if disc["id"] in (state.get("loading") or {}).get("queue", []):
            state.pop("loading")
        plan.assign(state)

    def cancel(self, token, stop, alive, release=False):
        with self.owned(token, {"checking", "confirming", "selecting", "ripping", "verifying",
                                "blocked", "cancelling"}) as (state, disc):
            if not disc.get("capture") or disc.get("repair") or disc.get("saved_names"):
                raise ValueError("Only a capture job can be cancelled here.")
            owner = disc.get("owner")
            if release != (disc["state"] == "blocked"):
                raise ValueError("Job status changed. Refresh Series.")
            if release:
                if disc.get("before_add"):
                    raise ValueError("Restore the original capture instead.")
                if alive(owner):
                    raise ValueError("Wait for the worker to exit before releasing this position.")
                self._release(state, disc)
                return
            if alive(owner):
                stop(disc)
            disc.update(state="cancelling", reason="Stopping this job. RAW files are preserved.")
            if disc["id"] in (state.get("loading") or {}).get("queue", []):
                state.pop("loading")

    def settle(self, key, alive):
        with self.update(key) as state:
            for disc in state["discs"]:
                if disc["state"] == "cancelling" and not alive(disc.get("owner")):
                    copying = disc.get("raw") and disc.get("files") and not disc.get("awaiting_selection")
                    if disc.get("attempts") or copying:
                        disc.update(state="blocked", reason="Cancelled. Check RAW, retry or release this position.")
                        disc.pop("owner", None)
                    else:
                        self._release(state, disc)

    def reorder(self, key, request):
        """Move a record in box order. Its immutable id still owns the job and RAW files."""
        with self.update(key) as state:
            discs = state["discs"]
            if (state.get("title_review") != "capture" or state.get("loading")
                    or any(d["state"] in plan.BUSY or d.get("repair") or d.get("draft")
                           or d.get("saved_names") or d["state"] in ("verified", "partial")
                           or (d["state"] == "insert" and d.get("attempts")) for d in discs)):
                raise ValueError("Stop guiding and finish active jobs before reordering unfinalized discs.")
            if request["order"] != [[d["id"], d["job"]] for d in discs]:
                raise ValueError("The disc order changed. Reopen the list.")
            source = pick(state, request["disc"])
            target = plan.integer(request["position"], 1, len(discs))
            discs.remove(source)
            discs.insert(target-1, source)
            for i, d in enumerate(discs, 1):
                d.update(d=i, name=f"Disc {i}")
            plan.assign(state)

    def change_bay(self, key, request, inventory):
        """Change pending assignments only. Never move hardware or disturb a running job."""
        with self.update(key) as state:
            path, action = request["drive"], request["action"]
            disabled = state.setdefault("disabled_drives", [])
            if (path not in state["drives"] or state.get("title_review") != "capture"
                    or request.get("run") != (state.get("loading") or {}).get("run")):
                raise ValueError("The loading plan changed. Refresh and try again.")
            live = {d["path"]: d for d in inventory()}
            occupied = {d["drive"] for d in state["discs"] if d["state"] in plan.BUSY | {"blocked"}}
            pending = {d["drive"]: d for d in state["discs"] if d["state"] == "insert"}
            disc = pending.get(path)
            if (disc or {}).get("id") != request.get("disc") or path in occupied:
                raise ValueError("This bay changed or has a job. Check its current status.")
            if disc and disc.get("attempts"):
                raise ValueError("Use the retry controls to change a recovery bay.")
            if action == "enable":
                if path not in disabled or path not in live or live[path]["busy"]:
                    raise ValueError("This bay is unavailable.")
                disabled.remove(path)
            elif action == "disable":
                if path in disabled or len(disabled)+1 >= len(state["drives"]):
                    raise ValueError("Keep at least one bay enabled.")
                disabled.append(path)
                if disc:
                    disc.update(state="queued", drive=None)
            elif action == "move" and disc:
                target = request["target"]
                other = pending.get(target)
                if (target == path or target not in state["drives"] or target in disabled or target in occupied
                        or target not in live or live[target]["busy"] or not plan.compatible(state, disc, target)
                        or (other or {}).get("id") != request.get("other")
                        or (plan.disc_media(disc, state["media"]) == "bd" and not live[target]["bd"])):
                    raise ValueError("Choose an available compatible bay.")
                if other:
                    raise ValueError("This bay is waiting for a retry.")
                state["free_bays"] = [target] + [p for p in state.get("free_bays", []) if p != target]
            else:
                raise ValueError("Select a pending disc or an available bay.")
            state.pop("loading", None)
            plan.assign(state)

    def open_next(self, key, request, inventory):
        """An explicit POST opens one tray. Reading the dashboard never moves hardware."""
        with self.update(key) as state:
            if not state["active"]:
                raise ValueError("Resume this session first.")
            run = state.get("loading")
            ordered = sorted(state["discs"], key=lambda d: bool(d.get("deferred")))
            if request.get("switch"):
                if request.get("run") != (run["run"] if run else None):
                    raise ValueError("The loading guide changed. Refresh the drive list.")
                requested = pick(state, request.get("disc"))
                queue = [requested["id"]] + [d["id"] for d in ordered
                                             if d["state"] == "insert" and d is not requested]
                run = state["loading"] = dict(run=secrets.token_hex(12), queue=queue, tray=None)
            elif not run:
                if request.get("run"):
                    raise ValueError("This loading guide has ended.")
                queue = [d["id"] for d in ordered if d["state"] == "insert"]
                if not queue:
                    raise ValueError("No drives are waiting for a disc.")
                run = state["loading"] = dict(run=secrets.token_hex(12), queue=queue, tray=None)
            elif request.get("run") != run["run"] or run["tray"]:
                raise ValueError("Another tray is already being guided. Refresh the drive list.")
            disc = pick(state, run["queue"][0])
            if (disc["state"] != "insert" or request.get("disc") != disc["id"] or
                    request.get("s") != disc["s"] or request.get("d") != disc["d"] or
                    request.get("attempt") != len(disc.get("attempts", []))):
                raise ValueError("The disc request changed. Refresh the drive list.")
            # Never use a browser-supplied device path. Recheck busy and media
            # status against ARM at the moment of the physical operation.
            path = disc["drive"]
            drives = [row for row in inventory() if row["path"] == path]
            if (path not in state["drives"] or len(drives) != 1 or drives[0]["busy"]
                    or (plan.disc_media(disc, state.get("media")) == "bd" and not drives[0]["bd"])):
                raise ValueError("The requested drive is no longer available.")
            if disc.get("capture"):
                run["queue"] = [disc["id"]]
                run["follow"] = not disc.get("attempts")
            run["tray"] = tray.open_empty(path)

    def stop_loading(self, key, run_id):
        with self.update(key) as state:
            if not state.get("loading") or state["loading"]["run"] != run_id:
                raise ValueError("The loading guide changed. Refresh the drive list.")
            state.pop("loading")

    def recover(self, is_alive):
        """Recover abandoned workers at startup without disturbing an independent live rip."""
        if not self.path.is_file():
            return
        with self._db(True) as db:
            for data, in db.execute("SELECT data FROM batch").fetchall():
                state = json.loads(data)
                # A tray prompt from a previous process cannot attest to current hardware state.
                changed = bool(state.get("loading") and state.get("title_review") == "capture"
                               and not any(d["state"] in plan.BUSY for d in state["discs"]))
                for disc in state["discs"]:
                    if disc["state"] not in plan.BUSY or is_alive(disc.get("owner")):
                        continue
                    if disc["state"] == "publishing":
                        disc.update(state="review", reason="Saving was interrupted. Review and retry the same names.")
                    else:
                        disc.update(state="blocked", reason="Worker stopped. Check the disc and any RAW files first.")
                    disc.pop("owner", None)
                    changed = True
                if state.get("title_review") == "capture" and "free_bays" not in state:
                    changed = True
                if changed:
                    state.pop("loading", None)
                    plan.assign(state)
                    self._save(db, state)

    def claim(self, drive, job, label, owner=None):
        if not self.path.is_file():
            return None
        with self._db(True) as db:
            row = db.execute("SELECT data FROM batch WHERE active").fetchone()
            if not row:
                return None
            state = json.loads(row[0])
            if drive not in state["drives"]:
                return None
            disc = next((d for d in state["discs"] if d["state"] == "insert" and d["drive"] == drive), None)
            if state.get("title_review") == "capture" and not (disc and disc.get("attempts")):
                plan.assign(state)
                disc = plan.next_capture(state)
                if drive not in state["free_bays"] or (disc and not plan.compatible(state, disc, drive)):
                    raise ValueError("No fresh disc requested in this bay. Check Series.")
                # A tray can close again after eject. Never advance box order on a repeated volume.
                volume = (label or "").strip().casefold()
                holds = state.setdefault("duplicates", {})
                previous = holds.pop(drive, {})
                match = next((d for d in state["discs"] if d["job"] is not None
                              and d["label"].strip().casefold() == volume), None)
                permitted = (previous.get("volume") == volume and previous.get("until", 0) > time.time())
                if match and (not disc or not permitted):
                    holds[drive] = dict(job=job, volume=volume, label=label or "Unlabeled disc",
                                        original=match["id"])
                    self._save(db, state)
                    return "duplicate"
                if not disc:
                    raise ValueError("No fresh disc requested in this bay. Check Series.")
                if drive != disc["drive"] and (state.get("loading") or {}).get("follow"):
                    # Manual insertion elsewhere ends the guide without moving any tray.
                    state.pop("loading")
                disc["drive"] = drive
            if not disc:
                raise ValueError("No disc requested in this series drive. Check the Series screen.")
            loading = state.get("loading")
            if loading and not disc.get("capture") and disc["id"] != loading["queue"][0]:
                # A disc in another drive must never satisfy the open tray.
                disc["out_of_turn"] = True
                if disc["id"] in loading["queue"]:
                    loading["queue"].remove(disc["id"])
            disc.pop("deferred", None)
            disc.update(state="checking", job=job, label=label or "", evidence="", reason="", probe="", raw="",
                        owner=owner)
            if disc.get("capture"):
                plan.assign(state)
            self._save(db, state)
            return state["id"], disc["id"], job

    @contextmanager
    def owned(self, token, states, reopen=False):
        key, number, job = token
        with self.update(key, reopen) as state:
            disc = pick(state, number)
            if disc["job"] != job or disc["state"] not in states:
                raise ValueError("Stale drive assignment. Refresh Series.")
            yield state, disc

    def blocked(self, token, reason):
        with self.owned(token, plan.BUSY) as (state, disc):
            if disc["state"] == "cancelling":
                return False
            if state.get("loading") and state["loading"]["queue"][0] == disc["id"]:
                state.pop("loading")
            disc.update(state="blocked", reason=str(reason)[:750])
            return True

    @staticmethod
    def _retry_attempt(state, disc, mode):
        pending = disc["state"] == "insert"
        if not state["active"]:
            raise ValueError("Resume the session before retrying.")
        if mode not in {"all", "missing"}:
            raise ValueError("Choose a full or missing-title retry.")
        if pending and (disc.get("job") is not None or not disc.get("attempts")):
            raise ValueError("No pending retry is available for this disc.")
        previous = disc["attempts"][-1] if pending else {
            k: disc.get(k) for k in ("job", "raw", "label", "probe", "reason", "files", "drive")}
        if not pending:
            previous["selection_confirmed"] = disc.get("selection_confirmed", False)
            previous["awaiting_selection"] = disc.get("awaiting_selection", False)
            previous["excluded_indices"] = [f["index"] for f in disc.get("skipped_titles", [])
                                            if f.get("manual_skip")]
        if mode == "missing" and not previous.get("files"):
            raise ValueError("No saved scan is available for a missing-title retry.")
        return previous

    def restore_capture(self, token):
        with self.owned(token, {"insert", "blocked"}) as (state, disc):
            if not disc.get("before_add"):
                raise ValueError("No pending additional titles.")
            if (state.get("loading") or {}).get("queue") == [disc["id"]]:
                state.pop("loading")
            original = disc["before_add"]
            original["user_label"] = disc.get("user_label", "")
            disc.clear()
            disc.update(original)
            plan.assign(state)

    def retry(self, key, number, job, inventory, mode="all", drive=None, indices=None):
        adding = mode == "additional"
        states = {"review"} if adding else {"partial"} if mode == "gaps" else {"blocked", "insert"}
        with self.owned((key, number, job), states, reopen=mode == "gaps") as (state, disc):
            if disc.get("before_add"):
                raise ValueError("Restore the original capture before retrying.")
            if adding:
                skipped = disc.get("skipped_titles", [])
                if (not disc.get("capture") or disc.get("incomplete") or disc.get("repair")
                        or disc.get("draft") or disc.get("saved_names") or state.get("loading")
                        or not isinstance(indices, list) or not indices or any(type(i) is not int for i in indices)
                        or not set(indices) <= {f["index"] for f in skipped if f.get("manual_skip")}):
                    raise ValueError("Stop guiding and choose skipped titles before preparing names.")
                disc["before_add"] = json.loads(json.dumps(disc))
                mode = "all"
            if mode == "gaps":
                if state.get("loading"):
                    raise ValueError("Finish guided loading before recovering this disc.")
                gaps = [f["index"] for f in disc["files"] if f.get("skip") and
                        (f.get("check_error") or f.get("missing_episode")) and not f.get("play_all_candidate")]
                if not gaps:
                    raise ValueError("No missing titles were recorded for this disc.")
                disc["repair"] = dict(indices=gaps, original={k: v for k, v in disc.items() if k != "attempts"})
            if disc.get("repair"):
                mode = "all"  # Always match the original gaps, even after an interrupted repair.
            previous = self._retry_attempt(state, disc, mode)
            path = disc["drive"] if drive is None else drive
            drives = [row for row in inventory() if row["path"] == path]
            if (path not in state["drives"] or path in state.get("disabled_drives", [])
                    or len(drives) != 1 or drives[0]["busy"] or not plan.compatible(state, disc, path)
                    or (plan.disc_media(disc, state.get("media")) == "bd" and not drives[0]["bd"])
                    or any(other is not disc and other["drive"] == path
                           and other["state"] in plan.BUSY | {"blocked"} for other in state["discs"])):
                raise ValueError("The selected bay is unavailable or cannot read this disc. Choose another bay.")
            # This explicit retry may eject the failed disc, but never a live job.
            # A failed hardware operation leaves the blocked attempt intact.
            if disc.get("capture") and any(d is not disc and d["state"] == "insert" and d["drive"] == path
                                           and d.get("attempts") for d in state["discs"]):
                raise ValueError("That bay is reserved for another retry.")
            opened = (tray.eject_rejected(path) if not adding and path == disc["drive"] and disc["state"] != "partial"
                      else tray.open_empty(path))
            for other in state["discs"]:
                if other is not disc and other["drive"] == path and other["state"] == "insert":
                    other.update(state="queued", drive=None)
            disc["retry_source"] = (dict(raw=previous["raw"], files=previous["files"], label=previous.get("label"),
                                         selection_confirmed=previous.get("selection_confirmed", False),
                                         excluded_indices=previous.get("excluded_indices", []))
                                    if mode == "missing" and not previous.get("awaiting_selection") else None)
            if adding:
                extra = [f for f in skipped if f["index"] in indices]
                disc["retry_source"] = dict(additional=True, selection_confirmed=True,
                                            original_indices=[f["index"] for f in previous["files"]],
                                            raw=previous["raw"], label=previous["label"],
                                            files=previous["files"]+extra,
                                            excluded_indices=[f["index"] for f in skipped if f["index"] not in indices])
            if adding or disc["state"] in {"blocked", "partial"}:
                disc.setdefault("attempts", []).append(previous)
            disc.pop("approved_next", None)
            disc.pop("timeout_used", None)
            disc.pop("writing_index", None)
            disc.update(drive=path, state="insert", selection_confirmed=False, awaiting_selection=False,
                        reason="Insert the requested disc in the open bay and close the tray.",
                        label="", evidence="", files=[], job=None, raw="", probe="", owner=None,
                        source="", needs_confirmation=False, skipped_titles=[], incomplete=False, selected_titles=None)
            state["loading"] = dict(run=secrets.token_hex(12), queue=[disc["id"]], tray=opened)
            if disc.get("capture"):
                plan.assign(state)

    def cancel_repair(self, token):
        with self.owned(token, {"insert", "blocked", "review"}) as (state, disc):
            if not disc.get("repair") or disc.get("saved_names"):
                raise ValueError("This repair cannot be cancelled.")
            if (state.get("loading") or {}).get("queue") == [disc["id"]]:
                state.pop("loading")
            attempts = disc["attempts"]
            if disc.get("raw"):
                attempts.append({k: disc.get(k) for k in ("job", "raw", "label", "files", "reason", "drive")})
            original = disc["repair"]["original"]
            disc.clear()
            disc.update(original, attempts=attempts)
            plan.assign(state)

    def approve_scans(self, key, requests):
        # A stale job invalidates the entire batch before any drive starts.
        with self.update(key) as state:
            if (not state["active"] or state.get("title_review") != "batch" or
                    not isinstance(requests, list) or not requests or not all(isinstance(r, dict) for r in requests)):
                raise ValueError("No active scan review.")
            discs = [pick(state, r["disc"]) for r in requests]
            for disc, request in zip(discs, requests):
                if (disc["state"] != "selecting" or disc["job"] != request["job"] or disc.get("selected_titles")
                        or disc.get("repair") or disc.get("needs_confirmation")):
                    raise ValueError("A disc changed. Refresh and review the scans again.")
                episodes = plan.approve_scan(state, disc, request["choices"])
                self.check_overlap(state, disc, episodes)

    def select_titles(self, token, indices):
        with self.owned(token, {"selecting"}) as (_, disc):
            available = {f["index"] for f in disc["files"]}
            if (not isinstance(indices, list) or not indices or disc.get("selected_titles") is not None
                    or any(type(i) is not int or i not in available for i in indices)
                    or len(set(indices)) != len(indices)):
                raise ValueError("Choose at least one scanned title. Refresh if the selection changed.")
            disc["selected_titles"] = indices

    def selection_pending(self, token):
        key, number, job = token
        with self._db() as db:
            row = db.execute("SELECT data FROM batch WHERE id=?", (key,)).fetchone()
            disc = pick(json.loads(row[0]), number) if row else {}
            if disc.get("job") != job or disc.get("state") != "selecting":
                raise ValueError("Title selection is no longer active.")
            return not disc.get("selected_titles")

    def begin_load(self, token):
        with self.owned(token, {"checking"}) as (state, disc):
            if disc.get("capture"):
                disc.update(needs_confirmation=False, source="order", evidence="Disc position in this set")
            else:
                disc.update(batch.check_slot(state["title"], disc, [disc["label"]]))
            if disc.pop("out_of_turn", False):
                disc.update(needs_confirmation=True, source="prompt",
                            evidence="A different tray was requested. Check the disc in this drive.")
            if disc["needs_confirmation"]:
                disc["state"] = "confirming"
            else:
                advance_loading(state, disc)
            return disc["needs_confirmation"]

    def load_pending(self, token):
        key, number, job = token
        with self._db() as db:
            row = db.execute("SELECT data FROM batch WHERE id=? AND active", (key,)).fetchone()
        if not row:
            raise ValueError("Series session is no longer active.")
        disc = pick(json.loads(row[0]), number)
        if disc["job"] == job and disc["state"] == "replacing":
            raise ReplacementRequested()
        if disc["job"] != job or disc["state"] not in {"checking", "confirming"}:
            raise ValueError("Stale disc request.")
        return disc["state"] == "confirming"

    def request_replacement(self, key, request):
        token = key, request["disc"], request["job"]
        with self.owned(token, {"confirming"}) as (state, disc):
            if not state["active"] or any(disc[k] != request[k] for k in ("drive", "s", "d")):
                raise ValueError("The requested disc changed. Refresh the drive list.")
            disc.update(state="replacing", reason="Ejecting rejected disc. Replace it in the same bay.")

    def eject_replacement(self, token):
        """Acknowledge cancellation before allowing another job to claim this bay."""
        with self.owned(token, {"replacing"}) as (state, disc):
            tray.eject_rejected(disc["drive"])
            disc.setdefault("attempts", []).append(
                {k: disc.get(k) for k in ("job", "raw", "label", "probe", "reason")})
            disc.update(state="insert", reason="Insert the replacement disc in this bay.", label="", evidence="",
                        files=[], job=None, raw="", probe="", source="", needs_confirmation=False, owner=None,
                        skipped_titles=[])

    def confirm_load(self, key, request):
        """Reject delayed replies from an old job or superseded bay prompt."""
        token = key, request["disc"], request["job"]
        with self.owned(token, {"confirming"}) as (state, disc):
            if not state["active"] or any(disc[k] != request[k] for k in ("drive", "s", "d")):
                raise ValueError("The requested disc changed. Refresh the drive list.")
            if disc.get("capture") and request["position"] != f'Season 1, Disc {disc["d"]}':
                raise ValueError("Confirm the requested position or replace the disc.")
            batch.confirm_position(state, disc, request["position"])
            advance_loading(state, disc)

    def prepare_names(self, key, assignments):
        """Validate every pending disc together. Keep drafts for interrupted publication."""
        with self.update(key) as state:
            self.require_captured(state)
            pending = [d for d in state["discs"] if d["state"] == "review"]
            if not isinstance(assignments, list) or not pending or len(assignments) != len(pending):
                raise ValueError("The list of captured discs changed. Refresh the series.")
            used, previews = set(), []
            for disc, item in zip(pending, assignments):
                if (not isinstance(item, dict) or item["disc"] != disc["id"] or item["job"] != disc["job"]
                        or disc.get("repair")):
                    raise ValueError("The captured disc changed. Refresh the series.")
                files = plan.edit(state, disc, item["changes"])
                names, episodes = plan.naming(state, disc, files)
                if episodes & used:
                    raise ValueError("Two discs use the same episode number.")
                self.check_overlap(state, disc, episodes)
                for f, name in zip(files, names):
                    locked = disc.get("saved_names", {}).get(f["name"])
                    if locked and name != locked:
                        raise ValueError(f"Retry the previous filename {locked}.")
                used.update(episodes)
                disc["draft"] = item["changes"]
                previews.append(names)
            return previews

    @staticmethod
    def require_captured(state):
        if state.get("title_review") != "capture" or not all(
                d["state"] in {"review", "verified", "partial"} for d in state["discs"]):
            raise ValueError("Finish ripping every disc before naming the series.")

    def reserve_outputs(self, token, changes=None, owner=None):
        valid = {"review"} if changes is not None else {"verifying"}
        with self.owned(token, valid) as (state, disc):
            if disc.get("needs_confirmation"):
                raise ValueError("Confirm the disc in this bay before saving.")
            if disc.get("capture") and not disc.get("repair"):
                self.require_captured(state)
                if not changes or changes != disc.get("draft"):
                    raise ValueError("Review the series filenames together before saving.")
            files = plan.edit(state, disc, changes) if changes is not None else disc["files"]
            names, episodes = plan.naming(state, disc, files)
            for f, name in zip(files, names):
                locked = disc.get("saved_names", {}).get(f["name"])
                if locked and name != locked:
                    raise ValueError(f"Previous save may have created {locked}. Retry with the same name.")
            if disc.get("repair"):
                allowed = set(disc["repair"]["indices"])
                if any(f["index"] not in allowed or (not disc.get("capture") and not disc["s"] <= f["s"] <= disc.get("through", disc["s"]))
                       or (not f.get("skip") and not f["a"])
                       for f in files):
                    raise ValueError("Only missing tracks from this season can be recovered.")
            self.check_overlap(state, disc, episodes)
            for f, target in zip(files, names):
                f["target"] = target
            disc.update(files=files, state="publishing", owner=owner)
            return state, disc

    @staticmethod
    def check_overlap(state, disc, episodes):
        for other in state["discs"]:
            if other.get("repair"):
                _, protected = plan.naming(state, other, other["repair"]["original"]["files"])
                if episodes & protected:
                    raise ValueError("Episode already saved. Choose an unassigned episode number.")
            if (other is not disc and other.get("approved_next")
                    and other["state"] in {"selecting", "ripping", "verifying"}):
                selected = other.get("selected_titles")
                if any((f["s"], f["a"]) in episodes for f in other["files"]
                       if selected is None or f["index"] in selected):
                    raise ValueError("Episode numbers overlap with an approved scan.")
            if other is not disc and other["state"] in {"verified", "partial", "publishing"}:
                _, already = plan.naming(state, other, other["files"])
                if episodes & already:
                    raise ValueError("Episode numbers overlap with another disc in this session.")

    def finish(self, token, stamps=None):
        with self.owned(token, {"publishing"}) as (state, disc):
            if stamps:
                for row in disc["files"]:
                    if not row.get("skip"):
                        row["output_stamp"] = stamps[row["target"]]
            repair = disc.pop("repair", None)
            if repair:
                recovered = {f["index"]: f for f in disc["files"] if not f.get("skip")}
                disc["files"] = [recovered.get(f["index"], f) for f in repair["original"]["files"]]
                disc["incomplete"] = bool(set(repair["indices"]) - recovered.keys())
                disc["skipped_titles"] = repair["original"].get("skipped_titles", [])
            disc.pop("draft", None)
            disc.pop("saved_names", None)
            disc.pop("owner", None)
            disc.update(state="partial" if disc.get("incomplete") else "verified", reason="")
            plan.assign(state)
