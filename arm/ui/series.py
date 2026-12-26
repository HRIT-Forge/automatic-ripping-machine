"""Authenticated, CSRF-protected Series workspace."""
import logging
import os
import re

from flask import Blueprint, Response, jsonify, render_template, request
from flask_login import login_required

import arm.config.config as cfg
from arm.models.job import Job
from arm.models.system_drives import SystemDrives
from arm.series_guide import advisor, catalog, dev_profile, planning, progress, recovery, rename, report, review, worker
from arm.series_guide.store import Store, pick
from arm.ui import db

route_series = Blueprint("series", __name__)


def inventory():
    drives = []
    for drive in SystemDrives.query.order_by(SystemDrives.mount).all():
        if not drive.mount or drive.stale or drive.drive_mode != "auto":
            continue
        current = drive.job_current
        busy = bool(current and current.status not in ("fail", "success"))
        drives.append(dict(path=drive.mount, name=drive.name or drive.model or drive.mount,
                           busy=busy, bd=bool(drive.read_bd)))
    return drives


def preview_busy():
    db.session.expire_all()
    return any(d.job_current and not d.job_current.finished for d in SystemDrives.query.all())


def snapshot(store, key=None):
    current, history = store.view(key)
    if current and any(d["state"] == "cancelling" for d in current["discs"]):
        store.settle(current["id"], worker.is_alive)
        current, history = store.view(key)
    _recorded_sizes(current)
    _volume_positions(current)
    progress.annotate(current, cfg.arm_config["RAW_PATH"])
    drives = inventory()
    excluded = store.excluded_bays()
    for drive in drives:
        drive["excluded"] = drive["path"] in excluded
    _, saved = dev_profile.profile()
    attached = {d["path"] for d in drives}
    drives.extend(dict(path=path, name=d["name"], busy=True, offline=True, bd=d["bd"])
                  for path, d in saved.items() if path not in attached)
    return dict(current=current, history=history, drives=drives, ai=ai_available(),
                development=os.getenv("ARM_GUIDED_DEV") == "1",
                minimum=int(cfg.arm_config["MINLENGTH"]),
                root=cfg.arm_config["COMPLETED_PATH"].rstrip("/") + "/tv/")


def _volume_positions(current):
    """Display-only hints for box order. Never change a disc's assignment."""
    if not current or current.get("title_review") != "capture":
        return
    for disc in current["discs"]:
        if disc.get("user_label"):
            continue
        label = disc.get("label") or (disc.get("attempts") or [{}])[-1].get("label")
        if not label:
            continue
        numbers = planning.label_numbers(label)
        if len(numbers["s"]) == len(numbers["d"]) == 1 and numbers["d"][0]:
            disc["volume_position"] = f'Season {numbers["s"][0]} · Disc {numbers["d"][0]}'


def _recorded_sizes(current):
    """Recover scan estimates for legacy sessions without changing saved records."""
    for disc in (current or {}).get("discs", []):
        if not disc.get("job") or not any(not f.get("expected_bytes") for f in disc.get("files", [])):
            continue
        job = Job.query.filter_by(job_id=disc["job"]).first()
        if not job:
            continue
        tracks = {str(t.track_number): t for t in job.tracks}
        for f in disc.get("files", []):
            track = tracks.get(str(f["index"]))
            if (track is not None and not f.get("expected_bytes") and isinstance(track.filesize, int)
                    and track.length is not None and abs(float(track.length)-f["sec"]) <= 1):
                f["expected_bytes"] = track.filesize


@route_series.route("/series")
@login_required
def home():
    return render_template("series.html")


@route_series.route("/series/state")
@login_required
def status():
    response = jsonify(snapshot(Store(cfg.arm_config["DBFILE"]), request.args.get("id")))
    response.headers["Cache-Control"] = "no-store"
    return response


@route_series.route("/series/report")
@login_required
def manual_report():
    key = request.args.get("id")
    state, _ = Store(cfg.arm_config["DBFILE"]).view(key)
    if not key or not state or state["id"] != key:
        return jsonify(error="Series session not found."), 404
    return Response(report.render(state), mimetype="text/csv", headers={
        "Content-Disposition": 'attachment; filename="series-manual-follow-up.csv"', "Cache-Control": "no-store"})


def ai_available():
    return not cfg.arm_config["DISABLE_LOGIN"] and advisor.enabled()


def _lookup(op, store, data):
    if op == "suggest_counts":
        if not ai_available():
            raise ValueError("AI estimates require ARM login and a configured server key.")
        return jsonify(counts=advisor.suggest(data))
    if op == "search":
        options, warnings = catalog.search(data.get("query", ""))
        results, references = [], []
        for item in options:
            if item.get("provider") == "reference":
                references.append(item)
                continue
            results.append(dict({k: v for k, v in item.items() if k not in ("files", "rev", "release", "folder")},
                                key=store.cache(item)))
        return jsonify(results=results, warnings=warnings, references=references)
    if op == "load":
        item = store.cached(data["key"])
        if item.get("loaded"):
            raise ValueError("Choose the edition again.")
        pack = catalog.load(item)
        pack["loaded"] = True
        return jsonify(pack=pack, key=store.cache(pack))


def _start(store, data):
    pack = store.cached(data["key"]) if data.get("key") else dict(provider="manual", loaded=True)
    if not pack.get("loaded"):
        raise ValueError("Please load the episode guide first.")
    if (not cfg.arm_config["SKIP_TRANSCODE"] or cfg.arm_config["RIPMETHOD"] != "mkv" or
            cfg.arm_config["MAINFEATURE"] or int(cfg.arm_config["MAXLENGTH"]) <= 99998):
        raise ValueError("Use automatic MKV, SKIP_TRANSCODE on, MAINFEATURE off and MAXLENGTH 99999.")
    drives = [d for d in inventory() if not d["busy"] and (data.get("media") != "bd" or d["bd"])]
    if data.get("titleReview") == "capture":
        def bay_number(row):
            match = re.match(r"Bay\s+(\d+)\b", row["name"], re.I)
            return int(match[1]) if match else 1000
        drives.sort(key=bay_number)
        paths = [d["path"] for d in drives]
        data["drives"] = sorted(data["drives"], key=paths.index)
    available = [d["path"] for d in drives]
    capable = [d["path"] for d in drives if d["bd"]]
    choices = data.get("driveChoices")
    if choices is not None and (not isinstance(choices, dict) or not set(choices) <= set(available)
                                or any(not isinstance(v, bool) for v in choices.values())):
        raise ValueError("Drive availability changed. Refresh Series and check your selection.")
    return store.start(planning.make_session(data, pack, available, capable), choices)["id"]


def _approve(store, key, data):
    token = (key, data["disc"], data["job"])
    path = worker.publish(store, token, cfg.arm_config, data["changes"])
    try:
        job = Job.query.filter_by(job_id=data["job"]).first()
        if job:
            job.path, job.errors = path, None
            job.status = "success"
            db.session.commit()
        from arm.ripper import utils
        utils.scan_emby()
    except Exception:
        db.session.rollback()
        logging.exception("Series output verified, but ARM history or library refresh failed")


def _recovery_action(op, store, key, data):
    token = key, data["disc"], data["job"]
    if op == "open_raw":
        return jsonify(recovery.raw_listing(store, token, cfg.arm_config))
    current, _ = store.view(key)
    disc = next(d for d in current["discs"] if d["id"] == data["disc"])
    if data.get("mode") != "additional" and any(d["path"] == disc["drive"] and d["busy"] for d in inventory()):
        raise ValueError("Wait for this bay's current job to finish before recovery.")
    if op in {"recheck", "accept_partial"}:
        recovery.recheck(store, token, cfg.arm_config, op == "accept_partial")
    else:
        mode = data.get("mode", "all")
        if mode == "missing" and disc["state"] == "blocked":
            recovery.recheck(store, token, cfg.arm_config)
            current, _ = store.view(key)
            if pick(current, data["disc"])["state"] == "review":
                return jsonify(snapshot(store, key))
        store.retry(*token, inventory, mode, data.get("drive"), data.get("indices"))
    return None


@route_series.route("/series/action", methods=["POST"])
@login_required
def action():
    if request.content_length and request.content_length > 200000:
        return jsonify(error="Request too large"), 413
    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify(error="Expected an action"), 400
    op, key = data.get("op"), data.get("id")
    store = Store(cfg.arm_config["DBFILE"])
    try:
        if op in ("suggest_counts", "search", "load"):
            return _lookup(op, store, data)
        if op == "preview":
            from arm.series_guide import preview
            return Response(preview.clip(store, data, cfg.arm_config, preview_busy),
                            mimetype="video/mp4", headers={"Cache-Control": "no-store"})
        if op == "inventory":
            state, _ = store.view(key)
            if not state or state["id"] != key:
                raise ValueError("Unknown series session.")
            return jsonify(review.inventory(state, cfg.arm_config))
        if op == "start":
            key = _start(store, data)
        elif op in ("pause", "resume"):
            store.pause(key, op == "resume", [d["path"] for d in inventory() if not d["busy"]])
        elif op == "label_discs":
            store.label_discs(key, data["edits"])
        elif op == "resize":
            store.resize(key, data["previous"], data["total"])
        elif op == "duplicate":
            store.duplicate_decision(key, data["drive"], data["job"], data["allow"] is True)
        elif op == "cancel_capture":
            job = Job.query.filter_by(job_id=data["job"]).first()
            store.cancel((key, data["disc"], data["job"]),
                         lambda disc: worker.stop_capture(disc, job), worker.is_alive, data.get("release") is True)
        elif op == "reorder":
            store.reorder(key, data)
        elif op == "change_bay":
            store.change_bay(key, data, inventory)
        elif op == "rip_mode":
            with store.update(key) as state:
                if state.get("title_review") != "capture":
                    raise ValueError("Choose a disc order session.")
                state["rip_mode"] = planning.rip_mode(data["mode"])
        elif op == "open_next":
            store.open_next(key, data, inventory)
        elif op == "stop_loading":
            store.stop_loading(key, data["run"])
        elif op in {"retry", "recheck", "accept_partial", "open_raw"}:
            result = _recovery_action(op, store, key, data)
            return result if result is not None else jsonify(snapshot(store, key))
        elif op == "cancel_repair":
            store.cancel_repair((key, data["disc"], data["job"]))
        elif op == "replace_disc":
            store.request_replacement(key, data)
        elif op == "prepare_names":
            return jsonify(names=store.prepare_names(key, data["assignments"]))
        elif op == "approve_scans":
            store.approve_scans(key, data["scans"])
        elif op == "restore_capture":
            store.restore_capture((key, data["disc"], data["job"]))
        elif op == "hold_selection":
            with store.owned((key, data["disc"], data["job"]), {"selecting"}) as (_, disc):
                if disc.get("selected_titles"):
                    raise ValueError("Selection already submitted.")
                disc.update(selection_held=True, select_by=None)
            return jsonify(held=True)
        elif op == "select_titles":
            store.select_titles((key, data["disc"], data["job"]), data["indices"])
        elif op == "confirm_load":
            store.confirm_load(key, data)
        elif op == "rename":
            rename.rename(store, (key, data["disc"], data["job"]), cfg.arm_config,
                          data["changes"], data["previous"])
            try:
                from arm.ripper import utils
                utils.scan_emby()
            except Exception:
                logging.exception("Series files renamed, but library refresh failed")
        elif op == "approve":
            _approve(store, key, data)
        else:
            raise ValueError("Unknown series action")
        return jsonify(snapshot(store, key))
    except (TypeError, KeyError, ValueError, OSError, IndexError) as exc:
        return jsonify(error=str(exc) or "Check the disc details."), 400
    except Exception:
        logging.exception("Series action failed")
        return jsonify(error="Series action failed. Check the ARM log and refresh before retrying."), 500
