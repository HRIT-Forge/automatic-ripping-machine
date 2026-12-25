"""ARM integration for drive assignments, media validation, and one approval per disc."""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from . import planning as plan
from .title_selection import needs_review, split_play_all
from .store import ReplacementRequested, Store


def process_identity():
    """PID alone can be reused after restarting a container."""
    import psutil
    return [os.getpid(), float(psutil.Process().create_time())]


def is_alive(owner):
    import psutil
    if not owner:
        return False
    pid, started = owner
    try:
        process = psutil.Process(pid)
        return process.create_time() == started and process.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        return True


def stop_capture(disc, job):
    """Signal the specific ARM worker and its subprocesses, never the web process or another bay."""
    import psutil
    pid, started = disc["owner"]
    if (not job or job.pid != pid or pid in (1, os.getpid()) or job.devpath != disc["drive"]
            or job.job_id != disc["job"]):
        raise ValueError("Cannot confirm this worker belongs to the disc. Refresh Series.")
    try:
        process = psutil.Process(pid)
        if process.create_time() != started:
            raise ValueError("Worker identity changed. Refresh Series.")
        children = process.children(recursive=True)
        process.terminate()
        for child in reversed(children):
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
    except psutil.NoSuchProcess:
        pass


def _wait_for_titles(store, token, seconds):
    deadline = time.monotonic() + seconds
    while store.selection_pending(token):
        if time.monotonic() >= deadline:
            # Serialize expiry with a simultaneous submit or first manual edit.
            with store.owned(token, {"selecting"}) as (_, row):
                if row.get("selected_titles"):
                    break
                if row.get("fallback_titles") and not row.get("selection_held"):
                    row.update(selected_titles=row["fallback_titles"], timeout_used=True)
                    break
                # No unambiguous suggestion or someone started editing. Keep waiting.
                deadline = float("inf")
        time.sleep(1)
    with store.owned(token, {"selecting"}) as (_, disc):
        selected = set(disc.pop("selected_titles"))
        excluded = {f["index"] for f in disc["files"]} - selected
        files = _filter_titles(disc, disc["files"], excluded)
        disc.update(state="ripping", files=files, exact=False, awaiting_selection=False, selection_confirmed=True,
                    reason="Episode names approved." if disc.get("approved_next") else "Selected titles require review.")
        return files


def _filter_titles(disc, files, excluded):
    """Retain scan order but invalidate ordinal guesses after titles were removed."""
    if not excluded:
        return files
    disc["skipped_titles"].extend(dict(f, manual_skip=True, reason="Unchecked before copying")
                                  for f in files if f["index"] in excluded)
    kept = [f for f in files if f["index"] not in excluded]
    for row in kept:
        if not row.get("matched") and not disc.get("approved_next"):
            row.update(a=0, b=0, title="", unresolved=True)
    return kept


def preflight(job, raw, mode):
    ctx = job._series
    store, token = ctx["store"], ctx["token"]
    with store.owned(token, {"checking"}) as (session, disc):
        disc["raw"] = str(raw)
        disc["probe"] = ctx.get("probe", "")
    if mode == "manual" or int(job.config.MAXLENGTH) <= 99998:
        raise ValueError("Guided series requires an automatic drive and whole-disc mode (MAXLENGTH 99999).")
    with store.owned(token, {"checking"}) as (session, disc):
        confirmed = disc.get("source") == "user"
        if disc.get("capture"):
            evidence = disc["evidence"]
        elif confirmed:
            # A confirmation covers the displayed volume label only. Still check
            # any independent scanner evidence against the corrected assignment.
            if disc["probe"].casefold() != disc["label"].casefold():
                plan.label_check(disc, [disc["probe"]])
            evidence = disc["evidence"]
        else:
            evidence = plan.label_check(disc, [disc["label"], disc["probe"]])
        observations = list(ctx["titles"].values())
        if any(not t.get("name") or not t.get("sec") for t in observations):
            raise ValueError("Incomplete title information. Retry the disc.")
        selected, skipped = split_play_all(observations, disc["tracks"])
        batch_scan = session.get("title_review") in {"batch", "capture"} and not disc.get("repair") and not disc.get("retry_source")
        full_scan = batch_scan or (disc.get("retry_source") or {}).get("additional")
        if full_scan:
            selected = observations
        files, confident, note = plan.suggest(session, disc, selected)
        if full_scan:
            combined = {t["index"] for t in skipped}
            for f in files:
                if f["index"] in combined:
                    f["possible_play_all"] = True
            skipped = []
        if disc.get("capture"):
            from .title_selection import estimate
            estimate(session, disc, files)
            ctx["capture"] = True
            confident, note = False, "Check the suggested titles before copying."
        disc["skipped_titles"] = skipped
        if skipped:
            ctx.setdefault("selected_indices", [t["index"] for t in selected])
            note += " Skipped a likely Play All title before copying; confirm episode order during review."
            confident = False
        if not disc.get("capture") and not confident and session["provider"] == "disc":
            # A complete signature belonging to a different disc is a stronger signal than a label.
            for other in session["discs"]:
                if other is disc:
                    continue
                _, other_matches, _ = plan.suggest(session, other, observations)
                if other_matches:
                    raise ValueError(f"Scan matches season {other['s']}, disc {other['d']} instead. Check the drive.")
        if any(Path(f["name"]).name != f["name"] or not f["name"].lower().endswith(".mkv") for f in files):
            raise ValueError("Unexpected MakeMKV output name.")
        if confident:
            try:
                plan.naming(session, disc, files)
            except ValueError:
                confident, note = False, "Conflicting catalog entries. Check episode numbers."
        prior = disc.get("retry_source")
        if prior:
            if prior.get("additional") and prior.get("label") != disc.get("label"):
                raise ValueError("Different volume. Restore the original capture or load the correct disc.")
            files = _filter_titles(disc, files, set(prior.get("excluded_indices", [])))
            disc["selection_confirmed"] = bool(prior.get("selection_confirmed") or prior.get("excluded_indices"))
            confident = False
        scan = files
        if disc.get("repair"):
            from .recovery import gap_titles
            files = gap_titles(disc, files)
            choose, confident = False, False
            note = "Recovering missing titles only. Confirm episode numbers before saving."
        else:
            choose = needs_review(session, disc, files)
            if batch_scan and disc.get("capture") and not choose:
                ctx["selected_indices"] = [f["index"] for f in files]
                note = "Copying all scanned titles to RAW."
        if choose:
            groups = [m[1] for f in files if (m := re.match(
                r"^[a-z]([12])_t\d+\.mkv$", f.get("scan_name") or f.get("name", ""), re.I))]
            alternate = groups.count("1") >= 2 and groups.count("1") == groups.count("2")
            fallback = [f["index"] for f in files if f.get("likely_episode") and not alternate
                        and not f.get("possible_play_all") and disc.get("capture")]
            disc.update(fallback_titles=fallback, selection_held=False, timeout_used=False,
                        select_by=time.time()+ctx.get("selection_timeout", 1800) if fallback else None)
        disc.update(files=files, evidence=evidence, reason=note,
                    state="selecting" if choose else "ripping", exact=confident, awaiting_selection=choose)
    if choose:
        files = _wait_for_titles(store, token, ctx.get("selection_timeout", 1800))
        ctx["selected_indices"] = [f["index"] for f in files]
    if prior or disc.get("attempts"):
        from .recovery import reuse_verified
        needed = reuse_verified(disc, files, raw, {"RAW_PATH": job.config.RAW_PATH}, scan=scan)
        if prior and prior.get("additional") and set(needed) & set(prior["original_indices"]):
            raise ValueError("An original title could not be reused safely. Restore the original capture.")
        ctx["selected_indices"] = needed
        ctx["reuse_complete"] = not needed
        with store.owned(token, {"ripping"}) as (_, row):
            row.update(files=files, exact=False)


def check_video(path, seconds):
    result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                             "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(path)],
                            capture_output=True, timeout=90, check=True, text=True)
    info = json.loads(result.stdout)
    duration = float(info.get("format", {}).get("duration") or 0)
    if (not any(s.get("codec_type") == "video" for s in info.get("streams", []))
            or not 0 < duration or abs(duration - seconds) > max(5, seconds * .01)):
        raise ValueError(f"Video or duration check failed for {path.name} ({duration:.1f}s vs {seconds}s).")
    return round(duration, 2)


def match_output_names(files, present):
    """Accept a unique MakeMKV title suffix, never infer an episode from a prefix."""
    def title_number(name):
        match = re.fullmatch(r"(?:.+_)?t(\d+)\.mkv", name, re.IGNORECASE)
        return int(match[1]) if match else None

    expected = {f["name"] for f in files}
    if len(expected) != len(files):
        raise ValueError("Duplicate scanned output names. Check the disc scan.")
    matched = {name: name for name in expected & present}
    for name in sorted(expected - present):
        number = title_number(name)
        candidates = [p for p in present if title_number(p) == number]
        if (number is not None and len(candidates) == 1 and candidates[0] not in matched.values()
                and sum(title_number(n) == number for n in expected) == 1):
            matched[name] = candidates[0]
    return matched


def verify(store, token, raw_path, config, accept_partial=False):
    from . import outputs
    with store.owned(token, {"ripping"}) as (_, disc):
        disc["state"] = "verifying"
        snapshot = dict(disc)
    errors, unlisted = outputs.inspect(snapshot, raw_path, config)
    problem = None
    with store.owned(token, {"verifying"}) as (state, disc):
        disc.update(files=snapshot["files"], exact=snapshot["exact"], check_summary=snapshot["check_summary"])
        if accept_partial and errors and not unlisted:
            if not any(f.get("duration") and not f.get("skip") for f in disc["files"]):
                raise ValueError("No verified files are available to accept. RAW files are preserved.")
            from .progress import suggest_episodes
            suggest_episodes(state, disc)
            disc["incomplete"] = True
            for f in errors:
                episode = f.get("suggestion") or f
                f["missing_episode"] = {k: episode.get(k) for k in ("s", "a", "b", "title")}
                f["missing_episode"]["basis"] = ("Suggested order; confirm DVD order" if f.get("unresolved")
                                                 else "Assigned episode")
                f.update(skip=True, exclusion_reason="Missing or failed title; episode gap retained.")
            errors = []
        if errors or unlisted or not any(not f.get("skip") for f in disc["files"]):
            disc.update(state="blocked", reason=snapshot["check_summary"])
            problem = snapshot["check_summary"]
        elif disc.get("capture") and not disc.get("repair"):
            disc.pop("before_add", None)
            disc.update(state="review", reason="Verified in RAW. Name files after all discs are ripped.")
            plan.assign(state)
        elif (not accept_partial and disc.get("approved_next") and state.get("title_review") == "batch"
              and not disc.get("repair") and not any(f.get("skip") or f.get("scan_name") for f in disc["files"])):
            plan.naming(state, disc, disc["files"])
        elif state.get("review_all") or not disc["exact"] or accept_partial:
            disc.update(state="review", reason="Review the suggested episode assignments before saving.")
            plan.assign(state)
        automatic = not problem and disc["state"] == "verifying"
    if problem:
        raise ValueError(problem)
    return automatic


def _directory(root, *parts):
    here = root
    for part in parts:
        if Path(part).name != part or part in ("", ".", ".."):
            raise ValueError("Invalid output directory")
        here = here / part
        if here.is_symlink():
            raise ValueError("Refused a linked output directory")
        here.mkdir(exist_ok=True)
        if here.resolve() != here:
            raise ValueError("Output directory changed")
    return here


def _checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(4*1024*1024), b""):
            digest.update(block)
    return digest.digest()


def _check_episode_collisions(state, disc, final, destinations):
    # Refuse collisions across a double episode and separate files, even across sessions.
    _, intended = plan.naming(state, disc, disc["files"])
    for path in final.glob("*.mkv"):
        match = re.search(r"(?i)S(\d+)E(\d+)(?:-E(\d+))?\.mkv$", path.name)
        if match and path not in destinations:
            s, a, b = int(match[1]), int(match[2]), int(match[3] or match[2])
            if any(season == s and a <= n <= b for season, n in intended):
                raise ValueError(f"Existing episode overlaps with {path.name}")


def _plan_outputs(raw, final, disc):
    from arm.ripper import direct_mkv
    sources, pairs = {}, {}
    for f in disc["files"]:
        if f.get("skip"):
            continue
        src = raw / f["name"]
        if src.parent != raw or list(direct_mkv._stamp(src)) != f["stamp"]:
            raise ValueError(f"RAW changed since verification: {src.name}")
        sources[src] = tuple(f["stamp"])
        dest = Path(f["target"])
        parent = _directory(final, *dest.parts[:-1])
        dst = parent / dest.name
        if dst.is_symlink() or os.path.lexists(dst) and not dst.is_file():
            raise ValueError(f"Output path already taken: {dst}")
        pairs[src] = dst
    return sources, pairs


def _publish_verified(store, token, sources, pairs, delete):
    """Pin the mapping before writing to survive a worker exit between two tracks."""
    from arm.ripper import direct_mkv
    outputs = {}
    for src, dst in pairs.items():
        if os.path.lexists(dst):
            if not src.samefile(dst) and (src.stat().st_size != dst.stat().st_size or
                                          _checksum(src) != _checksum(dst)):
                raise ValueError(f"Conflicting destination: {dst.name}")
            outputs[dst] = direct_mkv._stamp(dst)
    with store.owned(token, {"publishing"}) as (_, row):
        row["saved_names"] = {f["name"]: f["target"] for f in row["files"] if not f.get("skip")}
    for src, dst in pairs.items():
        if dst not in outputs:
            direct_mkv._publish(src, dst, delete)
            outputs[dst] = direct_mkv._stamp(dst)
    direct_mkv._verify_all(sources, outputs, pairs)
    return outputs


def publish(store, token, config, changes=None):
    """Reserve episode numbers first, verify the entire set, then commit before any cleanup."""
    from arm.ripper import direct_mkv
    state, disc = store.reserve_outputs(token, changes, owner=process_identity())
    delete = bool(config["DELRAWFILES"]) and not disc.get("incomplete")
    try:
        raw = Path(disc["raw"])
        if raw.is_symlink() or raw.resolve().parent != Path(config["RAW_PATH"]).resolve():
            raise ValueError("RAW location changed")
        raw = raw.resolve()
        root = Path(config["COMPLETED_PATH"]).resolve()
        final = _directory(root, "tv", state["folder"])
        if raw == final or raw in final.parents or final in raw.parents:
            raise ValueError("RAW and completed folders overlap")
        if disc.get("repair"):
            for saved in disc["repair"]["original"]["files"]:
                if saved.get("skip"):
                    continue
                path = final / saved["target"]
                if final not in path.resolve().parents or not path.is_file() or path.is_symlink():
                    raise ValueError(f"Previously saved file is missing: {path.name}")
                if saved.get("output_stamp") and list(direct_mkv._stamp(path)) != saved["output_stamp"]:
                    raise ValueError(f"Previously saved file changed: {path.name}")
        sources, pairs = _plan_outputs(raw, final, disc)
        _check_episode_collisions(state, disc, final, set(pairs.values()))
        outputs = _publish_verified(store, token, sources, pairs, delete)
        store.finish(token, {str(path.relative_to(final)): stamp for path, stamp in outputs.items()})
    except Exception as error:
        with store.owned(token, {"publishing"}) as (current, row):
            row.update(state="review", reason=f"Publication stopped. Originals preserved. {error}")
            plan.assign(current)
        raise
    if delete:
        for src, dst in pairs.items():
            try:
                if direct_mkv._stamp(src) == sources[src] and direct_mkv._stamp(dst) == outputs[dst]:
                    src.unlink()
            except OSError as error:
                logging.warning("Verified destination, retained %s: %s", src, error)
        try:
            raw.rmdir()
        except OSError:
            logging.info("Keeping residual RAW directory %s", raw)
    return str(final)


def wait_for_load(store, token, seconds):
    """Release the SQLite transaction before waiting. No ripper slot is held."""
    if not store.begin_load(token):
        return
    deadline = time.monotonic() + seconds
    while store.load_pending(token):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("Disc confirmation timed out. Request this disc again in Series.")
        time.sleep(min(1, remaining))


def cancel_for_replacement(job, store, token):
    """Retire the old job before opening its tray for another insertion."""
    from arm.ripper import utils
    from arm.models.job import JobState
    # Suppress main's final eject: it must never eject the replacement disc.
    job.ejected = True
    job.status = JobState.FAILURE.value
    job.errors = "Disc rejected for replacement before ripping."
    if job.drive is not None:
        job.drive.release_current_job()
    # Persist the released drive before a replacement insertion can start another job.
    try:
        if utils.database_updater(dict(ejected=True, status=job.status, errors=job.errors), job) is False:
            raise ValueError("Could not release the old job. Retry when the database is available.")
        store.eject_replacement(token)
    except Exception as error:
        store.blocked(token, error)
        raise utils.RipperException(f"Could not eject rejected disc: {error}") from error
    raise utils.DriveEmptyException("Rejected disc ejected. Waiting for its replacement.")


def run(job, config):
    """Return False immediately for drives outside Series mode."""
    from arm.ripper import makemkv, utils
    from arm.models.job import JobState
    store = Store(config["DBFILE"])
    token = store.claim(job.devpath, job.job_id, job.label, owner=process_identity())
    if token == "duplicate":
        job._series_checked = True
        job.status = JobState.SUCCESS.value
        job.errors = "Possible duplicate skipped. Check Series to allow another copy."
        raise utils.DriveEmptyException(job.errors)
    if not token:
        return False
    try:
        if job.disctype not in ("dvd", "bluray"):
            raise ValueError("Expected a DVD or Blu-ray in the assigned drive.")
        wait_for_load(store, token, int(config.get("SERIES_CONFIRM_TIMEOUT", 1800)))
        with store.owned(token, {"checking"}) as (session, disc):
            medium = plan.disc_media(disc, session["media"])
            if medium != "any" and job.disctype != {"bd": "bluray", "dvd": "dvd"}[medium]:
                raise ValueError("Disc format differs from the planned DVD or Blu-ray. Check the printed disc.")
            title = (f'{session["title"]} Disc {disc["d"]:02d}' if disc.get("capture")
                     else f'{session["title"]} S{disc["s"]:02d}D{disc["d"]:02d}')
        if job.config.MAINFEATURE or not job.config.SKIP_TRANSCODE or job.config.RIPMETHOD != "mkv":
            raise ValueError("Series needs direct MKV, SKIP_TRANSCODE on and MAINFEATURE off.")
        if not shutil.which("ffprobe"):
            raise ValueError("ffprobe is required to verify series files.")
        job._series = dict(store=store, token=token, titles={},
                           selection_timeout=int(config.get("SERIES_CONFIRM_TIMEOUT", 1800)))
        # A unique raw leaf lets simultaneous jobs keep the same series title.
        if utils.database_updater(dict(title=title, year=session["year"],
                                       video_type="series", status=JobState.VIDEO_RIPPING.value), job) is False:
            raise ValueError("ARM job database remained locked. No titles were copied; retry when the bay is idle.")
        raw = makemkv.makemkv(job)
        if verify(store, token, raw, config):
            path = publish(store, token, config)
            utils.database_updater(dict(path=path, title=title), job)
            utils.scan_emby()
        else:
            utils.database_updater(dict(path=str(raw), title=title,
                                        errors=("Ripped to RAW. Name files after the final disc." if job._series.get("capture")
                                                else "Rip saved in RAW. Approve the disc in Series.")), job)
        job._series_checked = True
        return True
    except ReplacementRequested:
        cancel_for_replacement(job, store, token)
    except Exception as error:
        try:
            if store.blocked(token, error) is False:
                job.status = JobState.FAILURE.value
                job.errors = "Cancelled in Series. RAW files preserved."
                raise utils.DriveEmptyException(job.errors) from error
        except ValueError:
            pass  # Already in review, or verified before a downstream notification failed.
        raise utils.RipperException(f"Series job {job.job_id}: {error}") from error
