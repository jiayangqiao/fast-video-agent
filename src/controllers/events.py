"""SSE replay from durable events; no process-local broadcast dependency."""

import asyncio
import json
import time


def encode_event(event: str, data: dict, event_id: int | None = None) -> str:
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return prefix + f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


async def event_stream(
    service, session_id, request, *, after_id=0, heartbeat=15, poll_interval=0.25
):
    cursor = after_id
    boundary = await service.event_cursor(session_id)
    if cursor > boundary["latest_id"] or (cursor and cursor <= boundary["pruned_through"]):
        snapshot = await service.snapshot(session_id)
        cursor = snapshot.get("latest_event_id", boundary["latest_id"])
        yield encode_event("session_state", {"snapshot": snapshot, "historyReset": True}, cursor)
    elif cursor == 0:
        yield encode_event("session_state", {"snapshot": await service.snapshot(session_id)})
    last_send = time.monotonic()
    while not await request.is_disconnected():
        boundary = await service.event_cursor(session_id)
        if cursor and cursor <= boundary["pruned_through"]:
            snapshot = await service.snapshot(session_id)
            cursor = snapshot["latest_event_id"]
            yield encode_event(
                "session_state", {"snapshot": snapshot, "historyReset": True}, cursor
            )
        events = await service.events(session_id, after_id=cursor)
        for item in events:
            if item["id"] <= cursor:
                continue
            yield encode_event(item["event"], item["data"], item["id"])
            cursor = item["id"]
            last_send = time.monotonic()
        if time.monotonic() - last_send >= heartbeat:
            yield ": heartbeat\n\n"
            last_send = time.monotonic()
        await asyncio.sleep(poll_interval)
