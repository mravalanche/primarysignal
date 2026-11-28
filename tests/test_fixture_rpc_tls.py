"""The authenticated fixture keeps the existing fixed test-only RPC boundary."""

import ssl
import uuid
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from sqlalchemy import Engine

from primary_signal.entrypoints import processor, retriever
from primary_signal.ingestion.feed_handler import FeedFetchError
from primary_signal.ingestion.feed_polls import FeedPollTarget
from primary_signal.retrieval.client import RetrieverClient
from primary_signal.retrieval.fixture_rpc import (
    FIXTURE_RPC_HOST,
    FIXTURE_RPC_PORT,
    FIXTURE_RPC_TLS_ORIGIN,
    fixture_rpc_client_context,
    fixture_rpc_server_context,
    fixture_rpc_tls_origin,
)
from primary_signal.retrieval.protocol import FEED_FETCH_CAPABILITY

_PROCESSOR_ARGS = (
    "--once",
    "--queue",
    "ingestion",
    "--retriever-origin",
    FIXTURE_RPC_TLS_ORIGIN,
    "--allow-fixture-rpc-tls",
)
_RETRIEVER_ARGS = (
    "--allow-fixture-rpc-tls",
    "--host",
    FIXTURE_RPC_HOST,
    "--port",
    str(FIXTURE_RPC_PORT),
)
_CLIENT_FILES = (
    "PRIMARY_SIGNAL_PROCESSOR_RPC_CA_FILE",
    "PRIMARY_SIGNAL_PROCESSOR_RPC_CERT_FILE",
    "PRIMARY_SIGNAL_PROCESSOR_RPC_KEY_FILE",
)
_SERVER_FILES = (
    "PRIMARY_SIGNAL_RETRIEVER_RPC_CLIENT_CA_FILE",
    "PRIMARY_SIGNAL_RETRIEVER_RPC_CERT_FILE",
    "PRIMARY_SIGNAL_RETRIEVER_RPC_KEY_FILE",
)


def test_fixture_tls_accepts_only_canonical_https_origin() -> None:
    assert fixture_rpc_tls_origin(FIXTURE_RPC_TLS_ORIGIN) == "https://192.0.2.10:8765"
    for invalid in (
        "http://192.0.2.10:8765",
        "https://192.0.2.10:8765/",
        "https://192.0.2.10.:8765",
        "https://192.0.2.11:8765",
        "https://192.0.2.10:443",
        "https://worker@192.0.2.10:8765",
    ):
        with pytest.raises(ValueError):
            fixture_rpc_tls_origin(invalid)


@pytest.mark.parametrize("environment", [None, "development", "production"])
def test_fixture_tls_requires_explicit_test_environment_before_resources(
    monkeypatch: pytest.MonkeyPatch, environment: str | None
) -> None:
    if environment is None:
        monkeypatch.delenv("PRIMARY_SIGNAL_ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", environment)
    client_context, server_context, engine, app = (MagicMock() for _ in range(4))
    monkeypatch.setattr(processor, "fixture_rpc_client_context", client_context)
    monkeypatch.setattr(retriever, "fixture_rpc_server_context", server_context)
    monkeypatch.setattr(processor, "create_database_engine", engine)
    monkeypatch.setattr(retriever, "create_retriever_app", app)

    with pytest.raises(SystemExit):
        processor.main(_PROCESSOR_ARGS)
    with pytest.raises(SystemExit):
        retriever.main(_RETRIEVER_ARGS)

    client_context.assert_not_called()
    server_context.assert_not_called()
    engine.assert_not_called()
    app.assert_not_called()


def test_missing_tls_material_stops_both_entrypoints_before_resources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", "test")
    for variable in (*_CLIENT_FILES, *_SERVER_FILES):
        monkeypatch.delenv(variable, raising=False)
    engine, app = MagicMock(), MagicMock()
    monkeypatch.setattr(processor, "create_database_engine", engine)
    monkeypatch.setattr(retriever, "create_retriever_app", app)

    with pytest.raises(SystemExit):
        processor.main(_PROCESSOR_ARGS)
    with pytest.raises(SystemExit):
        retriever.main(_RETRIEVER_ARGS)

    engine.assert_not_called()
    app.assert_not_called()


def test_malformed_tls_material_uses_generic_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    material = tmp_path / "fixture-credential.pem"
    material.write_text("synthetic invalid PEM")
    for variable in (*_CLIENT_FILES, *_SERVER_FILES):
        monkeypatch.setenv(variable, str(material))

    with pytest.raises(ValueError, match=r"^RPC client TLS material could not be loaded$"):
        fixture_rpc_client_context()
    with pytest.raises(ValueError, match=r"^RPC server TLS material could not be loaded$"):
        fixture_rpc_server_context()


def test_fixture_retriever_installs_the_verified_server_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", "test")
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.verify_mode = ssl.CERT_REQUIRED
    monkeypatch.setattr(retriever, "fixture_rpc_server_context", lambda: server_context)
    run = MagicMock()
    monkeypatch.setattr(retriever.uvicorn, "run", run)

    retriever.main(_RETRIEVER_ARGS)

    run.assert_called_once()
    options = run.call_args.kwargs
    assert options["host"] == FIXTURE_RPC_HOST
    assert options["port"] == FIXTURE_RPC_PORT
    default = MagicMock()
    assert options["ssl_context_factory"](object(), default) is server_context
    default.assert_not_called()


def test_fixture_processor_uses_the_verified_client_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", "test")
    client_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    monkeypatch.setattr(processor, "fixture_rpc_client_context", lambda: client_context)
    monkeypatch.setattr(processor, "processor_database_settings", MagicMock())
    engine = MagicMock(spec=Engine)
    monkeypatch.setattr(processor, "create_database_engine", MagicMock(return_value=engine))
    client = MagicMock()
    client.__enter__.return_value = client
    client_factory = MagicMock(return_value=client)
    monkeypatch.setattr(processor, "RetrieverClient", client_factory)
    monkeypatch.setattr(processor, "build_feed_poll_handlers", MagicMock())
    monkeypatch.setattr(processor, "run_with_engine", MagicMock())

    processor.main(_PROCESSOR_ARGS)

    client_factory.assert_called_once_with(FIXTURE_RPC_TLS_ORIGIN, ssl_context=client_context)
    client.require_ready.assert_called_once_with(FEED_FETCH_CAPABILITY)
    engine.connect.assert_called_once_with()


def test_explicit_client_context_rejects_insecure_transport_combinations() -> None:
    verified = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    unverified = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    unverified.check_hostname = False
    with pytest.raises(ValueError):
        RetrieverClient(FIXTURE_RPC_TLS_ORIGIN, ssl_context=unverified)
    with pytest.raises(ValueError):
        RetrieverClient("http://192.0.2.10:8765", ssl_context=verified)
    with pytest.raises(ValueError):
        RetrieverClient(
            FIXTURE_RPC_TLS_ORIGIN,
            ssl_context=verified,
            transport=httpx.MockTransport(MagicMock()),
        )


def test_tls_alerts_are_bounded_dependency_errors_for_readiness_and_fetch() -> None:
    def reject(_request: httpx.Request) -> httpx.Response:
        # TLS 1.3 alerts can escape the asynchronous backend as raw SSLErrors
        # after a peer initially accepted the connection.
        raise ssl.SSLError("synthetic TLS alert")

    transport = httpx.MockTransport(reject)
    target = FeedPollTarget(uuid.uuid4(), "https://advisory.example.test/feed", None, None)
    with RetrieverClient(
        FIXTURE_RPC_TLS_ORIGIN,
        transport=transport,
        readiness_transport=transport,
    ) as client:
        with pytest.raises(FeedFetchError) as ready_error:
            client.require_ready(FEED_FETCH_CAPABILITY)
        with pytest.raises(FeedFetchError) as fetch_error:
            client.fetch(target)
    assert ready_error.value.code == "dependency_unavailable"
    assert fetch_error.value.code == "dependency_unavailable"
