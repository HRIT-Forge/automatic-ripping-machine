"""Exercise the real ORM retry helpers against an actual SQLite write lock."""
import ast
from contextlib import closing
import logging
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

try:
    from sqlalchemy import Column, Integer, String, create_engine
    from sqlalchemy.orm import declarative_base, Session
except ImportError:
    Session = None


@unittest.skipIf(Session is None, "SQLAlchemy is required for the SQLite integration check")
class DatabaseRetry(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"arm.db"
        base = declarative_base()

        class Job(base):
            __tablename__ = "job"
            job_id = Column(Integer, primary_key=True)
            status = Column(String, nullable=False)
            title = Column(String)

        self.Job = Job
        engine = create_engine("sqlite:///"+str(self.path), connect_args={"timeout": 0.01})
        self.addCleanup(engine.dispose)
        base.metadata.create_all(engine)
        self.session = Session(engine)
        self.addCleanup(self.session.close)
        self.job = Job(job_id=16, status="pending", title="old")
        self.session.add(self.job)
        self.session.commit()
        _ = self.job.status
        self.lock = sqlite3.connect(self.path, timeout=0.01)
        self.addCleanup(self.lock.close)
        self.lock.execute("BEGIN IMMEDIATE")
        self.clock = SimpleNamespace(sleep=Mock(side_effect=lambda _: self.lock.rollback()))
        module = ast.parse((Path(__file__).resolve().parents[1]/"arm/ripper/utils.py").read_text())
        functions = [node for node in module.body if isinstance(node, ast.FunctionDef)
                     and node.name in {"database_updater", "database_adder"}]
        namespace = dict(db=SimpleNamespace(session=self.session), logging=logging, time=self.clock)
        exec(compile(ast.Module(body=functions, type_ignores=[]), "utils.py", "exec"), namespace)
        self.update = namespace["database_updater"]
        self.add = namespace["database_adder"]

    def test_update_rolls_back_and_reapplies_attributes(self):
        self.assertTrue(self.update(dict(status="ripping", title="Taxi S03D03"), self.job, 2))
        self.clock.sleep.assert_called_once()
        self.session.expire_all()
        self.assertEqual((self.job.status, self.job.title), ("ripping", "Taxi S03D03"))
        self.assertTrue(self.session.is_active)

    def test_add_readds_object_after_failed_flush(self):
        job = self.Job(job_id=17, status="pending")
        self.assertTrue(self.add(job))
        self.clock.sleep.assert_called_once()
        self.assertIsNotNone(self.session.get(self.Job, 17))

    def test_exhausted_lock_leaves_session_usable_and_reports_failure(self):
        self.clock.sleep.side_effect = None
        self.assertFalse(self.update(dict(status="ripping"), self.job, 2))
        self.assertTrue(self.session.is_active)
        self.lock.rollback()
        self.assertEqual(self.job.status, "pending")
        self.assertTrue(self.update(dict(status="fail"), self.job, 1))

    def test_title_copy_releases_database_for_another_bay(self):
        import collections
        import os
        import shlex
        import time
        self.lock.rollback()
        # Model a title selection already autoflushed by an ORM relationship read.
        self.job.title = "selected"
        self.session.flush()
        with self.assertRaises(sqlite3.OperationalError):
            self.lock.execute("BEGIN IMMEDIATE")
        self.job.tracks = [SimpleNamespace(process=True, filename="episode.mkv", length=1400, track_number="0")]
        self.job.config = SimpleNamespace(MKV_ARGS="", MINLENGTH=60)
        self.job.devpath = "/dev/sr1"
        copied = []

        def copy_title(*_):
            self.lock.execute("BEGIN IMMEDIATE")
            self.lock.execute("UPDATE job SET title=? WHERE job_id=16", ("second bay wrote",))
            self.lock.commit()
            # All eight bays can independently persist work while optical I/O runs.
            from concurrent.futures import ThreadPoolExecutor

            def other_bay(number):
                with closing(sqlite3.connect(self.path, timeout=2)) as connection, connection:
                    connection.execute("INSERT INTO job (job_id,status,title) VALUES (?,?,?)",
                                       (100+number, "ripping", "Bay " + str(number)))
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(other_bay, range(1, 9)))
            self.assertEqual(self.lock.execute("SELECT count(*) FROM job WHERE job_id>100").fetchone()[0], 8)
            copied.append(True)
            return iter(())

        module = ast.parse((Path(__file__).resolve().parents[1]/"arm/ripper/makemkv.py").read_text())
        function = next(n for n in module.body if isinstance(n, ast.FunctionDef)
                        and n.name == "process_single_tracks")
        namespace = dict(db=SimpleNamespace(session=self.session), logging=logging, collections=collections,
                         os=os, shlex=shlex, time=time.time, run=copy_title, OutputType=SimpleNamespace(MSG=1),
                         progress_log=lambda _: str(self.path.parent/"progress"))
        exec(compile(ast.Module(body=[function], type_ignores=[]), "makemkv.py", "exec"), namespace)
        namespace["process_single_tracks"](self.job, str(self.path.parent), "manual")
        self.assertEqual(copied, [True])

    def test_nonlocking_error_is_rolled_back_and_not_retried(self):
        self.lock.rollback()
        with self.assertRaises(RuntimeError):
            self.update(dict(status=None), self.job, 2)
        self.clock.sleep.assert_not_called()
        self.assertTrue(self.session.is_active)
        self.assertEqual(self.job.status, "pending")


if __name__ == "__main__":
    unittest.main()
