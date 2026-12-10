#!/usr/bin/env python3
"""Render the crontab from the DSM DB and supervise supercronic."""

from __future__ import annotations

import hashlib
import logging
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import click
import psycopg

from timeio.cron import db, jobs, legacy  # TODO(cron-legacy): drop legacy
from timeio.common import get_envvar, setup_logging

logger = logging.getLogger("cron-scheduler")

# on the crontab volume: the last DB state survives restarts while the DB is down
DEFAULT_CRON_DIR = "/tmp/cron/rendered"
# TODO(cron-legacy): remove after the initial import
DEFAULT_LEGACY_CRONTAB = "/tmp/cron/crontab.txt"
# until the first DB read: the dsm-api migration may still be creating the tables
RETRY_SECONDS = 5


def render_from_db(dsn: str, on_skip=None) -> str:
    """Render the crontab from the DB without importing or seeding."""
    with db.connect(dsn) as conn, conn.transaction():
        schedules = db.fetch_schedules(conn)
        job_rows = db.fetch_jobs(conn)
    return jobs.render_crontab(schedules, job_rows, on_skip)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Scheduler:
    def __init__(self, dsn: str, crontab_dir: str, legacy_path: str, poll: int):
        self.dsn = dsn
        self.dir = Path(crontab_dir)
        self.path = self.dir / "crontab.txt"
        self.heartbeat = self.dir / ".heartbeat"
        self.legacy = Path(legacy_path)  # TODO(cron-legacy): and the legacy_path arg
        self.migration_done = False  # TODO(cron-legacy)
        self.poll = poll
        self.proc: subprocess.Popen | None = None
        self.last_hash: str | None = None
        self.synced = False
        self._last_skips: frozenset[str] = frozenset()

    # TODO(cron-legacy): remove after the initial import
    def _import_once(self, conn: psycopg.Connection) -> None:
        """Back up, import and mark the legacy crontab; only until the first success."""
        if self.legacy.is_file():
            tables_id = db.tables_id(conn)
            if not legacy.is_imported(self.legacy, tables_id):
                legacy.backup_legacy(self.legacy)
                summary = legacy.import_legacy(conn, self.legacy.read_text())
                legacy.mark_imported(self.legacy, tables_id)
                logger.info(f"imported legacy crontab {self.legacy}: {summary}")
        self.migration_done = True

    def _render(self, schedules, job_rows) -> str:
        skips: list[str] = []
        text = jobs.render_crontab(schedules, job_rows, skips.append)
        if frozenset(skips) != self._last_skips:
            self._last_skips = frozenset(skips)
            for msg in skips:
                logger.warning(f"skipping invalid entry: {msg}")
        return text

    def compute(self) -> str:
        """Return the crontab supercronic should run."""
        with db.connect(self.dsn) as conn:
            # TODO(cron-legacy): remove after the initial import
            if not self.migration_done:
                self._import_once(conn)
            if seeded := db.seed_defaults(conn):
                logger.info(f"seeded default jobs: {', '.join(seeded)}")
            with conn.transaction():
                schedules = db.fetch_schedules(conn)
                job_rows = db.fetch_jobs(conn)
        return self._render(schedules, job_rows)

    def install(self, text: str) -> bool:
        """Replace the crontab and reload supercronic if `text` changed and is valid."""
        digest = _digest(text)
        if digest == self.last_hash:
            return False
        tmp = self.dir / f"crontab.txt.{os.getpid()}.tmp"
        tmp.write_text(text)
        test = subprocess.run(
            ["supercronic", "-test", str(tmp)], capture_output=True, text=True
        )
        if test.returncode != 0:
            tmp.unlink(missing_ok=True)
            logger.error(
                f"rendered crontab is invalid, keeping the old one: {test.stderr[-500:]}"
            )
            return False
        os.replace(tmp, self.path)
        self.last_hash = digest
        if self.proc is not None:
            self.proc.send_signal(signal.SIGUSR2)
            logger.info("crontab changed, reloaded supercronic")
        return True

    def update(self) -> bool:
        """One poll. Returns True if the crontab was replaced."""
        try:
            text = self.compute()
        except psycopg.Error as e:
            logger.warning(f"cannot read schedules, keeping the current crontab: {e}")
            return False
        self.synced = True
        return self.install(text)

    def wait_seconds(self) -> int:
        return self.poll if self.synced else RETRY_SECONDS

    def start(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        if self.path.is_file():
            self.last_hash = _digest(self.path.read_text())
        try:
            self.update()
        except legacy.ImportBlocked:  # TODO(cron-legacy): fatal at startup
            raise
        except Exception:
            logger.exception("initial crontab update failed")
        if not self.path.is_file():
            text = jobs.render_crontab([], [])
            self.path.write_text(text)
            self.last_hash = _digest(text)
        self.heartbeat.touch()
        self.proc = subprocess.Popen(["supercronic", "-split-logs", str(self.path)])

    def run(self) -> int:
        stop = threading.Event()

        def on_term(signum, frame):
            stop.set()
            if self.proc is not None:
                self.proc.send_signal(signal.SIGTERM)

        signal.signal(signal.SIGTERM, on_term)
        signal.signal(signal.SIGINT, on_term)
        self.start()
        while not stop.wait(self.wait_seconds()):
            if self.proc.poll() is not None:
                return self.proc.returncode
            try:
                self.update()
            except legacy.ImportBlocked:  # TODO(cron-legacy): import still pending
                raise
            except Exception:
                logger.exception("crontab update failed")
            self.heartbeat.touch()
        return self.proc.wait()


@click.command()
@click.option(
    "--render-only",
    is_flag=True,
    help="Print the crontab rendered from the DB and exit (no import, no seeding).",
)
def main(render_only: bool):
    setup_logging(get_envvar("LOG_LEVEL", "INFO"))
    dsn = get_envvar("DSMDB_DSN")
    if render_only:
        click.echo(render_from_db(dsn), nl=False)
        return
    scheduler = Scheduler(
        dsn,
        os.environ.get("CRON_DIR", DEFAULT_CRON_DIR),
        # TODO(cron-legacy): remove with the legacy_path arg
        os.environ.get("CRON_LEGACY_CRONTAB", DEFAULT_LEGACY_CRONTAB),
        int(os.environ.get("CRON_SCHEDULER_POLL_INTERVAL_SECONDS", "60")),
    )
    sys.exit(scheduler.run())


if __name__ == "__main__":
    main()
