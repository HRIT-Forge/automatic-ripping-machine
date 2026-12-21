"""Authenticated, CSRF-protected Series workspace."""
import logging
import os

from flask import Blueprint, jsonify, render_template, request
from flask_login import login_required

import arm.config.config as cfg
from arm.models.job import Job
from arm.models.system_drives import SystemDrives
from arm.series_guide import advisor, catalog, dev_profile, planning, progress, worker
from arm.series_guide.store import Store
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


def snapshot(store, key=None):
    current, history = store.view(key)
    progress.annotate(current, cfg.arm_config["RAW_PATH"])
    drives = inventory()
    _, saved = dev_profile.profile()
    attached = {d["path"] for d in drives}
    drives.extend(dict(path=path, name=d["name"], busy=True, offline=True, bd=d["bd"])
                  for path, d in saved.items() if path not in attached)
    return dict(current=current, history=history, drives=drives, ai=ai_available(),
                development=os.getenv("ARM_GUIDED_DEV") == "1",
                minimum=int(cfg.arm_config["MINLENGTH"]),
                root=cfg.arm_config["COMPLETED_PATH"].rstrip("/") + "/tv/")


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
    available = [d["path"] for d in drives]
    capable = [d["path"] for d in drives if d["bd"]]
    return store.start(planning.make_session(data, pack, available, capable))["id"]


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
        if op == "start":
            key = _start(store, data)
        elif op in ("pause", "resume"):
            store.pause(key, op == "resume", [d["path"] for d in inventory() if not d["busy"]])
        elif op == "open_next":
            store.open_next(key, data, inventory)
        elif op == "stop_loading":
            store.stop_loading(key, data["run"])
        elif op == "retry":
            store.retry(key, data["disc"], data["job"], inventory)
        elif op == "replace_disc":
            store.request_replacement(key, data)
        elif op == "confirm_load":
            store.confirm_load(key, data)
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
