# Booking load and recovery experiments

Run from the repository root on a Docker Desktop host. The harness targets loopback port 18841 and checks its Compose mapping. The load generator and containers share the host. It measures end-to-end HTTP latency, including client-side scheduling. These are single-host results for one Uvicorn process and two booking consumers. They are not a distributed capacity estimate.

The Compose override removes host infrastructure port mappings and the application's env_file. PostgreSQL uses a project-scoped named volume. Redis and RabbitMQ use separate containers and storage. The application image is built from the current source. The test-only limiter permits direct booking load from a single IP and queues repeated requests from the same actor. The normal reservation engine, locks, database, fraud filter, and queue implementation stay enabled.

## Reproduction

Use the dedicated project name below. Stop if this name or the port belongs to another deployment. Successful runs can coexist in the test database under unique key prefixes.

```powershell
$dc = @('compose','--env-file','evaluation/recovery/limits.env','-p','booking-recovery-1213a','-f','docker-compose.yml','-f','evaluation/recovery/compose.yml')
docker @dc build api
docker @dc up -d --no-build --wait api worker
.\venv\Scripts\python -u evaluation/recovery/run.py --load-only
```

The sustained phase schedules five POSTs per second for two minutes. The closed-loop stages run 1, 4, 12, 32 and 64 clients for 18 seconds each, allowing outstanding requests to finish or reach the 12-second client timeout. Reported throughput counts HTTP 200 acknowledgements per elapsed second. Percentiles are nearest-rank client latencies over all attempts, including failures and timeouts. A client timeout alone cannot establish whether the server committed.

Run the dependency tests from a healthy baseline. In the recorded campaign the saturated API required an explicit reset before proceeding; its unaided recovery time was not measured.

```powershell
docker @dc kill -s SIGKILL api
docker @dc start api
# Wait until http://127.0.0.1:18841/metrics responds successfully.
.\venv\Scripts\python -u evaluation/recovery/run.py --faults-only
.\venv\Scripts\python -u evaluation/recovery/inflight.py
.\venv\Scripts\python -u evaluation/recovery/audit.py
docker @dc stop
```

The fault tests use SIGKILL on the named service. Restart-to-success timings include the Compose invocation and client polling. PostgreSQL success means an idempotent booking retry committed. Worker success means the backlog reached reserved status. For RabbitMQ, the harness pauses the worker to establish a durable eight-message backlog, crashes the broker and immediately unpauses the worker. It measures whether processing resumes after the broker starts, allowing 30 seconds before an explicit worker restart. It separately tests a new queued write after recovery.

The in-flight test holds the same PostgreSQL advisory lock as the worker, observes a real blocked transaction via pg_blocking_pids, kills the worker before commit, releases the test lock, and verifies RabbitMQ redelivery and exactly one resulting database row. The audit compares every client receipt against its booking UUID across a second database crash.

## Recorded evidence

- `saturation-result.json` contains the first sustained run and the full saturation staircase.
- `fault-result.json` contains outage responses, measured restart times, seat contention, queue recovery, and database reconciliation.
- `inflight-result.json` contains the observed in-flight crash and redelivery result.
- `audit-result.json` contains the second sustained run and UUID-level crash-durability comparison.

The first run produced exactly 2,266 rows for 2,266 successful load responses, with 2,266 distinct idempotency keys and seat IDs, total quantity 2,266, and no orphan fraud-score references. The independent fault run reconciled 37 acknowledged bookings by UUID and recovered 17 queued messages. RabbitMQ recovery required operator intervention. The booking consumer awaits broker dequeue outside the per-message exception handler; investigate consumer task supervision and reconnect behavior before claiming autonomous recovery.

At saturation PostgreSQL showed 15 idle-in-transaction sessions and one active inspection query. This is consistent with default SQLAlchemy pool capacity and synchronous database work in an async booking handler that also awaits rate limiting. It is an observation and a diagnostic lead, not a measured attribution of all latency. The test suite intentionally keeps failures and timeouts visible.
