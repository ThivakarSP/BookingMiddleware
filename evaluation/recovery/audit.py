"""Verify each sustained-load HTTP receipt against PostgreSQL before and after crash recovery."""
import asyncio
import json
from pathlib import Path
import time
import httpx
import run


async def main():
    assert run.command("port","api","8000")=="127.0.0.1:18841"
    async with httpx.AsyncClient(base_url=run.BASE,trust_env=False,timeout=12) as client:
        await run.phase(client,"sustained receipt audit",90,4,pace=5)
        def check():
            rows=run.sql(f"SELECT idempotency_key,id FROM bookings WHERE idempotency_key LIKE '{run.RUN}%'").splitlines()
            assert len(rows)==len(run.accepted)
            assert dict(r.split("|") for r in rows)==run.accepted
            return len(rows)
        before=check()
        run.command("kill","-s","SIGKILL","postgres")
        t=time.perf_counter()
        run.command("start","postgres")
        while True:
            try:
                after=check()
                break
            except Exception:
                if time.perf_counter()-t>40:raise
                await asyncio.sleep(.2)
        record=dict(phase=run.results["phases"][0], matched_before=before, matched_after=after,
                    restart_to_full_row_verification_s=round(time.perf_counter()-t,3))
        print(record)
        Path("evaluation/recovery/audit-result.json").write_text(json.dumps(record,indent=2))


if __name__=="__main__":
    asyncio.run(main())
