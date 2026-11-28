"""Disposable PostgreSQL proof of the bounded text-only maintenance capability."""

import hashlib
import os
import secrets
import shutil
import subprocess
import tempfile
import uuid
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from scripts.bootstrap_test_database_roles import main as bootstrap_test_roles
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError

from primary_signal.entrypoints.retention_cleanup import run_batch
from primary_signal.ingestion.retention_cleanup import clear_expired_extracted_text
from primary_signal.ingestion.retention_inventory import list_retention_candidates
from primary_signal.jobs.catalogue import build_default_catalogue
from primary_signal.publication.decision_writer import PublicationDecisionWriter
from primary_signal.publication.models import PublicSource, PublicStory, StoryType, Topic
from primary_signal.publication.postgres_reader import PostgresStoryReader
from primary_signal.publication.writer import (
    DraftReference,
    OperatorDecision,
    PublicationWriter,
)
from primary_signal.sources.control import set_source_enabled
from primary_signal.sources.scheduling import ScheduleSummary, TransactionalFeedScheduler


def _insert_candidate(connection: Connection, *, age_days: int) -> tuple[uuid.UUID, uuid.UUID]:
    now = datetime.now(UTC)
    source_id, article_id, old_id, current_id = (uuid.uuid7() for _ in range(4))
    article_url = f"https://public.example/notice/{article_id}"
    connection.execute(
        text(
            "INSERT INTO primary_signal.sources(id,source_key,name,homepage_url) "
            "VALUES (:id,:key,'Synthetic source','https://public.example/')"
        ),
        {"id": source_id, "key": f"cleanup-{source_id.hex}"},
    )
    connection.execute(
        text(
            "INSERT INTO primary_signal.articles(id,source_id,first_seen_at,last_seen_at) "
            "VALUES (:id,:source,:now,:now)"
        ),
        {"id": article_id, "source": source_id, "now": now},
    )
    connection.execute(
        text(
            "INSERT INTO primary_signal.article_urls "
            "(id,article_id,original_url,normalized_url,normalized_url_hash,"
            "normalization_version,kind,first_seen_at,last_seen_at) "
            "VALUES (:id,:article,:url,:url,:digest,1,'submitted',:now,:now)"
        ),
        {
            "id": uuid.uuid7(),
            "article": article_id,
            "url": article_url,
            "digest": hashlib.sha256(article_url.encode()).hexdigest(),
            "now": now,
        },
    )
    for version_id in (old_id, current_id):
        attempt_id = uuid.uuid7()
        body = f"Synthetic body {version_id}"
        digest = hashlib.sha256(body.encode()).hexdigest()
        connection.execute(
            text(
                "INSERT INTO primary_signal.fetch_attempts "
                "(id,article_id,retrieval_strategy,requested_url,redirect_chain,status,started_at) "
                "VALUES (:id,:article,'direct_http',:url,"
                "'[]'::jsonb,'running',:now)"
            ),
            {"id": attempt_id, "article": article_id, "url": article_url, "now": now},
        )
        connection.execute(
            text(
                "INSERT INTO primary_signal.content_versions "
                "(id,article_id,origin_fetch_attempt_id,raw_response_hash,"
                "normalized_content_hash,normalization_version,extracted_text,"
                "extractor_name,extractor_version,fetched_at) "
                "VALUES (:id,:article,:attempt,:digest,:digest,1,:body,'synthetic','1',:now)"
            ),
            {
                "id": version_id,
                "article": article_id,
                "attempt": attempt_id,
                "digest": digest,
                "body": body,
                "now": now,
            },
        )
        connection.execute(
            text(
                "UPDATE primary_signal.fetch_attempts "
                "SET status='fetched',completed_at=:now,resulting_content_version_id=:version "
                "WHERE id=:attempt"
            ),
            {"now": now, "version": version_id, "attempt": attempt_id},
        )
    for version_id in (old_id, current_id):
        connection.execute(
            text(
                "UPDATE primary_signal.articles SET current_content_version_id=:version "
                "WHERE id=:article"
            ),
            {"version": version_id, "article": article_id},
        )
    connection.execute(
        text(
            "UPDATE primary_signal.content_version_retention SET superseded_at=:old "
            "WHERE content_version_id=:id"
        ),
        {"old": now - timedelta(days=age_days), "id": old_id},
    )
    return article_id, old_id


def _create_draft(
    writer: PublicationWriter, article_id: uuid.UUID, version_id: uuid.UUID
) -> tuple[uuid.UUID, uuid.UUID, str]:
    now = datetime.now(UTC)
    source = PublicSource(
        id="synthetic-source",
        title="Synthetic notice",
        publisher="Synthetic source",
        url=f"https://public.example/notice/{article_id}",
        first_published_at=now,
        is_primary=True,
    )
    story = PublicStory(
        slug=f"retention-{uuid.uuid7().hex}",
        headline="Synthetic notice",
        synthesis="Synthetic summary",
        why_it_matters="Synthetic relevance",
        primary_topic=Topic.SECURITY_ENGINEERING,
        story_type=StoryType.ADVISORY,
        first_reported_at=now,
        latest_material_update_at=now,
        source_count=1,
        sources=(source,),
    )
    return writer.create_draft(story, (DraftReference(source, article_id, version_id),))


@pytest.mark.postgres
def test_cleanup_clears_only_expired_unpublished_text(monkeypatch: pytest.MonkeyPatch) -> None:
    admin_url = os.environ.get("PRIMARY_SIGNAL_TEST_DATABASE_URL")
    role_url = os.environ.get("PRIMARY_SIGNAL_TEST_RETENTION_CLEANUP_DATABASE_URL")
    writer_url = os.environ.get("PRIMARY_SIGNAL_TEST_PUBLICATION_DATABASE_URL")
    decision_url = os.environ.get("PRIMARY_SIGNAL_TEST_PUBLICATION_DECISION_DATABASE_URL")
    expected_role = os.environ.get("PRIMARY_SIGNAL_TEST_DATABASE_EXPECTED_ROLE")
    if not admin_url or not role_url or not writer_url or not decision_url or not expected_role:
        if os.environ.get("PRIMARY_SIGNAL_REQUIRE_RESTRICTED_ROLE_TESTS") == "true":
            pytest.fail("CI requires restricted retention cleanup DSN")
        pytest.skip("set disposable PostgreSQL test database settings")
    admin = create_engine(admin_url, hide_parameters=True)
    maintenance = create_engine(role_url, hide_parameters=True)
    writer_engine = create_engine(writer_url, hide_parameters=True)
    decision_engine = create_engine(decision_url, hide_parameters=True)
    with admin.connect() as connection:
        assert str(connection.execute(text("SELECT current_database()")).scalar_one()).endswith(
            "_test"
        )
        assert connection.execute(text("SELECT current_user")).scalar_one() == expected_role
    monkeypatch.setenv("PRIMARY_SIGNAL_DATABASE_URL", admin_url)
    monkeypatch.setenv("PRIMARY_SIGNAL_DATABASE_EXPECTED_ROLE", expected_role)
    command.upgrade(Config(Path(__file__).resolve().parents[1] / "alembic.ini"), "head")
    try:
        with admin.begin() as connection:
            old_article, old_id = _insert_candidate(connection, age_days=91)
            _, recent_id = _insert_candidate(connection, age_days=89)
            protected_article, protected_id = _insert_candidate(connection, age_days=91)
            race_article, race_id = _insert_candidate(connection, age_days=91)
        writer = PublicationWriter(writer_engine, expected_role="publication_test")
        decider = PublicationDecisionWriter(
            decision_engine, expected_role="publication_decision_test"
        )
        old_story, old_revision, old_fingerprint = _create_draft(writer, old_article, old_id)
        protected_story, protected_revision, protected_fingerprint = _create_draft(
            writer, protected_article, protected_id
        )
        decision = OperatorDecision(actor="test-editor", reason="Reviewed synthetic evidence")
        decider.publish_reviewed(
            story_id=protected_story,
            revision_id=protected_revision,
            input_fingerprint=protected_fingerprint,
            expected_current_revision_id=None,
            decision=decision,
        )
        decider.suppress(
            story_id=protected_story,
            expected_current_revision_id=protected_revision,
            decision=decision,
        )
        with maintenance.connect() as connection:
            assert connection.execute(text("SELECT current_user")).scalar_one() == (
                "retention_cleanup_test"
            )
        with admin.connect() as connection:
            assert connection.execute(
                text(
                    "SELECT has_function_privilege('primary_signal_cap_retention_cleanup',"
                    "'primary_signal.clear_expired_extracted_text(integer)','EXECUTE')"
                )
            ).scalar_one()
            for role in ("processor_test", "public_test", "publication_decision_test"):
                assert not connection.execute(
                    text(
                        "SELECT has_function_privilege(:role,"
                        "'primary_signal.clear_expired_extracted_text(integer)','EXECUTE')"
                    ),
                    {"role": role},
                ).scalar_one()
            for table_name in ("content_versions", "articles", "story_revisions"):
                assert not connection.execute(
                    text(
                        "SELECT has_table_privilege('retention_cleanup_test',"
                        "'primary_signal.' || :table_name,'SELECT,UPDATE,DELETE')"
                    ),
                    {"table_name": table_name},
                ).scalar_one()
        for statement in (
            "SELECT extracted_text FROM primary_signal.content_versions WHERE false",
            "UPDATE primary_signal.content_versions SET extracted_text=NULL WHERE false",
            "SELECT id FROM primary_signal.articles WHERE false",
            "SELECT primary_signal.find_text_bearing_content_version("
            "'00000000-0000-0000-0000-000000000000',1,'x')",
        ):
            with pytest.raises(DBAPIError), maintenance.begin() as connection:
                connection.execute(text(statement))
        for limit in (0, 501):
            with (
                pytest.raises(ValueError, match="between 1 and 500"),
                maintenance.begin() as connection,
            ):
                clear_expired_extracted_text(connection, limit=limit)
        # Keep the cleared row inside a transaction that rolls back. Migration
        # round-trip tests later in the same CI database must still be able to
        # restore the former NOT NULL constraint.
        with admin.connect() as clearing:
            clearing.execute(text("SET LOCAL ROLE retention_cleanup_test"))
            # Use SQL here because the application wrapper correctly rejects
            # SET ROLE impersonation (session_user differs from current_user).
            assert tuple(
                clearing.execute(
                    text("SELECT primary_signal.clear_expired_extracted_text(1)")
                ).scalars()
            ) == (old_id,)
            clearing.execute(text("RESET ROLE"))
            assert clearing.execute(
                text(
                    "SELECT extracted_text IS NULL FROM primary_signal.content_versions WHERE id=:id"
                ),
                {"id": old_id},
            ).scalar_one()
            with pytest.raises(DBAPIError), clearing.begin_nested():
                clearing.execute(
                    text(
                        "SELECT primary_signal.publish_reviewed("
                        ":story,:revision,:fingerprint,NULL,:actor,:reason)"
                    ),
                    {
                        "story": old_story,
                        "revision": old_revision,
                        "fingerprint": old_fingerprint,
                        "actor": decision.actor,
                        "reason": decision.reason,
                    },
                )
            clearing.rollback()
        # Make this fixture ineligible before exercising a separate race.
        with admin.begin() as connection:
            connection.execute(
                text(
                    "UPDATE primary_signal.articles SET current_content_version_id=:version "
                    "WHERE id=:article"
                ),
                {"version": old_id, "article": old_article},
            )
        # A concurrent same-hash observation owns the article lock first. The
        # cleaner skips it without waiting or taking a version lock; making
        # that version current resets its retention clock.
        with admin.begin() as holding:
            holding.execute(
                text("SELECT id FROM primary_signal.articles WHERE id=:id FOR UPDATE"),
                {"id": race_article},
            )
            assert run_batch(maintenance, limit=500) == ()
            holding.execute(
                text(
                    "UPDATE primary_signal.articles SET current_content_version_id=:version "
                    "WHERE id=:article"
                ),
                {"version": race_id, "article": race_article},
            )
        with admin.begin() as connection:
            publishing_article, publishing_id = _insert_candidate(connection, age_days=91)
        publishing_story, publishing_revision, publishing_fingerprint = _create_draft(
            writer, publishing_article, publishing_id
        )
        # A publication's version share lock makes cleanup skip that row. The
        # publish transaction can then commit, and the historical reference
        # still protects the text after the lock is released.
        with admin.begin() as holding:
            holding.execute(
                text("SELECT id FROM primary_signal.content_versions WHERE id=:id FOR SHARE"),
                {"id": publishing_id},
            )
            assert run_batch(maintenance, limit=500) == ()
            decider.publish_reviewed(
                story_id=publishing_story,
                revision_id=publishing_revision,
                input_fingerprint=publishing_fingerprint,
                expected_current_revision_id=None,
                decision=decision,
            )
        with maintenance.begin() as connection:
            assert clear_expired_extracted_text(connection, limit=500) == ()
        with admin.connect() as connection:
            assert connection.execute(
                text(
                    "SELECT extracted_text IS NOT NULL FROM primary_signal.content_versions WHERE id=:id"
                ),
                {"id": old_id},
            ).scalar_one()
            assert connection.execute(
                text(
                    "SELECT extracted_text IS NOT NULL FROM primary_signal.content_versions WHERE id=:id"
                ),
                {"id": recent_id},
            ).scalar_one()
            assert connection.execute(
                text(
                    "SELECT extracted_text IS NOT NULL FROM primary_signal.content_versions WHERE id=:id"
                ),
                {"id": protected_id},
            ).scalar_one()
            assert connection.execute(
                text(
                    "SELECT extracted_text IS NOT NULL FROM primary_signal.content_versions WHERE id=:id"
                ),
                {"id": publishing_id},
            ).scalar_one()
            assert connection.execute(
                text(
                    "SELECT current_content_version_id = :old FROM primary_signal.articles "
                    "WHERE id=:article"
                ),
                {"old": old_id, "article": old_article},
            ).scalar_one()
            assert connection.execute(
                text(
                    "SELECT normalized_content_hash IS NOT NULL FROM primary_signal.content_versions WHERE id=:id"
                ),
                {"id": old_id},
            ).scalar_one()
    finally:
        admin.dispose()
        maintenance.dispose()
        writer_engine.dispose()
        decision_engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(
    os.getenv("PRIMARY_SIGNAL_RUN_BACKUP_REHEARSAL") != "true",
    reason="enable the standalone disposable backup rehearsal explicitly",
)
def test_encrypted_backup_rehearsal(monkeypatch: pytest.MonkeyPatch) -> None:
    pg_bin = Path("/usr/lib/postgresql/18/bin")
    tool_path = "/usr/bin:/bin"
    gpg = shutil.which("gpg", path=tool_path)
    gpgconf = shutil.which("gpgconf", path=tool_path)
    if (
        not gpg
        or not gpgconf
        or not all(
            (pg_bin / program).is_file()
            for program in ("initdb", "pg_ctl", "createdb", "pg_dump", "pg_restore")
        )
    ):
        pytest.fail("the backup rehearsal needs PostgreSQL 18 client and server tools and GnuPG")

    for key in os.environ.copy():
        if key.startswith(("PG", "PRIMARY_SIGNAL_DATABASE_")):
            monkeypatch.delenv(key)

    owner_role = "backup_owner_test"
    source_db = "backup_source_test"
    before_db = "backup_before_test"
    after_db = "backup_after_test"

    with tempfile.TemporaryDirectory(prefix="ps-backup-", dir="/tmp") as directory:
        root = Path(directory)
        data_dir = root / "data"
        gpg_home = root / "gpg"
        gpg_home.mkdir(mode=0o700)
        passfile = root / "pgpass"
        passfile.touch(mode=0o600)
        child_env = {
            "LANG": "C",
            "LC_ALL": "C",
            "PATH": tool_path,
            "PGPASSFILE": str(passfile),
            "PGCONNECT_TIMEOUT": "5",
        }
        passphrase = secrets.token_hex(32).encode("ascii") + b"\n"

        def postgres(program: str, *args: str, data: bytes | None = None) -> bytes:
            result = subprocess.run(  # noqa: S603 - fixed tools and owned local arguments.
                [str(pg_bin / program), *args],
                input=data,
                capture_output=True,
                env=child_env,
                cwd=root,
                timeout=40,
                check=False,
            )
            assert result.returncode == 0, f"disposable {program} failed"
            return result.stdout

        def encrypt_or_decrypt(operation: str, data: bytes) -> subprocess.CompletedProcess[bytes]:
            read_fd, write_fd = os.pipe()
            try:
                with os.fdopen(write_fd, "wb") as pipe:
                    pipe.write(passphrase)
                return subprocess.run(  # noqa: S603 - fixed tool and owned local arguments.
                    [
                        gpg,
                        "--no-options",
                        "--homedir",
                        str(gpg_home),
                        "--batch",
                        "--pinentry-mode",
                        "loopback",
                        "--passphrase-fd",
                        str(read_fd),
                        "--no-symkey-cache",
                        "--cipher-algo",
                        "AES256",
                        "--output",
                        "-",
                        operation,
                    ],
                    input=data,
                    capture_output=True,
                    env=child_env,
                    cwd=root,
                    pass_fds=(read_fd,),
                    timeout=40,
                    check=False,
                )
            finally:
                os.close(read_fd)

        def database_url(database: str, role: str) -> URL:
            return URL.create(
                "postgresql+psycopg",
                username=role,
                database=database,
                query={"host": directory, "passfile": str(passfile), "connect_timeout": "5"},
            )

        def connect_arguments(database: str) -> tuple[str, ...]:
            return ("-h", directory, "-U", owner_role, "--dbname", database)

        def backup(database: str, path: Path) -> None:
            dump = postgres("pg_dump", *connect_arguments(database), "--format=custom")
            encrypted = encrypt_or_decrypt("--symmetric", dump)
            assert encrypted.returncode == 0, "encryption of the synthetic archive failed"
            assert encrypted.stdout and not encrypted.stdout.startswith(b"PGDMP")
            path.write_bytes(encrypted.stdout)

        def restore(path: Path, database: str) -> None:
            decrypted = encrypt_or_decrypt("--decrypt", path.read_bytes())
            if decrypted.returncode != 0:
                raise RuntimeError("authentication of the synthetic archive failed")
            postgres(
                "pg_restore",
                *connect_arguments(database),
                "--single-transaction",
                "--exit-on-error",
                data=decrypted.stdout,
            )

        def stop_postgres() -> None:
            if (data_dir / "postmaster.pid").exists():
                postgres("pg_ctl", "-D", str(data_dir), "-m", "immediate", "-t", "15", "-w", "stop")

        def stop_gpg_agent() -> None:
            result = subprocess.run(  # noqa: S603 - fixture-owned agent home.
                [gpgconf, "--homedir", str(gpg_home), "--kill", "gpg-agent"],
                capture_output=True,
                env=child_env,
                cwd=root,
                timeout=10,
                check=False,
            )
            assert result.returncode == 0, "disposable GnuPG agent cleanup failed"

        postgres("initdb", "-D", str(data_dir), "-U", owner_role, "-A", "trust", "--encoding=UTF8")
        with ExitStack() as cleanup:
            cleanup.callback(stop_gpg_agent)
            cleanup.callback(stop_postgres)
            postgres(
                "pg_ctl",
                "-D",
                str(data_dir),
                "-l",
                str(root / "postgres.log"),
                "-o",
                f"-c listen_addresses='' -c unix_socket_directories={directory}",
                "-t",
                "20",
                "-w",
                "start",
            )
            for database in (source_db, before_db, after_db):
                postgres(
                    "createdb",
                    "-h",
                    directory,
                    "-U",
                    owner_role,
                    "--maintenance-db",
                    "postgres",
                    database,
                )

            def open_engine(database: str, role: str) -> Engine:
                engine = create_engine(database_url(database, role), hide_parameters=True)
                cleanup.callback(engine.dispose)
                with engine.connect() as connection:
                    assert connection.execute(
                        text("SELECT current_database(), current_user, inet_server_addr()")
                    ).one() == (database, role, None)
                return engine

            admin_url = database_url(source_db, owner_role).render_as_string(hide_password=False)
            for key, value in (
                ("PRIMARY_SIGNAL_TEST_DATABASE_URL", admin_url),
                ("PRIMARY_SIGNAL_DATABASE_URL", admin_url),
                ("PRIMARY_SIGNAL_DATABASE_EXPECTED_ROLE", owner_role),
            ):
                monkeypatch.setenv(key, value)
            bootstrap_test_roles()
            command.upgrade(Config(Path(__file__).resolve().parents[1] / "alembic.ini"), "head")
            source = open_engine(source_db, owner_role)
            with source.begin() as connection:
                old_article, old_version = _insert_candidate(connection, age_days=91)
                protected_article, protected_version = _insert_candidate(connection, age_days=91)
                source_id, source_key = connection.execute(
                    text(
                        "SELECT s.id, s.source_key FROM primary_signal.sources s "
                        "JOIN primary_signal.articles a ON a.source_id=s.id WHERE a.id=:id"
                    ),
                    {"id": old_article},
                ).one()
                feed_url = "https://public.example/synthetic-feed"
                connection.execute(
                    text(
                        "INSERT INTO primary_signal.feeds "
                        "(id, source_id, name, configured_url, normalized_url, url_hash,"
                        " url_normalization_version, next_poll_at) "
                        "VALUES (:id,:source,'Synthetic feed',:url,:url,:hash,1,now())"
                    ),
                    {
                        "id": uuid.uuid7(),
                        "source": source_id,
                        "url": feed_url,
                        "hash": hashlib.sha256(feed_url.encode()).hexdigest(),
                    },
                )

            controller = open_engine(source_db, "source_control_test")
            with controller.begin() as connection:
                pause = set_source_enabled(
                    connection, source_key, enabled=False, reason="Synthetic retention rehearsal"
                )
                assert pause.changed and pause.event_id is not None
            scheduler = TransactionalFeedScheduler(
                open_engine(source_db, "scheduler_test"), build_default_catalogue()
            )
            assert scheduler.schedule_due() == ScheduleSummary(0, 0, 0)

            writer = PublicationWriter(
                open_engine(source_db, "publication_test"), expected_role="publication_test"
            )
            decision_writer = PublicationDecisionWriter(
                open_engine(source_db, "publication_decision_test"),
                expected_role="publication_decision_test",
            )
            story_id, revision_id, fingerprint = _create_draft(
                writer, protected_article, protected_version
            )
            decision = OperatorDecision(actor="test-editor", reason="Synthetic backup rehearsal")
            decision_writer.publish_reviewed(
                story_id=story_id,
                revision_id=revision_id,
                input_fingerprint=fingerprint,
                expected_current_revision_id=None,
                decision=decision,
            )
            with source.connect() as connection:
                slug = connection.execute(
                    text("SELECT slug FROM primary_signal.stories WHERE id=:id"), {"id": story_id}
                ).scalar_one()
            public_reader = PostgresStoryReader(open_engine(source_db, "public_test"))
            assert public_reader.get_story(slug) is not None
            decision_writer.suppress(
                story_id=story_id, expected_current_revision_id=revision_id, decision=decision
            )

            def evidence(engine: Engine) -> tuple[object, ...]:
                with engine.connect() as connection:
                    return (
                        connection.execute(
                            text(
                                "SELECT id, normalized_content_hash FROM primary_signal.content_versions"
                                " ORDER BY id"
                            )
                        ).all(),
                        connection.execute(
                            text(
                                "SELECT id, to_status, actor, input_fingerprint FROM primary_signal.publication_events ORDER BY id"
                            )
                        ).all(),
                        connection.execute(
                            text(
                                "SELECT s.enabled, e.id, e.actor FROM primary_signal.sources s "
                                "JOIN primary_signal.source_state_events e ON e.source_id=s.id"
                            )
                        ).one(),
                        connection.execute(
                            text(
                                "SELECT id, current_content_version_id FROM primary_signal.articles ORDER BY id"
                            )
                        ).all(),
                    )

            original_evidence = evidence(source)
            assert original_evidence[2] == (False, pause.event_id, "source_control_test")
            before = root / "before.gpg"
            after = root / "after.gpg"
            with source.connect() as connection:
                assert [
                    row.content_version_id for row in list_retention_candidates(connection)
                ] == [old_version]
            backup(source_db, before)
            damaged = bytearray(before.read_bytes())
            damaged[-8] ^= 1
            damaged_archive = root / "damaged.gpg"
            damaged_archive.write_bytes(damaged)
            restored_before = open_engine(before_db, owner_role)
            with pytest.raises(
                RuntimeError, match="authentication of the synthetic archive failed"
            ):
                restore(damaged_archive, before_db)
            with restored_before.connect() as connection:
                assert connection.execute(
                    text("SELECT to_regnamespace('primary_signal') IS NULL")
                ).scalar_one()

            maintenance = open_engine(source_db, "retention_cleanup_test")
            assert run_batch(maintenance) == (str(old_version),)
            backup(source_db, after)

            def text_state(engine: Engine) -> tuple[bool, bool, bool]:
                with engine.connect() as connection:
                    row = connection.execute(
                        text(
                            "SELECT "
                            "(SELECT extracted_text IS NOT NULL FROM primary_signal.content_versions "
                            " WHERE id=:old), "
                            "(SELECT extracted_text IS NOT NULL FROM primary_signal.content_versions "
                            " WHERE id=:protected), "
                            "NOT EXISTS (SELECT 1 FROM primary_signal.articles a "
                            " JOIN primary_signal.content_versions v ON v.id=a.current_content_version_id "
                            " WHERE v.extracted_text IS NULL)"
                        ),
                        {"old": old_version, "protected": protected_version},
                    ).one()
                    return row[0], row[1], row[2]

            restore(before, before_db)
            assert text_state(restored_before) == (True, True, True)
            assert run_batch(open_engine(before_db, "retention_cleanup_test")) == (
                str(old_version),
            )
            restore(after, after_db)
            restored_after = open_engine(after_db, owner_role)
            for database, engine in ((before_db, restored_before), (after_db, restored_after)):
                assert text_state(engine) == (False, True, True)
                assert evidence(engine) == original_evidence
                with engine.connect() as connection:
                    assert list_retention_candidates(connection) == ()
                reader = PostgresStoryReader(open_engine(database, "public_test"))
                assert reader.get_story(slug) is None
                restored_scheduler = TransactionalFeedScheduler(
                    open_engine(database, "scheduler_test"), build_default_catalogue()
                )
                assert restored_scheduler.schedule_due() == ScheduleSummary(0, 0, 0)
