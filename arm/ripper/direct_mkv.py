"""Publish a complete MakeMKV job without guessing filenames or recursively deleting RAW."""
import hashlib
import logging
import os
from pathlib import Path
import stat

import arm.config.config as cfg
from arm.ripper import utils


_BLOCK = 4 * 1024 * 1024


def _stamp(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not info.st_size:
        raise OSError(f"Expected a nonempty regular file: {path}")
    # Creating another hard link changes ctime, even though the data is unchanged.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _inventory(job, raw):
    names = getattr(job, "_selected_mkv_names", None)
    if names is None:
        names = [t.filename for t in job.tracks.filter_by(ripped=True)]
    if not names:
        raise ValueError("No tracks selected or recorded. Check the MakeMKV info probe.")
    if any(not n or Path(n).name != n or Path(n).suffix.lower() != ".mkv" for n in names):
        raise ValueError("Missing or invalid MKV filename in the track list")
    if len(set(names)) != len(names):
        raise ValueError("Duplicate track filename in the database")
    actual = {p.name for p in raw.iterdir() if p.suffix.lower() == ".mkv"}
    expected = set(names)
    if actual != expected:
        raise ValueError(f"Missing MKVs: {sorted(expected - actual)}. Unlisted MKVs: {sorted(actual - expected)}")
    return {raw / name: _stamp(raw / name) for name in names}


def _plan(job, sources, final, title):
    """Keep ARM's series layout, largest movie title and optional extras."""
    if job.video_type == "series":
        return {src: final / src.name for src in sources}
    main = max(sources, key=lambda p: sources[p][2])
    movie_name = f"{title}.{job.config.DEST_EXT}"
    if Path(movie_name).name != movie_name:
        raise ValueError("Invalid main title filename")
    plan = {main: final / movie_name}
    sub = job.config.EXTRAS_SUB
    if len(sources) > 1 and not job.config.MAINFEATURE and str(sub).lower() != "none":
        if Path(sub).is_absolute() or ".." in Path(sub).parts:
            raise ValueError("Extras directory must be inside the completed folder")
        extras = final / sub
        extras.mkdir(parents=True, exist_ok=True)
        if extras.resolve() != extras:
            raise ValueError("Unexpected symlink in extras path")
        plan.update({src: extras / src.name for src in sources if src != main})
    return plan


def _copy_verified(src, dst):
    """Exclusive creation also works across Docker mounts without hard-link support."""
    digest = hashlib.sha256()
    created = None
    try:
        with src.open("rb") as source, dst.open("xb") as target:
            created = os.fstat(target.fileno())
            for block in iter(lambda: source.read(_BLOCK), b""):
                digest.update(block)
                target.write(block)
            target.flush()
            os.fsync(target.fileno())
        check = hashlib.sha256()
        with dst.open("rb") as target:
            if not os.path.samestat(created, os.fstat(target.fileno())):
                raise OSError(f"Destination changed during transfer: {dst}")
            for block in iter(lambda: target.read(_BLOCK), b""):
                check.update(block)
        if digest.digest() != check.digest():
            raise OSError(f"Copy verification failed: {dst}")
    except OSError:
        # Never remove a pre-existing destination or a different writer's replacement.
        if created is not None:
            try:
                if os.path.samestat(created, dst.lstat()):
                    dst.unlink()
            except OSError as error:
                logging.warning("Inspect incomplete destination %s: %s", dst, error)
        raise


def _publish(src, dst, allow_link):
    if allow_link:
        try:
            os.link(src, dst)
        except FileExistsError:
            raise
        except OSError:
            # Different filesystems or a share that does not support hard links.
            logging.debug("Using verified copy for %s", dst, exc_info=True)
        else:
            if not src.samefile(dst):
                raise OSError(f"Hard link verification failed: {dst}")
            return
    _copy_verified(src, dst)


def _verify_all(sources, outputs, plan):
    for src, dst in plan.items():
        if _stamp(src) != sources[src] or _stamp(dst) != outputs[dst] or outputs[dst][2] != sources[src][2]:
            raise OSError(f"File changed while publishing {src} to {dst}")


def transfer(job, raw_path, final_directory, title):
    """Keep every source until every selected destination has been verified."""
    raw = Path(raw_path)
    final = Path(final_directory)
    delete = cfg.arm_config["DELRAWFILES"]
    try:
        if raw.is_symlink() or raw.resolve().parent != Path(job.config.RAW_PATH).resolve():
            raise ValueError("Unexpected MakeMKV source directory")
        raw = raw.resolve()
        completed = Path(job.config.COMPLETED_PATH).resolve()
        if final.is_symlink() or completed not in final.resolve().parents or final.samefile(raw):
            raise ValueError("Unexpected completed directory")
        final = final.resolve()
        sources = _inventory(job, raw)
        plan = _plan(job, sources, final, title)
        _check_destinations(plan)
        outputs = {}
        for src, dst in plan.items():
            logging.info("Publishing %s to %s", src, dst)
            _publish(src, dst, delete)
            outputs[dst] = _stamp(dst)
        _verify_all(sources, outputs, plan)
    except (OSError, ValueError) as error:
        raise utils.RipperException(
            f"MKVs could not be moved: {error}. Originals kept in {raw}. Check {final} for partial output."
        ) from error

    logging.info("Verified %d MKV files in %s", len(plan), final)
    if delete:
        for src, dst in plan.items():
            try:
                if _stamp(src) != sources[src] or _stamp(dst) != outputs[dst]:
                    raise OSError(f"File changed before cleanup: {src} or {dst}")
                src.unlink()
            except OSError as error:
                raise utils.RipperException(f"Stopped RAW cleanup in {raw}: {error}") from error
        try:
            raw.rmdir()  # A late file, sidecar or deliberately skipped extra must survive.
        except OSError as error:
            logging.warning("Kept remaining RAW data in %s: %s", raw, error)


def _check_destinations(plan):
    if len(set(plan.values())) != len(plan):
        raise ValueError("Multiple tracks would have the same destination")
    for dst in plan.values():
        if os.path.lexists(dst):
            raise FileExistsError(f"Destination already exists: {dst}")
