# 0002. Keep SQLite; add Alembic with an idempotent baseline

Status: Accepted, 2026-12-01

## Context

The app stores everything in one SQLite file, `data/resume_screener.db`, next to the uploads. That
fits how it is used: one person, one machine, started by double-clicking `START.bat`, and the
data folder is copied by hand when a new version is unzipped.

Schema changes were handled by `create_all` plus a hand-written `_add_missing_columns` that added
any column the models had and the table lacked. Different releases had run different versions of
that top-up, so a database in the wild can have any subset of the columns. Those databases hold
real screenings and must upgrade in place without losing a row.

## Decision

- **Stay on SQLite.** Open it with `PRAGMA foreign_keys=ON` and `journal_mode=WAL`, so the results
  screen can read while the scoring worker writes.
- **Use Alembic for every schema change**, run from the app's lifespan (`upgrade_database`) on
  every start. There is no separate migration step for users to forget.
- **Make the baseline revision idempotent and frozen.** `0001_baseline` inspects the database: a
  missing table is created, an existing table only gets the baseline columns it lacks, and added
  columns get the default the old top-up would have produced (`status = 'draft'`,
  counters `0`). The column list is written out in the migration, not read from the models, so
  later model changes cannot alter what the baseline does. Its `downgrade` is a no-op: those
  tables predate the migrations.
- **Later revisions are ordinary migrations**: `0002_jobs` adds the jobs table; `0003_one_active_job`
  retires duplicate active jobs, then adds a partial unique index (see
  [0003](0003-durable-in-process-job-queue.md)).
- **Keep existing column names and stored values.** JSON columns keep names like
  `category_scores_json` and become typed `JSON` columns in the ORM (attribute `category_scores`);
  statuses stay the lowercase strings already stored. No data migration was needed.

## Consequences

- One code path for every database: fresh, created by the pre-migration app, or already migrated.
  Tests cover all three, using a legacy schema fixture, and check that the migrated schema matches
  the models (`compare_metadata`). A copy of a real user database was upgraded with row contents
  unchanged.
- WAL adds `-wal` and `-shm` files beside the database while the app runs. Copying only the `.db`
  file of a running app can miss recent writes, so the instructions for moving to a new version
  say to close the app (the `START.bat` window) before copying the data folder.
- SQLite cannot alter columns in place. `env.py` enables Alembic's batch mode, which rebuilds the
  table; a future migration of that kind must switch foreign keys off around the rebuild.
- The job claim uses `UPDATE ... RETURNING`, which needs SQLite 3.35 or newer. Python 3.11/3.12 on
  Windows and the Debian image ship newer versions.
- Concurrency is one writer at a time. For a single user that is not a limit worth engineering
  around.

## Alternatives considered

- **Postgres.** Better concurrency and real `ALTER TABLE`, but it is a second service to install
  and run, which breaks the double-click start for non-technical users.
- **Stamp, then upgrade.** Run the old column top-up once on databases without an
  `alembic_version` table, `alembic stamp` them at the baseline, then upgrade. Two code paths, and
  the top-up function would have to live forever. The idempotent baseline does the same job inside
  Alembic.
- **Keep `create_all` plus the top-up.** No history, no way to change a column or move data, and
  no test can say what schema a given database has.
