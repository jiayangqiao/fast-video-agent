"""Bounded-concurrency batch runner for the TelSale README's JSON case format."""

import argparse
import asyncio
import json
import os
import time
from pathlib import Path
from typing import Awaitable, Callable

import httpx


async def run_batch(
    cases: dict,
    *,
    call: Callable[[dict], Awaitable] | None = None,
    url: str | None = None,
    names: list[str] | None = None,
    prefixes: list[str] | None = None,
    concurrency: int = 3,
    timeout: float = 120,
    headers: dict | None = None,
) -> dict:
    if (call is None) == (url is None):
        raise ValueError("Specify exactly one of call or url.")
    if concurrency < 1:
        raise ValueError("concurrency must be positive.")
    if not isinstance(cases, dict):
        raise ValueError("Cases must be an object keyed by case name.")
    selected = {
        name: case
        for name, case in cases.items()
        if not names
        and not prefixes
        or name in (names or [])
        or any(name.startswith(prefix) for prefix in (prefixes or []))
    }
    for name, case in selected.items():
        if not isinstance(case, dict) or not isinstance(case.get("data"), dict):
            raise ValueError(f"Case {name!r} must contain a data object.")
    semaphore = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:

        async def execute(name, case):
            async with semaphore:
                started = time.perf_counter()
                try:
                    async with asyncio.timeout(timeout):
                        if call:
                            output = await call(case["data"])
                        else:
                            response = await client.post(url, json=case["data"])
                            response.raise_for_status()
                            output = response.json()
                    return name, {
                        "description": case.get("description", ""),
                        "success": True,
                        "result": output,
                        "durationMs": round((time.perf_counter() - started) * 1000, 2),
                    }
                except Exception as error:
                    return name, {
                        "description": case.get("description", ""),
                        "success": False,
                        "error": type(error).__name__,
                        "durationMs": round((time.perf_counter() - started) * 1000, 2),
                    }

        results = dict(
            await asyncio.gather(*(execute(name, case) for name, case in selected.items()))
        )
    passed = sum(item["success"] for item in results.values())
    return {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Execute JSON test cases against an HTTP application"
    )
    parser.add_argument("cases", type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--name", action="append", default=[])
    parser.add_argument("--prefix", action="append", default=[])
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path(".runtime/batch-results.json"))
    args = parser.parse_args()
    token = os.environ.get("FVA_SERVICE_TOKEN", "")
    report = asyncio.run(
        run_batch(
            json.loads(args.cases.read_text(encoding="utf-8")),
            url=args.url,
            names=args.name,
            prefixes=args.prefix,
            concurrency=args.concurrency,
            headers={"x-video-agent-service-token": token} if token else None,
        )
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps({key: report[key] for key in ("total", "passed", "failed")}, ensure_ascii=False)
    )
    raise SystemExit(1 if report["failed"] else 0)


if __name__ == "__main__":
    main()
