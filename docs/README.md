# Documentation

Start with the [README](../README.md) for the synthetic reading desk. These
pages hold the detail behind the project overview.

| Area | Pages |
| --- | --- |
| Product and delivery | [Product contract](product-contract.md) · [Delivery plan](PLAN.md) |
| Development | [Local setup and tests](development.md) · [Development image](development-image.md) · [Disposable publication](disposable-publication.md) |
| Data pipeline | [Feed and article runtime](ingestion-runtime.md) · [Isolated retrieval proof](isolated-retrieval.md) · [Three-source proof](live-source-proof.md) · [Database roles](database-roles.md) |
| Interface | [Design dossier](../DESIGN.md) · [Design system](design-system.md) · [Admin reading desk](admin-reading-desk.md) |
| Operations and security | [Admin authentication](admin-auth.md) · [Security policy](../SECURITY.md) |
| Decisions | [Architecture decision records](adr/README.md) |

The database-backed publication exercise is separate from the database-free
Docker preview. Its browser smoke verifies publication state across restarts;
the delivery plan and progress ledger record the remaining exit checks.

## Disposable ingestion rehearsal

Run `uv run --locked --offline poe disposable-ingestion-rehearsal` from the
development checkout with Docker Compose, PostgreSQL 18 tools and GnuPG
installed. The tasks run in sequence so a failed ingestion check stops the
rehearsal before backup and restore. The ingestion fixture uses internal
Docker networks and synthetic source data. It checks each stopped worker's
image, privileges, mounts and bridge attachments, then rechecks the retriever
policy before starting that exact container. The backup step creates a
separate private PostgreSQL cluster and removes its encrypted archives on exit.
The final bind-mount check uses two network-disabled PostgreSQL 18.6
containers. It writes the encrypted archive through a host bind mount, removes
the source container and its volumes, then reads the archive through a
read-only mount and restores it into a clean container. Run this step on its
own with `uv run --locked --offline poe docker-bind-backup-rehearsal` after
the PostgreSQL image is available locally. An uncached Docker image build may
fetch its pinned dependencies.

This command verifies the disposable setup. Production enablement requires
evidence for the deployed network policy, private RPC identity, database grants,
and off-host recovery. See [isolated retrieval](isolated-retrieval.md) and
[encrypted recovery](disposable-publication.md#encrypted-backup-and-retention-rehearsal).
