"""Run durable ingestion jobs with fenced leases and explicit handlers."""

import argparse
import ipaddress
import logging
import os
import random
import threading
import uuid
from collections.abc import Callable, Sequence
from typing import cast
from urllib.parse import urlsplit

from sqlalchemy import Engine

from primary_signal.config import ProcessorSettings, Settings
from primary_signal.db import DatabaseSettings, create_database_engine
from primary_signal.entrypoints.scheduler import is_transient_database_error, stopping_on_signals
from primary_signal.ingestion.article_handler import ArticleRetrievalHandler
from primary_signal.ingestion.feed_handler import FeedFetcher, FeedFetchError, PollFeedHandler
from primary_signal.jobs import (
    JobFailure,
    JobHandlerBinding,
    JobHandlers,
    JobLease,
    JobProcessingError,
    LostLease,
    TransactionalJobQueue,
    build_default_catalogue,
)
from primary_signal.observability import configure_logging, log_event, log_exception
from primary_signal.retrieval.client import RetrieverClient
from primary_signal.retrieval.fixture_rpc import (
    fixture_rpc_client_context,
    fixture_rpc_origin,
    fixture_rpc_tls_origin,
)
from primary_signal.retrieval.protocol import ARTICLE_FETCH_CAPABILITY, FEED_FETCH_CAPABILITY
from primary_signal.retrieval.rpc_tls import managed_rpc_origin, rpc_client_context

LOGGER = logging.getLogger(__name__)


def retry_delay(
    settings: ProcessorSettings, attempt: int, random_value: Callable[[], float]
) -> float:
    """Return capped exponential equal jitter for a one-based database retry."""

    if attempt < 1:
        raise ValueError("retry attempt must be positive")
    ceiling = min(
        settings.retry_initial_seconds * (2 ** min(attempt - 1, 16)),
        settings.retry_max_seconds,
    )
    sample = min(max(random_value(), 0.0), 1.0)
    return ceiling / 2 + ceiling / 2 * sample


class ProcessorRuntime:
    """Process one job at a time; finish only while its lease is still owned."""

    def __init__(
        self,
        queue: TransactionalJobQueue,
        handlers: JobHandlers,
        settings: ProcessorSettings,
        stop_event: threading.Event,
        *,
        queue_name: str = "ingestion",
        random_value: Callable[[], float] = random.random,
        worker_id: str | None = None,
    ) -> None:
        if queue_name not in ("ingestion", "retrieval"):
            raise ValueError("unsupported processor queue")
        handlers.require_complete_queue(queue_name)
        self._queue = queue
        self._handlers = handlers
        self._settings = settings
        self._stop_event = stop_event
        self._random_value = random_value
        self._worker_id = worker_id or f"processor:{uuid.uuid4()}"
        self._queue_name = queue_name

    def run(self, *, once: bool = False) -> None:
        failures = 0
        while not self._stop_event.is_set():
            try:
                self._queue.recover_expired(limit=self._settings.recovery_batch_size)
                lease = self._queue.claim(
                    queue=self._queue_name,
                    worker_id=self._worker_id,
                    lease_seconds=self._settings.lease_seconds,
                )
                if lease is not None:
                    self._process(lease)
            except Exception as exception:
                transient = is_transient_database_error(exception)
                if once or not transient:
                    log_exception(LOGGER, "processor.pass.failed", exception, result="fatal")
                    raise
                failures += 1
                delay = retry_delay(self._settings, failures, self._random_value)
                log_exception(
                    LOGGER,
                    "processor.pass.failed",
                    exception,
                    result="retry",
                    retry_attempt=failures,
                    retry_seconds=delay,
                )
                self._stop_event.wait(delay)
                continue
            failures = 0
            if once:
                return
            if lease is None:
                self._stop_event.wait(self._settings.poll_interval_seconds)

    def _process(self, lease: JobLease) -> None:
        handler = self._handlers.get(lease.job_type, lease.payload_version)
        heartbeat_stop = threading.Event()
        heartbeat_errors: list[Exception] = []

        def renew() -> None:
            while not heartbeat_stop.wait(self._settings.heartbeat_interval_seconds):
                try:
                    self._queue.heartbeat(lease, lease_seconds=self._settings.lease_seconds)
                except Exception as exception:
                    heartbeat_errors.append(exception)
                    return

        heartbeat = threading.Thread(target=renew, name="processor-heartbeat", daemon=True)
        heartbeat.start()
        callback = None
        handler_error: Exception | None = None
        try:
            callback = handler(lease)
        except Exception as exception:
            handler_error = exception
        finally:
            heartbeat_stop.set()
            heartbeat.join()

        if heartbeat_errors:
            if isinstance(heartbeat_errors[0], LostLease):
                log_event(
                    LOGGER, logging.WARNING, "processor.job.lease_lost", job_id=str(lease.job_id)
                )
                return
            raise heartbeat_errors[0]

        try:
            if handler_error is None:
                self._queue.succeed(lease, on_success=callback)
                log_event(LOGGER, logging.INFO, "processor.job.succeeded", job_id=str(lease.job_id))
            else:
                failure = (
                    handler_error.failure
                    if isinstance(handler_error, JobProcessingError)
                    else JobFailure(code="handler_error")
                )
                on_failure = (
                    handler_error.on_failure
                    if isinstance(handler_error, JobProcessingError)
                    else None
                )
                disposition = self._queue.fail(lease, failure, on_failure=on_failure)
                log_event(
                    LOGGER,
                    logging.WARNING,
                    "processor.job.failed",
                    job_id=str(lease.job_id),
                    error_code=failure.code,
                    result=disposition.status,
                )
        except LostLease:
            log_event(LOGGER, logging.WARNING, "processor.job.lease_lost", job_id=str(lease.job_id))


def processor_database_settings() -> DatabaseSettings:
    """Load processor credentials with a pool for work and lease renewal."""

    load_settings = cast(Callable[[], DatabaseSettings], DatabaseSettings)
    return load_settings().model_copy(
        update={"application_name": "primary_signal_processor", "pool_size": 2, "max_overflow": 0}
    )


def run_with_engine(
    engine: Engine,
    settings: ProcessorSettings,
    stop_event: threading.Event,
    handlers: JobHandlers,
    *,
    once: bool,
    queue_name: str = "ingestion",
) -> None:
    catalogue = build_default_catalogue()
    queue = TransactionalJobQueue(engine, catalogue)
    ProcessorRuntime(queue, handlers, settings, stop_event, queue_name=queue_name).run(once=once)


def build_feed_poll_handlers(engine: Engine, fetcher: FeedFetcher) -> JobHandlers:
    """Bind the feed queue to an injected retriever client for controlled runs."""

    handlers = JobHandlers(
        build_default_catalogue(),
        (JobHandlerBinding("feeds.poll", 1, PollFeedHandler(engine, fetcher)),),
    )
    handlers.require_complete_queue("ingestion")
    return handlers


def build_article_retrieval_handlers(engine: Engine, fetcher: RetrieverClient) -> JobHandlers:
    """Bind article retrieval without granting the processor direct web egress."""

    handlers = JobHandlers(
        build_default_catalogue(),
        (JobHandlerBinding("articles.retrieve", 1, ArticleRetrievalHandler(engine, fetcher)),),
    )
    handlers.require_complete_queue("retrieval")
    return handlers


def loopback_retriever_origin(value: str) -> str:
    """Accept only a literal local HTTP origin, without userinfo or a path."""

    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        address = ipaddress.ip_address(host or "")
        port = parsed.port
    except ValueError as error:
        raise argparse.ArgumentTypeError("retriever origin must use a loopback IP") from error
    if (
        parsed.scheme != "http"
        or not address.is_loopback
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or not port
        or value != f"http://{parsed.netloc}"
    ):
        raise argparse.ArgumentTypeError("retriever origin must be a loopback HTTP origin")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="process at most one job, then exit")
    parser.add_argument("--queue", choices=("ingestion", "retrieval"), required=True)
    parser.add_argument("--retriever-origin", required=True)
    opt_in = parser.add_mutually_exclusive_group()
    opt_in.add_argument("--allow-local-fetch", action="store_true")
    opt_in.add_argument("--allow-fixture-rpc", action="store_true")
    opt_in.add_argument("--allow-fixture-rpc-tls", action="store_true")
    opt_in.add_argument(
        "--allow-managed-rpc",
        action="store_true",
        help="Use a private mTLS origin after the deployment launcher verifies its policy",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    """Run one queue with an explicitly selected RPC profile."""

    parser = _parser()
    args = parser.parse_args(argv)
    if not (
        args.allow_local_fetch
        or args.allow_fixture_rpc
        or args.allow_fixture_rpc_tls
        or args.allow_managed_rpc
    ):
        parser.error("processor requires an explicit RPC opt-in")
    try:
        if args.allow_managed_rpc:
            origin = managed_rpc_origin(args.retriever_origin)
        elif args.allow_fixture_rpc_tls:
            origin = fixture_rpc_tls_origin(args.retriever_origin)
        elif args.allow_fixture_rpc:
            origin = fixture_rpc_origin(args.retriever_origin)
        else:
            origin = loopback_retriever_origin(args.retriever_origin)
    except (ValueError, argparse.ArgumentTypeError) as error:
        parser.error(str(error))
    configure_logging(level="INFO")
    engine: Engine | None = None
    exit_code = 0
    try:
        application_settings = Settings()
        raw_environment = os.environ.get("PRIMARY_SIGNAL_ENVIRONMENT")
        if args.allow_managed_rpc:
            if (
                raw_environment != "production"
                or application_settings.environment.value != "production"
            ):
                raise ValueError("managed RPC requires an explicit production environment")
            if not os.environ.get("PRIMARY_SIGNAL_DATABASE_EXPECTED_ROLE"):
                raise ValueError("managed RPC requires an explicit database role")
        elif raw_environment not in ("development", "test") or (
            application_settings.environment.value not in ("development", "test")
        ):
            raise ValueError("processor requires development or test environment")
        if args.allow_fixture_rpc_tls and (
            raw_environment != "test" or application_settings.environment.value != "test"
        ):
            raise ValueError("fixture RPC TLS requires an explicit test environment")
        ssl_context = None
        if args.allow_managed_rpc:
            ssl_context = rpc_client_context()
        elif args.allow_fixture_rpc_tls:
            ssl_context = fixture_rpc_client_context()
        settings = ProcessorSettings()
        configure_logging(level=application_settings.log_level.value)
        engine = create_database_engine(processor_database_settings())
        stop_event = threading.Event()
        client = (
            RetrieverClient(origin, ssl_context=ssl_context)
            if ssl_context is not None
            else RetrieverClient(origin)
        )
        with client as retriever:
            try:
                retriever.require_ready(
                    FEED_FETCH_CAPABILITY if args.queue == "ingestion" else ARTICLE_FETCH_CAPABILITY
                )
            except FeedFetchError as error:
                log_event(
                    LOGGER,
                    logging.ERROR,
                    "processor.retriever.unready",
                    error_code=error.code,
                )
                raise
            # Engine creation is lazy. Complete the role check on checkout
            # before binding handlers or starting queue recovery.
            with engine.connect():
                pass
            handlers = (
                build_feed_poll_handlers(engine, retriever)
                if args.queue == "ingestion"
                else build_article_retrieval_handlers(engine, retriever)
            )
            log_event(
                LOGGER,
                logging.INFO,
                "processor.started",
                queue=args.queue,
                result="once" if args.once else "continuous",
            )
            with stopping_on_signals(stop_event):
                run_with_engine(
                    engine,
                    settings,
                    stop_event,
                    handlers,
                    once=cast(bool, args.once),
                    queue_name=cast(str, args.queue),
                )
        log_event(LOGGER, logging.INFO, "processor.stopped", result="completed")
    except Exception as exception:
        log_exception(LOGGER, "processor.failed", exception, result="fatal")
        exit_code = 1
    finally:
        if engine is not None:
            try:
                engine.dispose()
            except Exception as exception:
                log_exception(LOGGER, "processor.dispose.failed", exception, result="fatal")
                exit_code = 1
    if exit_code:
        raise SystemExit(exit_code)


if __name__ == "__main__":  # pragma: no cover - exercised through console scripts
    main()
