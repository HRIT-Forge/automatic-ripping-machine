"""Correct published assignments without access to the drive or RAW files."""
import logging
import os
from pathlib import Path
import tempfile

from . import planning
from .worker import _check_episode_collisions, _directory


def _moves(store, state, disc, changes, final):
    from arm.ripper.direct_mkv import _stamp

    files = planning.edit(state, disc, changes)
    targets, episodes = planning.naming(state, disc, files)
    store.check_overlap(state, disc, episodes)
    moves, owned = {}, set()
    for i, (old, row, target) in enumerate(zip(disc["files"], files, targets)):
        if bool(old.get("skip")) != bool(row.get("skip")):
            raise ValueError("Only saved files can be renamed. Keep exclusions unchanged.")
        if row.get("skip"):
            files[i] = old
            continue
        if row["s"] != old["s"] and not disc.get("sizes") and not disc.get("capture"):
            raise ValueError("Keep the original season.")
        source = Path(old["target"])
        if source.parent not in (Path("."), Path("Featurettes")) or source.suffix != ".mkv":
            raise ValueError("Unexpected saved filename.")
        src = _directory(final, *source.parts[:-1]) / source.name
        stamp = list(_stamp(src))
        if (old.get("output_stamp", stamp) != stamp or
                old.get("stamp") and old["stamp"][2] != stamp[2]):
            raise ValueError(f"Saved file changed: {source.name}")
        dest = Path(target)
        dst = _directory(final, *dest.parts[:-1]) / dest.name
        row.update(target=target, output_stamp=stamp)
        owned.add(src)
        if src != dst:
            moves[src] = dst
    coverage_changed = disc.get("capture") and any(
        old.get("b") != row.get("b") for old, row in zip(disc["files"], files))
    if not moves and not coverage_changed:
        raise ValueError("Change at least one filename before saving.")
    for dst in moves.values():
        if dst not in moves and os.path.lexists(dst):
            raise ValueError(f"Destination already exists: {dst.name}")
    disc.update(files=files, renamed=True, exact=False)
    # Unchanged verified files belong to this disc too. Only stage actual moves.
    _check_episode_collisions(state, disc, final, owned)
    return moves


def rename(store, token, config, changes, previous):
    """Keep hard links until the SQLite commit, including during swaps and shifts."""
    backups, created, removed = {}, [], []
    staging = None
    cleanup = False
    try:
        with store.owned(token, {"verified", "partial"}) as (state, disc):
            if previous != [f.get("target") for f in disc["files"]]:
                raise ValueError("Saved names changed. Refresh Series before renaming.")
            final = _directory(Path(config["COMPLETED_PATH"]).resolve(), "tv", state["folder"])
            moves = _moves(store, state, disc, changes, final)
            if not moves:
                return
            staging = Path(tempfile.mkdtemp(prefix=".series-rename-", dir=final))
            for src in moves:
                backup = staging / src.relative_to(final)
                backup.parent.mkdir(exist_ok=True)
                os.link(src, backup)
                backups[src] = backup
            for src, backup in backups.items():
                if not src.samefile(backup) or src.is_symlink():
                    raise ValueError(f"Saved file changed: {src.name}")
                src.unlink()
                removed.append(src)
            for src, dst in moves.items():
                os.link(backups[src], dst)
                created.append((dst, backups[src]))
        cleanup = True
    except Exception:
        try:
            for dst, backup in created:
                if not dst.samefile(backup) or dst.is_symlink():
                    raise OSError(f"Destination changed: {dst.name}")
                dst.unlink()
            for src in removed:
                os.link(backups[src], src)
            cleanup = True
        except OSError as error:
            raise OSError(f"Restore interrupted. Original files preserved in {staging}") from error
        raise
    finally:
        if staging and cleanup:
            try:
                for backup in backups.values():
                    backup.unlink()
                extras = staging / "Featurettes"
                if extras.exists():
                    extras.rmdir()
                staging.rmdir()
            except OSError:
                logging.exception("Could not remove temporary rename links in %s", staging)
