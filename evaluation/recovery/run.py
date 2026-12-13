"""Run only against the dedicated Compose deployment. Execute from the repo root."""
import asyncio
from collections import Counter
import json
import math
from pathlib import Path
import subprocess
import sys
import time
import uuid

import httpx

PROJECT = "booking-recovery-1213a"
DC = ["docker", "compose", "--env-file", "evaluation/recovery/limits.env", "-p", PROJECT,
      "-f", "docker-compose.yml", "-f", "evaluation/recovery/compose.yml"]
BASE = "http://127.0.0.1:18841"
RUN = "LT" + uuid.uuid4().hex[:10].upper()
results = {"run": RUN, "phases": [], "faults": {}}
accepted = {}
attempts = set()
queued = {}


def command(*args):
    return subprocess.check_output(DC + list(args), text=True, timeout=60).strip()


def sql(query):
    return command("exec", "-T", "postgres", "psql", "-U", "booking", "-d", "booking_middleware",
                   "-XAt", "-v", "ON_ERROR_STOP=1", "-c", query)


def emit(record):
    print(json.dumps(record), flush=True)
    Path("evaluation/recovery/latest.json").write_text(json.dumps(results, indent=2))
    Path("evaluation/recovery/" + RUN + "-receipts.json").write_text(json.dumps(accepted))


def percentile(samples, p):
    return round(sorted(samples)[math.ceil(len(samples)*p)-1], 2)


async def reserve(client, key=None, actor=None, resource=None):
    key = key or RUN + uuid.uuid4().hex
    attempts.add(key)
    try:
        response = await client.post("/api/v1/bookings",
            json={"domain":"seat_booking", "resource_id":resource or f"A-{uuid.uuid4().int}"},
            headers={"X-User-Id": actor or key, "Idempotency-Key":key})
    except httpx.RequestError as exc:
        return type(exc).__name__
    if response.status_code == 200:
        bid = response.json()["id"]
        if key in accepted:
            assert accepted[key] == bid
        accepted[key] = bid
    elif response.status_code == 202:
        queued[key] = response.json()["message_id"]
    return str(response.status_code)


async def phase(client, label, duration, concurrency, pace=None):
    start = time.perf_counter()
    samples, counts = [], Counter()
    async def lane():
        scheduled = start
        while time.perf_counter() < start + duration:
            t = time.perf_counter()
            status = await reserve(client)
            counts[status] += 1
            samples.append(1000*(time.perf_counter()-t))
            if pace:
                scheduled += 1/pace
                await asyncio.sleep(max(0, scheduled-time.perf_counter()))
    await asyncio.gather(*(lane() for _ in range(concurrency)))
    elapsed = time.perf_counter()-start
    record = dict(label=label, seconds=round(elapsed,2), concurrency=concurrency,
                  counts=dict(counts), committed_rps=round(counts["200"]/elapsed,2),
                  p50_ms=percentile(samples,.5), p95_ms=percentile(samples,.95),
                  p99_ms=percentile(samples,.99))
    results["phases"].append(record)
    emit(record)


async def drain(client, keys, deadline=60):
    remaining = set(keys)
    until = time.perf_counter()+deadline
    while remaining and time.perf_counter()<until:
        for key in list(remaining):
            r = await client.get("/api/v1/queue/"+queued[key])
            if r.status_code == 200 and r.json().get("status")=="reserved":
                accepted[key]=r.json()["booking_id"]
                remaining.remove(key)
            elif r.status_code==200 and r.json().get("status","").startswith("failed"):
                raise AssertionError(r.json()["status"])
        if remaining:
            await asyncio.sleep(.1)
    return remaining


async def faults(client):
    for name in ("postgres","worker","rabbitmq"):
        bus = name != "postgres"
        if name=="rabbitmq":
            command("pause","worker")  # establish a known backlog across broker loss
        if name=="worker":
            command("kill","-s","SIGKILL","worker")
        actor=RUN+uuid.uuid4().hex
        keys=[]
        if bus:
            # Distinct actors prevent fraud velocity rules from masking queue behavior.
            for i in range(8):
                user=actor+str(i)
                assert await reserve(client,actor=user)=="200"
                key=RUN+uuid.uuid4().hex
                assert await reserve(client,key,user)=="202"
                keys.append(key)
        if name!="worker":
            command("kill","-s","SIGKILL",name)
        if name=="rabbitmq":
            command("unpause","worker")
        outage_start=time.perf_counter()
        failed_key=RUN+uuid.uuid4().hex
        probe=await reserve(client,failed_key,actor+"0" if name=="rabbitmq" else None)
        await asyncio.sleep(3)
        t=time.perf_counter()
        command("start",name)
        intervention = False
        if bus:
            pending=await drain(client,keys,deadline=30)
            if pending and name=="rabbitmq":
                intervention = True
                command("restart","worker")
                pending=await drain(client,pending)
            if pending:
                raise RuntimeError(f"{name}: {len(pending)} queued messages still unresolved")
        else:
            while await reserve(client,failed_key)!="200":
                if time.perf_counter()-t>60:raise TimeoutError("database recovery")
                await asyncio.sleep(.2)
        recovery=time.perf_counter()-t
        if name=="rabbitmq":
            assert await reserve(client,failed_key,actor+"0")=="202"
            assert not await drain(client,[failed_key])
        record=dict(outage_probe=probe,worker_restart_required=intervention,queued_before_recovery=len(keys),restart_to_success_s=round(recovery,3),
                    outage_to_success_s=round(time.perf_counter()-outage_start,3))
        results["faults"][name]=record
        emit({name:record})


async def main():
    # Confirm that load, fault commands and SQL checks refer to the same isolated stack.
    assert command("port","api","8000")=="127.0.0.1:18841"
    for service in ("postgres","rabbitmq","worker","api"):
        cid=command("ps","-q",service)
        project=subprocess.check_output(["docker","inspect","-f",
            '{{index .Config.Labels "com.docker.compose.project"}}',cid],text=True).strip()
        assert project==PROJECT
    async with httpx.AsyncClient(base_url=BASE,trust_env=False,timeout=12,
                                 limits=httpx.Limits(max_connections=96,max_keepalive_connections=96)) as client:
        if "--faults-only" not in sys.argv:
            await phase(client,"sustained",120,1,pace=5)
            for lanes in (1,4,12,32,64):
                await phase(client,"closed-loop stress",18,lanes)
            if "--load-only" in sys.argv:
                return
        # All contenders use a new seat, with separate users and keys.
        seat=f"A-{uuid.uuid4().int}"
        statuses=await asyncio.gather(*(reserve(client,resource=seat) for _ in range(8)))
        results["seat_contention"]=dict(Counter(statuses))
        assert statuses.count("200")==1 and statuses.count("400")==7
        await faults(client)
        # Replay a fresh hold. The domain deliberately permits reusing expired keys.
        key=RUN+uuid.uuid4().hex
        assert await reserve(client,key)=="200"
        assert await reserve(client,key)=="200"
    rows=sql(f"SELECT idempotency_key,id FROM bookings WHERE idempotency_key LIKE '{RUN}%'")
    pairs=[line.split("|") for line in rows.splitlines()]
    stored=dict(pairs)
    results["integrity"]=dict(committed=len(stored),acknowledged=len(accepted),queue_messages=len(queued),
        duplicate_keys=len(pairs)-len(stored),missing_or_wrong_ids=sum(stored.get(k)!=v for k,v in accepted.items()),
        unacknowledged=len(stored.keys()-accepted.keys()),orphan_fraud_scores=int(sql(
            "SELECT count(*) FROM fraud_scores f LEFT JOIN bookings b ON b.id=f.booking_id WHERE f.booking_id IS NOT NULL AND b.id IS NULL")))
    emit(results["integrity"])
    assert stored==accepted and len(stored)==len(pairs) and not results["integrity"]["orphan_fraud_scores"]


if __name__=="__main__":
    asyncio.run(main())
