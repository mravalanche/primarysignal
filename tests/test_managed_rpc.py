"""Managed RPC requires explicit private, authenticated production settings."""

import ssl
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Engine

from primary_signal.entrypoints import processor, retriever
from primary_signal.retrieval.protocol import ARTICLE_FETCH_CAPABILITY
from primary_signal.retrieval.rpc_tls import managed_rpc_listener, managed_rpc_origin

# Entirely synthetic address used for validation and mocks only.
_PRIVATE_HOST = "10.255.255.2"
_PORT = 8765
_ORIGIN = f"https://{_PRIVATE_HOST}:{_PORT}"
_WORKER_ARGS = ("--once", "--queue", "retrieval", "--retriever-origin", _ORIGIN)
_SERVER_ARGS = ("--host", _PRIVATE_HOST, "--port", str(_PORT))
_MODE = "--allow-managed-rpc"


def test_managed_rpc_requires_canonical_explicit_private_endpoint() -> None:
    assert managed_rpc_listener(_PRIVATE_HOST, _PORT) == (_PRIVATE_HOST, _PORT)
    assert managed_rpc_origin(_ORIGIN) == _ORIGIN

    for host, port in (
        ("0.0.0.0", _PORT),  # noqa: S104 - rejected wildcard.
        ("127.0.0.1", _PORT),
        ("192.0.2.10", _PORT),
        ("203.0.113.2", _PORT),
        ("100.64.0.20", _PORT),
        ("169.254.0.4", _PORT),
        ("8.8.8.8", _PORT),
        ("fd00::12", _PORT),
        ("retriever.example.test", _PORT),
        ("010.255.255.2", _PORT),
        (_PRIVATE_HOST, 0),
        (_PRIVATE_HOST, "8765"),
        (_PRIVATE_HOST, True),
    ):
        with pytest.raises(ValueError):
            managed_rpc_listener(host, port)

    for origin in (
        _ORIGIN + "/",
        _ORIGIN + "?",
        _ORIGIN + "#",
        _ORIGIN + "/v1/ready",
        _ORIGIN + "\n",
        f"http://{_PRIVATE_HOST}:{_PORT}",
        f"https://worker@{_PRIVATE_HOST}:{_PORT}",
        f"https://{_PRIVATE_HOST}:0{_PORT}",
        f"https://{_PRIVATE_HOST}",
        f"https://192.0.2.10:{_PORT}",
    ):
        with pytest.raises(ValueError):
            managed_rpc_origin(origin)


@pytest.mark.parametrize("environment", [None, "development", "test"])
def test_managed_rpc_rejects_nonproduction_before_tls_or_resources(
    monkeypatch: pytest.MonkeyPatch, environment: str | None
) -> None:
    if environment is None:
        monkeypatch.delenv("PRIMARY_SIGNAL_ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", environment)
    client_context, server_context, engine, app = (MagicMock() for _ in range(4))
    monkeypatch.setattr(processor, "rpc_client_context", client_context)
    monkeypatch.setattr(retriever, "rpc_server_context", server_context)
    monkeypatch.setattr(processor, "create_database_engine", engine)
    monkeypatch.setattr(retriever, "create_retriever_app", app)

    with pytest.raises(SystemExit):
        processor.main((*_WORKER_ARGS, _MODE))
    with pytest.raises(SystemExit):
        retriever.main((*_SERVER_ARGS, _MODE))
    client_context.assert_not_called()
    server_context.assert_not_called()
    engine.assert_not_called()
    app.assert_not_called()


def test_production_without_managed_opt_in_keeps_startup_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", "production")
    engine, listener = MagicMock(), MagicMock()
    monkeypatch.setattr(processor, "create_database_engine", engine)
    monkeypatch.setattr(retriever.uvicorn, "run", listener)

    with pytest.raises(SystemExit):
        processor.main(_WORKER_ARGS)
    with pytest.raises(SystemExit):
        retriever.main(_SERVER_ARGS)
    with pytest.raises(SystemExit):
        processor.main((*_WORKER_ARGS, _MODE, "--allow-fixture-rpc-tls"))
    with pytest.raises(SystemExit):
        retriever.main((*_SERVER_ARGS, _MODE, "--allow-fixture-rpc"))
    engine.assert_not_called()
    listener.assert_not_called()


def test_production_worker_requires_explicit_database_role_before_tls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", "production")
    monkeypatch.delenv("PRIMARY_SIGNAL_DATABASE_EXPECTED_ROLE", raising=False)
    context, engine = MagicMock(), MagicMock()
    monkeypatch.setattr(processor, "rpc_client_context", context)
    monkeypatch.setattr(processor, "create_database_engine", engine)

    with pytest.raises(SystemExit):
        processor.main((*_WORKER_ARGS, _MODE))
    context.assert_not_called()
    engine.assert_not_called()


@pytest.mark.parametrize(
    "setting", ["PRIMARY_SIGNAL_DATABASE_URL", "PRIMARY_SIGNAL_DATABASE_URL_FILE"]
)
def test_managed_retriever_rejects_database_credentials_before_tls(
    monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", "production")
    monkeypatch.setenv(setting, "synthetic-placeholder")
    context, listener = MagicMock(), MagicMock()
    monkeypatch.setattr(retriever, "rpc_server_context", context)
    monkeypatch.setattr(retriever.uvicorn, "run", listener)

    with pytest.raises(SystemExit):
        retriever.main((*_SERVER_ARGS, _MODE))
    context.assert_not_called()
    listener.assert_not_called()


def test_managed_retriever_uses_exact_listener_and_scoped_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", "production")
    monkeypatch.delenv("PRIMARY_SIGNAL_DATABASE_URL", raising=False)
    monkeypatch.delenv("PRIMARY_SIGNAL_DATABASE_URL_FILE", raising=False)
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.verify_mode = ssl.CERT_REQUIRED
    monkeypatch.setattr(retriever, "rpc_server_context", lambda: server_context)
    run = MagicMock()
    monkeypatch.setattr(retriever.uvicorn, "run", run)

    retriever.main((*_SERVER_ARGS, _MODE))

    run.assert_called_once()
    options = run.call_args.kwargs
    assert options["host"] == _PRIVATE_HOST
    assert options["port"] == _PORT
    assert options["ssl_context_factory"](object(), MagicMock()) is server_context


def test_managed_processor_uses_verified_tls_and_exact_queue_before_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRIMARY_SIGNAL_ENVIRONMENT", "production")
    monkeypatch.setenv("PRIMARY_SIGNAL_DATABASE_EXPECTED_ROLE", "synthetic_article_worker")
    client_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    monkeypatch.setattr(processor, "rpc_client_context", lambda: client_context)
    monkeypatch.setattr(processor, "processor_database_settings", MagicMock())
    engine = MagicMock(spec=Engine)
    monkeypatch.setattr(processor, "create_database_engine", MagicMock(return_value=engine))
    client = MagicMock()
    client.__enter__.return_value = client
    client_factory = MagicMock(return_value=client)
    monkeypatch.setattr(processor, "RetrieverClient", client_factory)
    monkeypatch.setattr(processor, "build_article_retrieval_handlers", MagicMock())
    monkeypatch.setattr(processor, "run_with_engine", MagicMock())

    trace = MagicMock()
    trace.attach_mock(client.require_ready, "require_ready")
    trace.attach_mock(engine.connect, "connect")
    processor.main((*_WORKER_ARGS, _MODE))

    client_factory.assert_called_once_with(_ORIGIN, ssl_context=client_context)
    assert [call[0] for call in trace.mock_calls] == [
        "require_ready",
        "connect",
        "connect().__enter__",
        "connect().__exit__",
    ]
    client.require_ready.assert_called_once_with(ARTICLE_FETCH_CAPABILITY)
