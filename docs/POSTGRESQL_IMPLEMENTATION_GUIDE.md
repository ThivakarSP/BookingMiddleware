# Running the booking platform with PostgreSQL

## Where a booking goes

A request reaches FastAPI. The router chooses the domain's BookingEngine, which selects a strategy from config/domains. Seat reservations count active seats, zones apply their configured capacity and overbooking percentage, inventory counts units per tier, and hotels compare stays for one room. A stay ending on the next guest's check-in date leaves the room available.

The strategy passes the caller's SQLAlchemy session to src/engine/state_store.py. A session represents one unit of database work. The state store checks availability and flushes the booking. Flushing sends SQL to PostgreSQL and assigns the booking UUID. The booking becomes visible to other connections when the router commits. A rollback undoes the insert and releases the transaction's locks.

The worker follows the same path after receiving a RabbitMQ message. It passes the requested quantity, batch, dates and idempotency key to the engine. Redis stores queue progress and rate-limit counters. PostgreSQL holds the booking records.

## Why two connections matter

Imagine two customers reserving an empty seat. A query using FOR UPDATE can lock each existing booking row. An empty seat has zero rows, so both queries could return immediately. A transaction-scoped advisory lock gives the seat a shared database identity before the first booking exists. Every cooperating writer for that seat asks PostgreSQL for the same lock. The second writer waits. Under READ COMMITTED its subsequent query sees the first writer's commit, or sees the seat free after rollback.

The normal creation order is idempotency key, domain/user when a per-user limit applies, then resource. A batch locks its resources in sorted order. User locks cover all resources within the domain. Otherwise a customer could submit simultaneous requests for different seats and pass both user-limit checks. Idempotency locks protect the second lookup so retries can retrieve the committed reservation.

Rescheduling starts with an unlocked read of the source. It locks source and destination in sorted order, then locks and refreshes the booking. It checks for a changed source and verifies destination capacity before moving the booking. Confirmation of an inactive booking by an administrator locks the user and resource and checks current capacity, including hotel overlap and inventory tier stock.

Resource locks use the existing PostgreSQL hashtext key. A hash collision can cause unrelated requests to wait. Row locks refresh a previously loaded booking so application decisions use the committed state. An exception propagates to the session owner, which rolls back and closes the session. SQLite uses the same models and strategy interface. PostgreSQL-only lock helpers inspect the bound session.

## Configuration and startup

Run commands from the repository root. Repository .env settings load when Python imports src. Explicit process variables take precedence. The host connects over localhost. Compose application services use the postgres service hostname and accept a separate CONTAINER_DATABASE_URL override. Keep local credentials in .env. The build context excludes it.

### Local API with Docker infrastructure

```powershell
.\venv\Scripts\Activate.ps1
pip install -e ".[postgres]"
docker compose up -d --wait postgres redis rabbitmq
python -m alembic upgrade head
python -m alembic current
python -m uvicorn src.gateway.api:app --host 127.0.0.1 --port 8001
```

For an existing installation, complete the data transfer and reconcile the old writers before starting the new API. The local API defaults to embedded workers. To run a separate worker, set `$env:EMBEDDED_WORKERS="false"` for the API and run `python -m src.workers.main` in a second terminal.

### Container deployment

```powershell
$env:API_PORT = "18082"
docker compose up -d --build api worker
docker compose ps
docker compose logs --tail 40 migrate
```

Compose runs Alembic before starting the API and workers. On this machine the active host API uses port 8001, and port 8000 serves another application. API_PORT selects the published Docker port. Use one set of booking consumers for the active environment. CONTAINER_RABBITMQ_URL and CONTAINER_REDIS_URL support isolated deployments. The API image includes compiled admin and customer frontends. PostgreSQL 16 uses its own postgres16_data volume. The earlier PostgreSQL 15 volume belongs to the older server version. Keep both volumes when stopping services with `docker compose stop`.

## Migrating data

Alembic creates the seven application tables and records revision 37d6ab14ce90 in alembic_version. It does not copy SQLite records. Use SQLite's backup API during a write freeze to include committed WAL contents. Keep the backup outside the repository with restricted access.

```powershell
python -m src.data.import_sqlite "C:\path\to\validated-backup.sqlite3"
```

The importer requires an empty migrated target, takes table locks, reads the backup in read-only mode, copies typed rows in foreign-key order and compares their complete contents. The entire destination import shares one transaction. A failed foreign key or data mismatch rolls it back. Per-table output reports comparisons inside that transaction. Treat only a successful process exit as completion. Never stamp a database to bypass a failed migration.

The inspected snapshot has five fraud-score references to absent bookings. For each, the importer records the fraud-score UUID and original booking UUID in legacy_fraud_booking_references, then imports the fraud score with a null booking_id. It compares both the archives and application records before commit. Recheck the source at cutover if the older API has accepted writes. Before PostgreSQL accepts writes, rollback consists of selecting the original SQLite URL and restarting the services. After it accepts writes, freeze writes and reconcile changes before switching back.

## Verifying behavior

```powershell
pytest tests/
python -m pytest tests/test_postgres_transactions.py -v
1..10 | ForEach-Object { python -m pytest tests/test_postgres_transactions.py -q; if ($LASTEXITCODE) { throw "Transaction test failed" } }
```

The tests open separate PostgreSQL sessions and verify distinct server process IDs. A barrier releases competing callers together. The rollback and row-refresh tests observe a real blocking relationship using pg_blocking_pids. Test domains are unique to each run. SQLite configurations skip the live tests. A PostgreSQL connection or schema failure fails the tests.

The existing verify_api.py and verify_queue.py scripts use temporary SQLite databases but publish real messages. Run them with a verification RabbitMQ virtual host and separate Redis database. Keep live consumers out of those queues. verify_fraud.py uses the selected database and should also use an isolated database.

For a running verification instance, configure the shell and instance to use the same dedicated Alembic-migrated PostgreSQL database named booking_verify_* and isolated queues. Run `python verify_postgres_platform.py http://127.0.0.1:18081`. The script creates test records and checks both frontend bundles, admin login, direct and queued quantity persistence and authenticated health. The admin health response includes database.dialect, database.status and service connectivity. A successful SQL query in the API is independent evidence that the running process selected PostgreSQL.

