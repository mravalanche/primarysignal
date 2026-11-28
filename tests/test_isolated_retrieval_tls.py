import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from scripts import isolated_retrieval_tls
from scripts.isolated_retrieval_tls import OPENSSL, provision_isolated_retrieval_tls


def _openssl(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603 - fixed tool and owned fixture arguments.
        [str(OPENSSL), *args],
        capture_output=True,
        env={"PATH": "/usr/bin:/bin", "LANG": "C"},
        timeout=15,
        check=False,
    )


def _verify(certificate: Path, authority: Path, purpose: str, *options: str) -> bool:
    return (
        _openssl(
            "verify",
            "-no-CApath",
            "-no-CAstore",
            "-CAfile",
            str(authority),
            "-purpose",
            purpose,
            *options,
            str(certificate),
        ).returncode
        == 0
    )


@pytest.fixture
def private_tls_path(tmp_path: Path) -> Iterator[Path]:
    with TemporaryDirectory(dir=tmp_path) as parent:
        yield Path(parent) / "tls"


@pytest.mark.skipif(not OPENSSL.is_file(), reason="fixture provisioning needs OpenSSL")
def test_local_tls_has_separate_roots_and_role_keys(private_tls_path: Path) -> None:
    fixture = provision_isolated_retrieval_tls(private_tls_path)
    directory = fixture.server_ca.parent
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    expected_files = {
        "server-ca.pem",
        "client-ca.pem",
        "server.pem",
        "server.key",
        "feed.pem",
        "feed.key",
        "article.pem",
        "article.key",
    }
    assert {path.name for path in directory.iterdir()} == expected_files
    assert all(stat.S_IMODE((directory / name).stat().st_mode) == 0o444 for name in expected_files)

    assert _verify(
        fixture.server_certificate, fixture.server_ca, "sslserver", "-verify_ip", "192.0.2.10"
    )
    assert not _verify(
        fixture.server_certificate, fixture.server_ca, "sslserver", "-verify_ip", "192.0.2.11"
    )
    assert not _verify(fixture.server_certificate, fixture.server_ca, "sslclient")
    assert not _verify(fixture.server_certificate, fixture.client_ca, "sslserver")

    keys: set[bytes] = set()
    for role, certificate, key in (
        ("feed", fixture.feed_certificate, fixture.feed_key),
        ("article", fixture.article_certificate, fixture.article_key),
    ):
        assert _verify(certificate, fixture.client_ca, "sslclient")
        assert not _verify(certificate, fixture.client_ca, "sslserver")
        assert not _verify(certificate, fixture.server_ca, "sslclient")
        subject = _openssl(
            "x509", "-in", str(certificate), "-noout", "-subject", "-nameopt", "RFC2253"
        )
        assert subject.returncode == 0
        assert subject.stdout.strip() == f"subject=CN={role}".encode("ascii")
        key_public = _openssl("pkey", "-in", str(key), "-pubout")
        assert key_public.returncode == 0
        certificate_public = _openssl("x509", "-in", str(certificate), "-noout", "-pubkey")
        assert certificate_public.returncode == 0
        assert key_public.stdout == certificate_public.stdout
        keys.add(key_public.stdout)
    assert len(keys) == 2


def test_fixture_requires_a_private_parent_and_fresh_target(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="absolute"):
        provision_isolated_retrieval_tls(Path("relative-tls"))
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o755)
    with pytest.raises(ValueError, match="owned, private"):
        provision_isolated_retrieval_tls(shared / "tls")
    target = tmp_path / "existing"
    target.mkdir(mode=0o700)
    sentinel = target / "keep"
    sentinel.write_text("synthetic", encoding="ascii")
    with pytest.raises(FileExistsError):
        provision_isolated_retrieval_tls(target)
    assert sentinel.read_text(encoding="ascii") == "synthetic"


def test_provisioning_failure_discards_the_owned_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(isolated_retrieval_tls, "OPENSSL", tmp_path / "missing-openssl")
    target = tmp_path / "tls"
    with pytest.raises(RuntimeError, match="synthetic retrieval TLS provisioning failed"):
        provision_isolated_retrieval_tls(target)
    assert not target.exists()


@pytest.mark.skipif(not OPENSSL.is_file(), reason="fixture provisioning needs OpenSSL")
@pytest.mark.parametrize("server_ip", ("10.3.2.15", "172.31.20.10", "192.168.30.20"))
def test_local_tls_server_has_one_exact_private_ip_san(
    private_tls_path: Path, server_ip: str
) -> None:
    fixture = provision_isolated_retrieval_tls(private_tls_path, server_ip=server_ip)
    assert _verify(
        fixture.server_certificate, fixture.server_ca, "sslserver", "-verify_ip", server_ip
    )
    assert not _verify(
        fixture.server_certificate, fixture.server_ca, "sslserver", "-verify_ip", "192.0.2.10"
    )
    alternate_names = _openssl(
        "x509", "-in", str(fixture.server_certificate), "-noout", "-ext", "subjectAltName"
    )
    assert alternate_names.returncode == 0
    assert alternate_names.stdout.splitlines()[-1].strip() == f"IP Address:{server_ip}".encode(
        "ascii"
    )


@pytest.mark.parametrize(
    "server_ip",
    (
        "127.0.0.1",
        "169.254.1.17",
        "100.64.5.20",
        "192.0.2.11",
        "172.15.1.1",
        "172.32.1.1",
        "198.51.100.1",
        "192.168.001.1",
        "10.0.0.1 ",
        "IPv4:10.0.0.1",
        "fd00::1",
        "8.8.8.8",
        "10.0.0.1\nDNS:other.example",
    ),
)
def test_local_tls_rejects_out_of_scope_or_noncanonical_ips(
    private_tls_path: Path, server_ip: str
) -> None:
    with pytest.raises(ValueError, match="must be canonical RFC1918"):
        provision_isolated_retrieval_tls(private_tls_path, server_ip=server_ip)
    assert not private_tls_path.exists()
