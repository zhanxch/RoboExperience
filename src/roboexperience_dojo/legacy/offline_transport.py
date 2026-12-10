"""Persist offline SSE progress and stop reading at an explicit terminal event."""
import asyncio
import json
import time

import httpx

from .api_recovery import RequestDeadline, RequestStopped
from ..io import write


async def post_stream(client, endpoint, key, payload, deadline, stopped, timeout, folder):
    if stopped():
        raise RequestStopped()
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RequestDeadline()

    async def receive():
        began = time.monotonic()
        async with client.stream('POST', endpoint, headers={'Authorization': 'Bearer ' + key},
                json=payload, timeout=httpx.Timeout(min(timeout, remaining), connect=min(20, remaining))) as response:
            write(folder / 'transport.json', dict(state='HEADERS_RECEIVED',
                http_status=response.status_code, content_type=response.headers.get('content-type'),
                elapsed_s=time.monotonic() - began))
            # A stream failure must leave the already received evidence on disk.
            lines, event_data, events = [], [], 0
            with (folder / 'response-stream.partial').open('w') as stream:
                async for line in response.aiter_lines():
                    line = line.replace(key, '[REDACTED]')
                    stream.write(line + '\n')
                    stream.flush()
                    lines.append(line)
                    if line.startswith('data:'):
                        event_data.append(line[5:].lstrip(' '))
                    elif not line and event_data:
                        value = '\n'.join(event_data)
                        event_data.clear()
                        try:
                            event = json.loads(value)
                        except ValueError:
                            event = {}
                        kind = event.get('type') if isinstance(event, dict) else None
                        events += 1
                        write(folder / 'transport.json', dict(state='RECEIVING',
                            http_status=response.status_code, events=events, last_event=kind,
                            elapsed_s=time.monotonic() - began))
                        if kind in ('response.completed', 'response.failed', 'response.incomplete', 'error'):
                            # Do not wait for a gateway to close a completed SSE connection.
                            break
            raw = '\n'.join(lines) + '\n'
            return httpx.Response(response.status_code,
                headers={'content-type': response.headers.get('content-type', '')},
                content=raw.encode(), request=response.request)

    pending = asyncio.create_task(receive())
    try:
        while not pending.done():
            if stopped():
                raise RequestStopped()
            if time.monotonic() >= deadline:
                raise RequestDeadline()
            await asyncio.wait({pending}, timeout=min(.2, max(0, deadline - time.monotonic())))
        return pending.result()
    finally:
        if not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
