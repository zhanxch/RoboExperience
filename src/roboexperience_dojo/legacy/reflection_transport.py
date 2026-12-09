"""Bound upload stalls separately from model inference, without advancing physics."""
import asyncio
import time
import httpx
from ..io import write
from .api_recovery import RequestDeadline, RequestStopped


async def post_reflection(client, endpoint, key, payload, deadline, stopped, timeout, folder, upload_timeout=60):
    remaining=deadline-time.monotonic()
    if remaining<=0:raise RequestDeadline()
    began=time.monotonic();upload_started=None;upload_complete=False
    async def trace(event, info):
        nonlocal upload_started,upload_complete
        if event.endswith('send_request_body.started'):
            upload_started=time.monotonic();state='UPLOADING'
        elif event.endswith('send_request_body.complete'):
            upload_complete=True;state='WAITING_RESPONSE'
        elif event.endswith('receive_response_headers.complete'):state='RECEIVING_RESPONSE'
        else:return
        write(folder/'transport.json',dict(state=state,elapsed_s=time.monotonic()-began,monotonic_s=time.monotonic()))
    write(folder/'transport.json',dict(state='CONNECTING',monotonic_s=began))
    pending=asyncio.create_task(client.post(endpoint,headers={'Authorization':'Bearer '+key},json=payload,
        timeout=httpx.Timeout(min(timeout,remaining),connect=min(20,remaining),write=min(upload_timeout,remaining)),
        extensions={'trace':trace}))
    try:
        while not pending.done():
            now=time.monotonic()
            if stopped():raise RequestStopped()
            if now>=deadline:raise RequestDeadline()
            if upload_started is not None and not upload_complete and now-upload_started>=upload_timeout:
                raise httpx.WriteTimeout('Reflection upload deadline')
            await asyncio.wait({pending},timeout=min(.2,max(0,deadline-now)))
        return pending.result()
    finally:
        if not pending.done():
            pending.cancel();await asyncio.gather(pending,return_exceptions=True)
