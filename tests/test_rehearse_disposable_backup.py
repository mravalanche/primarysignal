import os
import signal
from pathlib import Path

import pytest
from scripts import rehearse_disposable_backup as runner


def test_main_invokes_only_the_owned_rehearsal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGHOST", "admin.example.test")
    monkeypatch.setenv("PYTEST_ADDOPTS", "--collect-only")
    monkeypatch.setattr(runner, "require_tools", lambda: ("/usr/bin/gpg", "/usr/bin/gpgconf"))
    previous_handler = signal.getsignal(signal.SIGTERM)
    previous_directory = Path.cwd()

    def run_pytest(args: list[str]) -> int:
        assert args == ["-q", "--tb=short", "-p", "no:cacheprovider", runner.TEST]
        assert dict(os.environ) == {
            runner.OPT_IN: "true",
            "PATH": runner.TOOL_PATH,
            "LANG": "C.UTF-8",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        }
        assert Path.cwd() == runner.ROOT
        installed_handler = signal.getsignal(signal.SIGTERM)
        assert callable(installed_handler) and installed_handler is not previous_handler
        with pytest.raises(KeyboardInterrupt):
            installed_handler(signal.SIGTERM, None)
        return 1

    monkeypatch.setattr(pytest, "main", run_pytest)
    assert runner.main([]) == 1
    assert os.environ["PGHOST"] == "admin.example.test"
    assert os.environ["PYTEST_ADDOPTS"] == "--collect-only"
    assert Path.cwd() == previous_directory
    assert signal.getsignal(signal.SIGTERM) is previous_handler


@pytest.mark.parametrize(
    ("missing", "message"),
    [
        ("pg_restore", "install PostgreSQL 18 tools"),
        ("gpgconf", "install GnuPG with gpg and gpgconf"),
    ],
)
def test_required_tools_fail_closed(
    monkeypatch: pytest.MonkeyPatch, missing: str, message: str
) -> None:
    monkeypatch.setattr(runner.sys, "platform", "linux")
    monkeypatch.setattr(runner.os, "geteuid", lambda: 1000, raising=False)

    def which(program: str, *, path: str | None = None) -> str | None:
        name = Path(program).name
        if path is not None:
            assert path == runner.TOOL_PATH
        return None if name == missing else f"/usr/bin/{name}"

    monkeypatch.setattr(runner.shutil, "which", which)
    with pytest.raises(RuntimeError, match=message):
        runner.require_tools()


def test_cli_stops_before_running_pytest_when_tools_are_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def missing_tools() -> tuple[str, str]:
        raise RuntimeError("missing rehearsal dependency")

    def unexpected_run(_args: list[str]) -> int:
        pytest.fail("pytest ran without required tools")

    monkeypatch.setattr(runner, "require_tools", missing_tools)
    monkeypatch.setattr(pytest, "main", unexpected_run)
    with pytest.raises(SystemExit) as error:
        runner.main([])
    assert error.value.code == 2
    assert "missing rehearsal dependency" in capsys.readouterr().err
