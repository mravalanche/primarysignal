"""One fixed RPC binding for isolated development and test fixtures.

This contract permits separate fixture namespaces. It does not verify network
policy or authorize production retrieval, and is never a retrieval-target rule.
"""

from typing import Final

from primary_signal.retrieval.rpc_tls import rpc_client_context, rpc_server_context

FIXTURE_RPC_HOST: Final = "192.0.2.10"
FIXTURE_RPC_PORT: Final = 8765
FIXTURE_RPC_ORIGIN: Final = "http://192.0.2.10:8765"
FIXTURE_RPC_TLS_ORIGIN: Final = "https://192.0.2.10:8765"
fixture_rpc_client_context = rpc_client_context
fixture_rpc_server_context = rpc_server_context


def fixture_rpc_listener(host: object, port: object) -> tuple[str, int]:
    """Require the exact explicit fixture listener without resolving a host."""
    if (
        type(host) is not str
        or host != FIXTURE_RPC_HOST
        or type(port) is not int
        or port != FIXTURE_RPC_PORT
    ):
        raise ValueError("fixture RPC requires its exact reserved listener and port")
    return FIXTURE_RPC_HOST, FIXTURE_RPC_PORT


def fixture_rpc_origin(value: object) -> str:
    """Require the canonical fixture origin, including its explicit fixed port."""
    if type(value) is not str or value != FIXTURE_RPC_ORIGIN:
        raise ValueError("fixture RPC requires its exact reserved HTTP origin")
    return FIXTURE_RPC_ORIGIN


def fixture_rpc_tls_origin(value: object) -> str:
    """Require the exact HTTPS spelling of the same reserved endpoint."""

    if type(value) is not str or value != FIXTURE_RPC_TLS_ORIGIN:
        raise ValueError("fixture TLS RPC requires its exact reserved HTTPS origin")
    return FIXTURE_RPC_TLS_ORIGIN
