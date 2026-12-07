import asyncio

import pytest

from fast_video_agent.utils.batch import run_batch


async def test_batch_filter_limit_and_failure_report():
    active = maximum = 0

    async def invoke(payload):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        try:
            await asyncio.sleep(0.01)
            if payload.get("fail"):
                raise ValueError("sensitive failure message")
            return {"value": payload["value"]}
        finally:
            active -= 1

    cases = {
        f"video/{n}": {"description": str(n), "data": {"value": n, "fail": n == 3}}
        for n in range(6)
    }
    cases["skip"] = {"data": {"value": 99}}
    report = await run_batch(cases, call=invoke, prefixes=["video/"], concurrency=2)
    assert report["total"] == 6 and report["passed"] == 5 and report["failed"] == 1
    assert maximum == 2
    assert report["cases"]["video/3"]["error"] == "ValueError"


async def test_batch_timeout_is_reported_and_malformed_input_rejected():
    async def slow(payload):
        await asyncio.sleep(5)

    result = await run_batch({"slow": {"data": {}}}, call=slow, timeout=0.01)
    assert result["failed"] == 1
    with pytest.raises(ValueError, match="data object"):
        await run_batch({"bad": {"data": []}}, call=slow)
