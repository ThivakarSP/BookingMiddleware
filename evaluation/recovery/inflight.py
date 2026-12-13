"""Crash a worker after delivery and before commit, then verify redelivery."""
import asyncio
import json
from pathlib import Path
import subprocess
import time
import uuid
import httpx
from run import BASE, DC, command, sql


async def check():
    assert command("port", "api", "8000") == "127.0.0.1:18841"
    token="REDELIVERY"+uuid.uuid4().hex[:10]
    seat=f"A-{uuid.uuid4().int}"
    async with httpx.AsyncClient(base_url=BASE,trust_env=False) as c:
        async def reserve(resource,key):
            return await c.post("/api/v1/bookings",headers={"X-User-Id":token,"Idempotency-Key":key},
                                json={"domain":"seat_booking","resource_id":resource})
        assert (await reserve(f"A-{uuid.uuid4().int}",token+"a")).status_code==200
        locker="recovery_lock_"+token
        query=f"SET application_name='{locker}'; SELECT pg_advisory_xact_lock(hashtext('seat_booking:{seat}')); SELECT pg_sleep(50)"
        lock=subprocess.Popen(DC+["exec","-T","postgres","psql","-U","booking","-d","booking_middleware","-c",query],
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            def holder():
                return sql(f"SELECT pid FROM pg_stat_activity WHERE application_name='{locker}' AND wait_event='PgSleep'")
            until=time.monotonic()+12
            while not (pid:=holder()):
                assert time.monotonic()<until
            response=await reserve(seat,token+"b")
            assert response.status_code==202
            msg=response.json()["message_id"]
            while sql(f"SELECT count(*) FROM pg_stat_activity WHERE {pid}=ANY(pg_blocking_pids(pid))")=="0":
                assert time.monotonic()<until
            command("kill","-s","SIGKILL","worker")
        finally:
            sql(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name='{locker}'")
            lock.wait(timeout=8)
        t=time.monotonic()
        command("start","worker")
        while True:
            r=(await c.get("/api/v1/queue/"+msg)).raise_for_status().json()
            if r["status"]=="reserved": break
            assert time.monotonic()-t<45
            await asyncio.sleep(.15)
        elapsed=time.monotonic()-t
        assert sql(f"SELECT id FROM bookings WHERE idempotency_key='{token}b'")==r["booking_id"]
        report=dict(blocked_worker_observed=True,redelivered=True,committed_rows=1,restart_to_reserved_s=round(elapsed,3))
        print(report)
        Path("evaluation/recovery/inflight-result.json").write_text(json.dumps(report,indent=2))


if __name__=="__main__":
    asyncio.run(check())
