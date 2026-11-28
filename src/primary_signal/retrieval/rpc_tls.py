"""Authenticated RPC transport for isolated fixtures and managed deployments."""

import ipaddress
import os
import ssl
import stat
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit

_MAX_TLS_FILE_BYTES: Final = 1024 * 1024
_PRIVATE_IPV4_NETWORKS: Final = tuple(
    ipaddress.IPv4Network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


def managed_rpc_listener(host: object, port: object) -> tuple[str, int]:
    """Require an explicitly configured, canonical private IPv4 endpoint."""

    if type(host) is str and type(port) is int and 1 <= port <= 65535:
        try:
            address = ipaddress.IPv4Address(host)
        except ipaddress.AddressValueError:
            pass
        else:
            if str(address) == host and any(
                address in network for network in _PRIVATE_IPV4_NETWORKS
            ):
                return host, port
    raise ValueError("managed RPC requires an explicit private IPv4 address and port")


def managed_rpc_origin(value: object) -> str:
    """Require one exact HTTPS origin and an IP certificate identity."""

    if type(value) is str:
        try:
            parsed = urlsplit(value)
            host, port = managed_rpc_listener(parsed.hostname, parsed.port)
        except ValueError:
            pass
        else:
            if value == f"https://{host}:{port}":
                return value
    raise ValueError("managed RPC requires a canonical private IPv4 HTTPS origin")


def _tls_file(variable: str) -> str:
    path = Path(os.environ.get(variable, ""))
    if path.is_absolute():
        try:
            file = path.lstat()
        except OSError:
            pass
        else:
            if stat.S_ISREG(file.st_mode) and 0 < file.st_size <= _MAX_TLS_FILE_BYTES:
                return str(path)
    raise ValueError("RPC TLS requires bounded regular credential files")


def rpc_client_context() -> ssl.SSLContext:
    """Verify the exact IP identity against the explicit retriever CA."""

    ca = _tls_file("PRIMARY_SIGNAL_PROCESSOR_RPC_CA_FILE")
    cert = _tls_file("PRIMARY_SIGNAL_PROCESSOR_RPC_CERT_FILE")
    key = _tls_file("PRIMARY_SIGNAL_PROCESSOR_RPC_KEY_FILE")
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.hostname_checks_common_name = False
        context.load_verify_locations(cafile=ca)
        context.load_cert_chain(cert, key, password=b"")
    except OSError:
        raise ValueError("RPC client TLS material could not be loaded") from None
    return context


def rpc_server_context() -> ssl.SSLContext:
    """Require worker certificates anchored to the explicit worker CA."""

    ca = _tls_file("PRIMARY_SIGNAL_RETRIEVER_RPC_CLIENT_CA_FILE")
    cert = _tls_file("PRIMARY_SIGNAL_RETRIEVER_RPC_CERT_FILE")
    key = _tls_file("PRIMARY_SIGNAL_RETRIEVER_RPC_KEY_FILE")
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(cafile=ca)
        context.load_cert_chain(cert, key, password=b"")
    except OSError:
        raise ValueError("RPC server TLS material could not be loaded") from None
    return context
