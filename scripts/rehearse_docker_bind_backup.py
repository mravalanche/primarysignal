"""Restore a synthetic PostgreSQL backup from an encrypted Docker bind mount."""

import argparse
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import uuid
from collections.abc import Generator, Mapping
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import monotonic, sleep
from types import FrameType
from typing import NoReturn

from scripts.publication_smoke_fixture import local_docker_context

IMAGE = "postgres:18.6"
DATABASE = "bind_backup_test"
ARCHIVE = "/archive/backup.gpg"
EXPECTED = b"synthetic-bind-backup\n"
OWNERSHIP_LABEL = "org.primarysignal.disposable-bind-backup"
OWNERSHIP_FORMAT = '{{.Id}} {{.Name}} {{index .Config.Labels "' + OWNERSHIP_LABEL + '"}}'


def run(
    *command: str,
    environment: Mapping[str, str],
    data: bytes | None = None,
    pass_fds: tuple[int, ...] = (),
) -> bytes:
    result = subprocess.run(  # noqa: S603 - fixed tools and owned fixture arguments.
        command,
        input=data,
        capture_output=True,
        pass_fds=pass_fds,
        env=environment,
        timeout=45,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("disposable command failed")
    return result.stdout


def container_id(output: bytes) -> str:
    identifier = output.strip()
    if re.fullmatch(rb"[0-9a-f]{64}", identifier) is None:
        raise RuntimeError("invalid disposable container identifier")
    return identifier.decode("ascii")


@contextmanager
def defer_interrupts() -> Generator[None]:
    # Finish resource creation before an interrupt can trigger cleanup.
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def exercise(gpg: str, gpgconf: str) -> None:
    prefix = "ps-bind-" + uuid.uuid4().hex
    source_name, destination_name = prefix + "-source", prefix + "-restore"
    names = frozenset((source_name, destination_name))
    passphrase = secrets.token_hex(32).encode() + b"\n"
    gpg_environment = {"PATH": os.defpath, "LANG": "C"}

    with tempfile.TemporaryDirectory(prefix="ps-bind-backup-", dir="/tmp") as directory:
        root = Path(directory)
        docker, docker_environment = local_docker_context(root)
        store, home = root / "archive", root / "gpg"
        store.mkdir(mode=0o700)
        home.mkdir(mode=0o700)
        mount = f"type=bind,source={store},target=/archive"

        def docker_run(*args: str, data: bytes | None = None) -> bytes:
            return run(*docker, *args, environment=docker_environment, data=data)

        def pg(container: str, *args: str, data: bytes | None = None) -> bytes:
            return docker_run("exec", "-i", container, *args, data=data)

        def check_owner(identifier: str, expected_name: str | None = None) -> None:
            actual = docker_run(
                "inspect", "--type", "container", "--format", OWNERSHIP_FORMAT, identifier
            ).strip()
            expected = names if expected_name is None else (expected_name,)
            if actual not in {
                f"{identifier} /{name} {prefix}".encode("ascii") for name in expected
            }:
                raise RuntimeError("disposable container ownership could not be verified")

        def remove(identifier: str) -> None:
            check_owner(identifier)
            docker_run("rm", "-fv", identifier)

        def remove_remaining() -> None:
            output = docker_run(
                "ps",
                "--all",
                "--no-trunc",
                "--filter",
                f"label={OWNERSHIP_LABEL}={prefix}",
                "--format",
                "{{.ID}}",
            )
            with ExitStack() as pending:
                for row in output.splitlines():
                    pending.callback(remove, container_id(row))

        def start(name: str, archive_mount: str) -> str:
            with defer_interrupts():
                identifier = container_id(
                    docker_run(
                        "create",
                        "--name",
                        name,
                        "--label",
                        f"{OWNERSHIP_LABEL}={prefix}",
                        "--pull=never",
                        "--network=none",
                        "--security-opt",
                        "no-new-privileges",
                        "--mount",
                        archive_mount,
                        "-e",
                        "POSTGRES_HOST_AUTH_METHOD=trust",
                        "-e",
                        f"POSTGRES_DB={DATABASE}",
                        IMAGE,
                        "-c",
                        "listen_addresses=",
                    )
                )
                check_owner(identifier, name)
            docker_run("start", identifier)
            deadline = monotonic() + 35
            while monotonic() < deadline:
                try:
                    if pg(identifier, "cat", "/proc/1/comm") != b"postgres\n":
                        sleep(0.25)
                        continue
                    pg(identifier, "pg_isready", "-U", "postgres", "-d", DATABASE)
                    if (
                        pg(
                            identifier,
                            "psql",
                            "-XAt",
                            "-U",
                            "postgres",
                            "-d",
                            DATABASE,
                            "-c",
                            "SELECT inet_server_addr() IS NULL",
                        )
                        == b"t\n"
                    ):
                        return identifier
                except RuntimeError:
                    sleep(0.25)
            raise RuntimeError("disposable PostgreSQL did not become ready")

        def crypt(operation: str, data: bytes) -> bytes:
            fd, writer = os.pipe()
            try:
                with os.fdopen(writer, "wb") as stream:
                    stream.write(passphrase)
                return run(
                    gpg,
                    "--no-options",
                    "--homedir",
                    str(home),
                    "--batch",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase-fd",
                    str(fd),
                    "--no-symkey-cache",
                    "--cipher-algo",
                    "AES256",
                    "--output",
                    "-",
                    operation,
                    environment=gpg_environment,
                    data=data,
                    pass_fds=(fd,),
                )
            finally:
                os.close(fd)

        try:
            source = start(source_name, mount)
            pg(
                source,
                "psql",
                "-X",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-d",
                DATABASE,
                data=b"CREATE TABLE rehearsal (value text); INSERT INTO rehearsal VALUES ('synthetic-bind-backup');",
            )
            dump = pg(source, "pg_dump", "-U", "postgres", "-d", DATABASE, "--format=custom")
            encrypted = crypt("--symmetric", dump)
            if not encrypted or encrypted.startswith(b"PGDMP"):
                raise RuntimeError("expected encrypted backup")
            docker_run(
                "exec",
                "-i",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                source,
                "sh",
                "-c",
                "umask 077; cat > /archive/backup.gpg",
                data=encrypted,
            )
            remove(source)
            if (store / "backup.gpg").read_bytes() != encrypted:
                raise RuntimeError("archive did not survive source removal")
            destination = start(destination_name, mount + ",readonly")
            mode = docker_run(
                "inspect",
                "--format",
                '{{range .Mounts}}{{if eq .Destination "/archive"}}{{.RW}}{{end}}{{end}}',
                destination,
            )
            if mode.strip() != b"false":
                raise RuntimeError("restore archive mount is not read-only")
            restored = pg(destination, "cat", ARCHIVE)
            damaged = bytearray(restored)
            damaged[-1] ^= 1
            try:
                crypt("--decrypt", bytes(damaged))
            except RuntimeError:
                pass
            else:
                raise RuntimeError("damaged archive passed authentication")
            pg(
                destination,
                "pg_restore",
                "-U",
                "postgres",
                "-d",
                DATABASE,
                "--single-transaction",
                "--exit-on-error",
                data=crypt("--decrypt", restored),
            )
            result = pg(
                destination,
                "psql",
                "-XAt",
                "-U",
                "postgres",
                "-d",
                DATABASE,
                "-c",
                "SELECT value FROM rehearsal",
            )
            if result != EXPECTED:
                raise RuntimeError("restored contents did not match")
        finally:
            with defer_interrupts(), ExitStack() as cleanup:
                cleanup.callback(
                    run,
                    gpgconf,
                    "--homedir",
                    str(home),
                    "--kill",
                    "gpg-agent",
                    environment=gpg_environment,
                )
                cleanup.callback(remove_remaining)


def _interrupt(_signal: int, _frame: FrameType | None) -> NoReturn:
    raise KeyboardInterrupt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    gpg, gpgconf = (shutil.which(name, path=os.defpath) for name in ("gpg", "gpgconf"))
    if not gpg or not gpgconf:
        parser.error("install Docker, GnuPG and gpgconf before running the rehearsal")
    previous = signal.signal(signal.SIGTERM, _interrupt)
    try:
        exercise(gpg, gpgconf)
    except KeyboardInterrupt:
        parser.exit(130, "Bind-mount backup rehearsal interrupted.\n")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"Bind-mount backup rehearsal failed ({type(error).__name__}).\n")
    finally:
        signal.signal(signal.SIGTERM, previous)
    print("Encrypted bind-mount backup survived removal and restored into a clean container.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
