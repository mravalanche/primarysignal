"""Mint short-lived TLS identities for disposable isolated retrieval fixtures."""

import os
import shutil
import stat
import subprocess
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

OPENSSL = Path("/usr/bin/openssl")
FIXTURE_SERVER_IP = "192.0.2.10"
_RFC1918 = (IPv4Network("10.0.0.0/8"), IPv4Network("172.16.0.0/12"), IPv4Network("192.168.0.0/16"))
CONFIG = """[req]
distinguished_name = subject

[subject]

[authority]
basicConstraints = critical,CA:TRUE,pathlen:0
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash

[server]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,serverAuth
subjectAltName = IP:{server_ip}
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid

[worker]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,clientAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
"""


@dataclass(frozen=True, slots=True)
class IsolatedRetrievalTLS:
    server_ca: Path
    client_ca: Path
    server_certificate: Path
    server_key: Path
    feed_certificate: Path
    feed_key: Path
    article_certificate: Path
    article_key: Path


def _openssl(config: Path, *arguments: str) -> None:
    try:
        result = subprocess.run(  # noqa: S603 - fixed executable, owned fixture arguments.
            [str(OPENSSL), *arguments],
            env={"PATH": "/usr/bin:/bin", "LANG": "C", "OPENSSL_CONF": str(config)},
            cwd=config.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        raise RuntimeError("synthetic retrieval TLS provisioning failed") from None
    if result.returncode:
        raise RuntimeError("synthetic retrieval TLS provisioning failed")


def _authority(config: Path, name: str, certificate: Path, key: Path) -> None:
    _openssl(
        config,
        "req",
        "-new",
        "-x509",
        "-batch",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-noenc",
        "-sha256",
        "-days",
        "1",
        "-extensions",
        "authority",
        "-subj",
        f"/CN={name}",
        "-out",
        str(certificate),
        "-keyout",
        str(key),
    )


def _leaf(
    config: Path,
    subject: str,
    certificate: Path,
    key: Path,
    *,
    authority: Path,
    authority_key: Path,
    extensions: str,
    serial: str,
) -> None:
    request = config.parent / f"{certificate.stem}.csr"
    _openssl(
        config,
        "req",
        "-new",
        "-batch",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-noenc",
        "-subj",
        f"/CN={subject}",
        "-out",
        str(request),
        "-keyout",
        str(key),
    )
    _openssl(
        config,
        "x509",
        "-req",
        "-in",
        str(request),
        "-CA",
        str(authority),
        "-CAkey",
        str(authority_key),
        "-set_serial",
        serial,
        "-sha256",
        "-days",
        "1",
        "-extfile",
        str(config),
        "-extensions",
        extensions,
        "-out",
        str(certificate),
    )


def provision_isolated_retrieval_tls(
    directory: Path, *, server_ip: str = FIXTURE_SERVER_IP
) -> IsolatedRetrievalTLS:
    """Create scratch TLS identities with the reserved or an RFC1918 server address."""
    invalid_ip = "retrieval TLS server IP must be canonical RFC1918 or the reserved fixture address"
    try:
        address = IPv4Address(server_ip)
    except ValueError:
        raise ValueError(invalid_ip) from None
    if str(address) != server_ip or (
        server_ip != FIXTURE_SERVER_IP and not any(address in subnet for subnet in _RFC1918)
    ):
        raise ValueError(invalid_ip)
    if not directory.is_absolute():
        raise ValueError("retrieval TLS fixture path must be absolute")
    parent = directory.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid() or parent.st_mode & 0o077:
        raise ValueError("retrieval TLS fixture requires an owned, private parent directory")

    with ExitStack() as cleanup:
        directory.mkdir(mode=0o700)
        cleanup.callback(shutil.rmtree, directory)
        paths = IsolatedRetrievalTLS(
            server_ca=directory / "server-ca.pem",
            client_ca=directory / "client-ca.pem",
            server_certificate=directory / "server.pem",
            server_key=directory / "server.key",
            feed_certificate=directory / "feed.pem",
            feed_key=directory / "feed.key",
            article_certificate=directory / "article.pem",
            article_key=directory / "article.key",
        )
        with tempfile.TemporaryDirectory(prefix=".authority-", dir=directory) as private_directory:
            private = Path(private_directory)
            config = private / "openssl.cnf"
            config.write_text(CONFIG.format(server_ip=server_ip), encoding="ascii")
            server_ca_key = private / "server-ca.key"
            client_ca_key = private / "client-ca.key"
            _authority(config, "Primary Signal synthetic server CA", paths.server_ca, server_ca_key)
            _authority(config, "Primary Signal synthetic client CA", paths.client_ca, client_ca_key)
            _leaf(
                config,
                "Primary Signal synthetic retriever",
                paths.server_certificate,
                paths.server_key,
                authority=paths.server_ca,
                authority_key=server_ca_key,
                extensions="server",
                serial="1",
            )
            _leaf(
                config,
                "feed",
                paths.feed_certificate,
                paths.feed_key,
                authority=paths.client_ca,
                authority_key=client_ca_key,
                extensions="worker",
                serial="1",
            )
            _leaf(
                config,
                "article",
                paths.article_certificate,
                paths.article_key,
                authority=paths.client_ca,
                authority_key=client_ca_key,
                extensions="worker",
                serial="2",
            )
        # The private parent remains the host access boundary. Each container
        # mounts only its own individual files read-only and runs as UID 10001.
        for path in directory.iterdir():
            path.chmod(0o444)
        cleanup.pop_all()
        return paths
