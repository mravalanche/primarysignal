import stat
from collections.abc import Mapping
from pathlib import Path

import pytest
from scripts import rehearse_docker_bind_backup as runner


@pytest.mark.parametrize("owned", (True, False))
def test_interrupted_create_cleans_only_verified_containers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, owned: bool
) -> None:
    identifier = "1" * 64
    captured: list[tuple[str, ...]] = []
    root_paths: list[Path] = []
    name = ""
    label = ""
    docker = ("/usr/bin/docker", "--host", "unix:///var/run/docker.sock")
    local_environment = {"DOCKER_HOST": "unix:///var/run/docker.sock", "PATH": "/usr/bin:/bin"}

    def local_context(root: Path) -> tuple[tuple[str, ...], dict[str, str]]:
        assert root.parent == Path("/tmp")  # noqa: S108 - checked fixture base, not a file write.
        assert stat.S_IMODE(root.stat().st_mode) == 0o700
        root_paths.append(root)
        return docker, local_environment

    def run(
        *command: str,
        environment: Mapping[str, str],
        data: bytes | None = None,
        pass_fds: tuple[int, ...] = (),
    ) -> bytes:
        nonlocal name, label
        assert data is None and not pass_fds
        assert "DOCKER_CONTEXT" not in environment
        captured.append(command)
        if command[0] == "/usr/bin/gpgconf":
            assert command[1:] == ("--homedir", str(root_paths[0] / "gpg"), "--kill", "gpg-agent")
            return b""
        assert command[: len(docker)] == docker
        args = command[len(docker) :]
        assert environment == local_environment
        if args[0] == "create":
            name = args[args.index("--name") + 1]
            label = args[args.index("--label") + 1]
            assert "--pull=never" in args and "--network=none" in args
            raise KeyboardInterrupt
        if args[0] == "ps":
            assert args[1:] == (
                "--all",
                "--no-trunc",
                "--filter",
                f"label={label}",
                "--format",
                "{{.ID}}",
            )
            return f"{identifier}\n".encode("ascii")
        if args[0] == "inspect":
            assert args[1:] == (
                "--type",
                "container",
                "--format",
                runner.OWNERSHIP_FORMAT,
                identifier,
            )
            token = label.split("=", 1)[1] if owned else "foreign"
            return f"{identifier} /{name} {token}\n".encode("ascii")
        assert owned and args == ("rm", "-fv", identifier)
        return b""

    monkeypatch.setenv("DOCKER_CONTEXT", "ambient-context")
    monkeypatch.setenv("TMPDIR", str(tmp_path / "alternate-scratch"))
    monkeypatch.setattr(runner, "local_docker_context", local_context)
    monkeypatch.setattr(runner, "run", run)
    if owned:
        with pytest.raises(KeyboardInterrupt):
            runner.exercise("/usr/bin/gpg", "/usr/bin/gpgconf")
    else:
        with pytest.raises(RuntimeError, match="ownership could not be verified"):
            runner.exercise("/usr/bin/gpg", "/usr/bin/gpgconf")
    assert captured[-1][0] == "/usr/bin/gpgconf"
    removals = [
        command[len(docker) :]
        for command in captured
        if command[: len(docker)] == docker and command[len(docker)] == "rm"
    ]
    assert removals == ([("rm", "-fv", identifier)] if owned else [])
    assert not root_paths[0].exists()


@pytest.mark.parametrize("output", (b"another-container", b"a" * 12, b"a" * 64 + b" b"))
def test_rejects_partial_or_ambiguous_container_ids(output: bytes) -> None:
    with pytest.raises(RuntimeError, match="invalid disposable container identifier"):
        runner.container_id(output)
