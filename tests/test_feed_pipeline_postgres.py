"""Synthetic PostgreSQL proof of atomic and idempotent feed processing."""

import asyncio
import os
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, insert, select, text, update

from primary_signal.config import ProcessorSettings
from primary_signal.entrypoints.processor import ProcessorRuntime, build_feed_poll_handlers
from primary_signal.identity.urls import identify_url
from primary_signal.ingestion.feed_polls import FeedFetchResult
from primary_signal.ingestion.models import Article, ArticleUrl, FeedEntry, FeedPollRun
from primary_signal.jobs.catalogue import build_default_catalogue
from primary_signal.jobs.models import Job, JobAttempt
from primary_signal.jobs.repository import JobLease, JobRepository
from primary_signal.jobs.transactions import PreparedDatabaseCallback, TransactionalJobQueue
from primary_signal.retrieval.api import create_retriever_app
from primary_signal.retrieval.client import RetrieverClient
from primary_signal.sources.models import Feed, Source
from primary_signal.sources.scheduling import TransactionalFeedScheduler


class InterruptedPoll(RuntimeError):
    """Abort the commit after the real completion callback finishes its work."""


@pytest.mark.postgres
@pytest.mark.parametrize("item_count", [1, 105])
def test_scheduler_processor_retriever_pipeline_is_idempotent(
    monkeypatch: pytest.MonkeyPatch, item_count: int
) -> None:
    url = os.environ.get("PRIMARY_SIGNAL_TEST_DATABASE_URL")
    expected_role = os.environ.get("PRIMARY_SIGNAL_TEST_DATABASE_EXPECTED_ROLE")
    if not url or not expected_role:
        pytest.skip("set disposable PostgreSQL test database settings")

    engine: Engine = create_engine(url, hide_parameters=True)
    with engine.connect() as connection:
        assert str(connection.execute(text("SELECT current_database()")).scalar_one()).endswith(
            "_test"
        )
        assert connection.execute(text("SELECT current_user")).scalar_one() == expected_role
    monkeypatch.setenv("PRIMARY_SIGNAL_DATABASE_URL", url)
    monkeypatch.setenv("PRIMARY_SIGNAL_DATABASE_EXPECTED_ROLE", expected_role)
    command.upgrade(Config(Path(__file__).resolve().parents[1] / "alembic.ini"), "head")
    # Force PostgreSQL's generic-plan inference on the processor connection so
    # the first successor enqueue exercises it without waiting for auto-prepare.
    processor_engine = create_engine(
        url,
        hide_parameters=True,
        connect_args={"prepare_threshold": 0, "options": "-c plan_cache_mode=force_generic_plan"},
    )

    source_id, feed_id = uuid.uuid7(), uuid.uuid7()
    feed_url = f"https://feed.public.example/{feed_id}.xml"
    article_urls = [f"https://feed.public.example/notice/{feed_id}/{i}" for i in range(item_count)]
    identity = identify_url(feed_url)
    items = "".join(
        f"<item><guid>notice-{i}</guid><link>{article_url}</link>"
        f"<title>Example notice {i}</title></item>"
        for i, article_url in enumerate(article_urls)
    )
    body = f"<rss><channel>{items}</channel></rss>".encode()
    calls: list[tuple[str, str | None, str | None]] = []

    def fake_fetch(
        requested_url: str, etag: str | None, last_modified: str | None
    ) -> FeedFetchResult:
        calls.append((requested_url, etag, last_modified))
        return FeedFetchResult(200, feed_url, body, '"synthetic"', None)

    app = create_retriever_app(fetch=fake_fetch)

    def bridge(request: httpx.Request) -> httpx.Response:
        async def dispatch() -> httpx.Response:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://retriever.example.test",
            ) as client:
                response = await client.request(
                    request.method,
                    request.url.path,
                    headers=request.headers,
                    content=request.read(),
                )
                return httpx.Response(
                    response.status_code,
                    headers=response.headers,
                    stream=httpx.ByteStream(await response.aread()),
                )

        return asyncio.run(dispatch())

    catalogue = build_default_catalogue()
    scheduler = TransactionalFeedScheduler(engine, catalogue)
    queue = TransactionalJobQueue(processor_engine, catalogue)
    complete = queue.succeed
    interrupted: list[tuple[JobLease, PreparedDatabaseCallback]] = []
    rolled_back_articles: set[uuid.UUID] = set()

    def interrupt_once(
        lease: JobLease, *, on_success: PreparedDatabaseCallback | None = None
    ) -> None:
        assert on_success is not None

        def interrupt_after_discovery(connection: Connection, repository: JobRepository) -> None:
            on_success(connection, repository)
            rolled_back_articles.update(
                connection.scalars(select(Article.id).where(Article.source_id == source_id))
            )
            assert len(rolled_back_articles) == item_count
            raise InterruptedPoll("synthetic interruption before poll commit")

        interrupted.append((lease, on_success))
        complete(lease, on_success=interrupt_after_discovery)

    previous_poll_times: list[tuple[uuid.UUID, datetime | None]] = []
    try:
        with engine.begin() as connection:
            previous_poll_times = [
                (feed, poll_time)
                for feed, poll_time in connection.execute(select(Feed.id, Feed.next_poll_at))
            ]
            connection.execute(update(Feed).values(next_poll_at=None))
            connection.execute(
                insert(Source).values(
                    id=source_id,
                    source_key=f"pipeline-test-{source_id.hex}",
                    name="Synthetic source",
                    homepage_url="https://feed.public.example/",
                )
            )
            connection.execute(
                insert(Feed).values(
                    id=feed_id,
                    source_id=source_id,
                    name="Synthetic feed",
                    configured_url=feed_url,
                    normalized_url=identity.normalized_url,
                    url_hash=identity.url_hash,
                    url_normalization_version=identity.normalization_version,
                    next_poll_at=datetime.now(UTC) - timedelta(minutes=1),
                )
            )

        with RetrieverClient(
            "http://retriever.example.test", transport=httpx.MockTransport(bridge)
        ) as retriever:
            runtime = ProcessorRuntime(
                queue,
                build_feed_poll_handlers(processor_engine, retriever),
                ProcessorSettings(),
                threading.Event(),
            )
            for pass_number in (1, 2):
                if pass_number == 2:
                    with engine.begin() as connection:
                        connection.execute(
                            update(Feed)
                            .where(Feed.id == feed_id)
                            .values(next_poll_at=datetime.now(UTC) - timedelta(minutes=1))
                        )
                summary = scheduler.schedule_due(limit=1)
                assert (summary.selected, summary.enqueued) == (1, 1)
                # Other PostgreSQL tests can leave queued synthetic jobs behind.
                # Put this test's poll first without changing those jobs.
                with engine.begin() as connection:
                    connection.execute(
                        update(Job)
                        .where(
                            Job.job_type == "feeds.poll",
                            Job.deduplication_key == f"feed:{feed_id}",
                            Job.status == "queued",
                        )
                        .values(priority=100, run_after=datetime(1970, 1, 1, tzinfo=UTC))
                    )
                if pass_number == 1:
                    with monkeypatch.context() as failure:
                        failure.setattr(queue, "succeed", interrupt_once)
                        with pytest.raises(InterruptedPoll, match="before poll commit"):
                            runtime.run(once=True)

                    [(lease, callback)] = interrupted
                    with engine.connect() as connection:
                        assert connection.execute(
                            select(Job.status, Job.lease_token).where(Job.id == lease.job_id)
                        ).one() == ("running", lease.lease_token)
                        assert (
                            connection.scalar(
                                select(JobAttempt.status).where(JobAttempt.id == lease.attempt_id)
                            )
                            == "running"
                        )
                        for statement in (
                            select(FeedPollRun.id).where(FeedPollRun.feed_id == feed_id),
                            select(FeedEntry.id).where(FeedEntry.feed_id == feed_id),
                            select(Article.id).where(Article.source_id == source_id),
                            select(ArticleUrl.id).where(
                                ArticleUrl.article_id.in_(rolled_back_articles)
                            ),
                            select(Job.id).where(
                                Job.job_type == "articles.retrieve",
                                Job.deduplication_key.in_(
                                    f"article:{article_id}" for article_id in rolled_back_articles
                                ),
                            ),
                        ):
                            assert connection.scalars(statement).first() is None
                    complete(lease, on_success=callback)
                else:
                    runtime.run(once=True)

                with engine.connect() as connection:
                    poll_state = connection.execute(
                        select(Job.status, Job.last_error_code)
                        .where(
                            Job.job_type == "feeds.poll", Job.deduplication_key == f"feed:{feed_id}"
                        )
                        .order_by(Job.created_at.desc())
                        .limit(1)
                    ).one()
                    assert poll_state == ("succeeded", None), (poll_state, calls)
                    runs = connection.execute(
                        select(FeedPollRun.status, FeedPollRun.entries_discovered)
                        .where(FeedPollRun.feed_id == feed_id)
                        .order_by(FeedPollRun.started_at)
                    ).all()
                    assert len(runs) == pass_number
                    assert [status for status, _ in runs] == ["succeeded"] * pass_number
                    assert [discovered for _, discovered in runs] == [item_count] + [0] * (
                        pass_number - 1
                    )
                    entries = connection.execute(
                        select(FeedEntry.reported_url, FeedEntry.article_id).where(
                            FeedEntry.feed_id == feed_id
                        )
                    ).all()
                    assert len(entries) == item_count
                    assert {url for url, _ in entries} == set(article_urls)
                    article_ids = set(
                        connection.scalars(select(Article.id).where(Article.source_id == source_id))
                    )
                    assert len(article_ids) == item_count
                    assert {article_id for _, article_id in entries} == article_ids
                    urls = connection.execute(
                        select(ArticleUrl.normalized_url, ArticleUrl.article_id).where(
                            ArticleUrl.article_id.in_(article_ids)
                        )
                    ).all()
                    assert {(url, article_id) for url, article_id in urls} == set(entries)
                    keys = {f"article:{article_id}" for article_id in article_ids}
                    retrieval_jobs = connection.execute(
                        select(Job.deduplication_key, Job.status).where(
                            Job.job_type == "articles.retrieve", Job.deduplication_key.in_(keys)
                        )
                    ).all()
                    assert len(retrieval_jobs) == item_count
                    assert set(retrieval_jobs) == {(key, "queued") for key in keys}

        assert calls == [(feed_url, None, None), (feed_url, '"synthetic"', None)]
    finally:
        with engine.begin() as connection:
            # The poll and job ledgers are immutable. Keep this synthetic history
            # in the disposable database and prevent another scheduling pass.
            connection.execute(
                update(Feed).where(Feed.id == feed_id).values(enabled=False, next_poll_at=None)
            )
            for previous_id, next_poll_at in previous_poll_times:
                connection.execute(
                    update(Feed).where(Feed.id == previous_id).values(next_poll_at=next_poll_at)
                )
        engine.dispose()
        processor_engine.dispose()
