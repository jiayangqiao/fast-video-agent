"""Submit a demo video job and print durable events; start the HTTP server first."""

import argparse
import asyncio
import json
import os

import httpx


async def run(base_url):
    token = os.environ.get("FVA_SERVICE_TOKEN", "")
    headers = {"x-video-agent-service-token": token} if token else {}
    async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=30) as client:
        response = await client.post(
            "/magic-video-agent/video-tasks/submit",
            json={
                "videoUrl": "demo://input.mp4",
                "productionStrategy": {},
                "videoResult": {"scenes": []},
            },
        )
        response.raise_for_status()
        task = response.json()
        print(json.dumps(task, ensure_ascii=False))
        async with client.stream(
            "GET", f"/magic-video-agent/sessions/{task['sessionId']}/events", timeout=None
        ) as events:
            events.raise_for_status()
            async for line in events.aiter_lines():
                if line:
                    print(line, flush=True)
                if line.startswith("event: ") and line.removeprefix("event: ") in {
                    "completed",
                    "error",
                }:
                    break
        result = await client.get(f"/magic-video-agent/video-tasks/{task['taskId']}")
        result.raise_for_status()
        print(json.dumps(result.json(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8015")
    asyncio.run(run(parser.parse_args().url))
