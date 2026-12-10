"""Retry only model transport, within the caller's existing call/wall budgets."""
import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import time
import httpx


class RequestStopped(Exception):
    pass


class RequestDeadline(Exception):
    pass


def error_details(exc):
    # Do not log exception strings: they can contain credentials or request URLs.
    code=exc.response.status_code if isinstance(exc,httpx.HTTPStatusError) else None
    transient=isinstance(exc,(httpx.TransportError,ValueError,RuntimeError))
    if code is not None:transient=code in (408,409,425,429) or 500<=code<600
    if isinstance(exc,(httpx.InvalidURL,httpx.UnsupportedProtocol,httpx.LocalProtocolError)):
        transient=False
    return dict(error=type(exc).__name__,cause_type=type(exc.__cause__).__name__ if exc.__cause__ else None,
        http_status=code,retryable=transient)


def retry_delay(exc,failures):
    delay=min(60.,2.**min(failures,6))
    if isinstance(exc,httpx.HTTPStatusError):
        value=exc.response.headers.get('Retry-After')
        if value:
            try:seconds=float(value)
            except ValueError:
                try:seconds=(parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()
                except (ValueError,TypeError,OverflowError):seconds=0
            delay=max(delay,seconds)
    return delay


async def wait_delay(seconds,deadline,stopped):
    end=min(deadline,time.monotonic()+seconds)
    while time.monotonic()<end:
        if stopped():raise RequestStopped()
        await asyncio.sleep(min(.2,end-time.monotonic()))
    if stopped():raise RequestStopped()
    if time.monotonic()>=deadline:raise RequestDeadline()


async def post(client,endpoint,key,payload,deadline,stopped,timeout):
    if stopped():raise RequestStopped()
    remaining=deadline-time.monotonic()
    if remaining<=0:raise RequestDeadline()
    pending=asyncio.create_task(client.post(endpoint,headers={'Authorization':'Bearer '+key},json=payload,
        timeout=httpx.Timeout(min(timeout,remaining),connect=min(20,remaining))))
    try:
        while not pending.done():
            if stopped():raise RequestStopped()
            if time.monotonic()>=deadline:raise RequestDeadline()
            await asyncio.wait({pending},timeout=min(.2,max(0,deadline-time.monotonic())))
        return pending.result()
    finally:
        if not pending.done():
            pending.cancel()
            await asyncio.gather(pending,return_exceptions=True)
