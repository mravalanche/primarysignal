"""Run the standalone synthetic PostgreSQL backup and retention rehearsal."""

import argparse
import os
import shutil
import signal
import sys
from collections.abc import Sequence
from contextlib import chdir
from pathlib import Path
from types import FrameType
from typing import NoReturn
from unittest.mock import patch

PG_BIN = Path("/usr/lib/postgresql/18/bin")
TOOL_PATH = "/usr/bin:/bin"
OPT_IN = "PRIMARY_SIGNAL_RUN_BACKUP_REHEARSAL"
POSTGRES_TOOLS = ("initdb", "pg_ctl", "createdb", "pg_dump", "pg_restore")
ROOT = Path(__file__).resolve().parents[1]
TEST = "tests/test_retention_cleanup_postgres.py::test_encrypted_backup_rehearsal"


def require_tools() -> tuple[str, str]:
    """Resolve only the developer VM's PostgreSQL and GnuPG tools."""
    if sys.platform != "linux" or os.geteuid() == 0:
        raise RuntimeError("use an unprivileged Linux account to run the backup rehearsal")
    missing = [name for name in POSTGRES_TOOLS if shutil.which(str(PG_BIN / name)) is None]
    if missing:
        raise RuntimeError("install PostgreSQL 18 tools before running the rehearsal")
    gpg = shutil.which("gpg", path=TOOL_PATH)
    gpgconf = shutil.which("gpgconf", path=TOOL_PATH)
    if not gpg or not gpgconf:
        raise RuntimeError("install GnuPG with gpg and gpgconf before running the rehearsal")
    return gpg, gpgconf


def _interrupt(_signal: int, _frame: FrameType | None) -> NoReturn:
    raise KeyboardInterrupt


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        require_tools()
    except RuntimeError as error:
        parser.error(str(error))
    try:
        import pytest
    except ModuleNotFoundError as error:
        if error.name != "pytest":
            raise
        parser.error("install the locked development environment before running the rehearsal")

    # Pytest runs in this dedicated process, so termination can unwind the
    # same fixture that owns the temporary cluster and encryption agent.
    environment = {
        OPT_IN: "true",
        "PATH": TOOL_PATH,
        "LANG": "C.UTF-8",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }
    with chdir(ROOT), patch.dict(os.environ, environment, clear=True):
        previous = signal.signal(signal.SIGTERM, _interrupt)
        try:
            return int(pytest.main(["-q", "--tb=short", "-p", "no:cacheprovider", TEST]))
        finally:
            signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    raise SystemExit(main())
