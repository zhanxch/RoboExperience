"""Synchronous caller for historical lessons using the full40 recovery policy."""
import asyncio,json,time
from pathlib import Path
import httpx
from .api_recovery import post,error_details,retry_delay,wait_delay
from .audit import write_json
from ..io import append
from ..api import CallBudgetExceeded

class LegacyResponsesClient:
    def __init__(self,config,output,max_calls=250):
        self.config=config;self.output=Path(output);self.max_calls=max_calls;self.calls=0
    def request(self,inputs,*,instructions='',tools=None):
        return asyncio.run(self._request(inputs,instructions,tools))
    async def _request(self,inputs,instructions,tools):
        cfg=self.config;failures=0
        payload=dict(model=cfg.model,reasoning={'effort':cfg.effort},input=inputs,instructions=instructions,stream=False)
        if tools:payload.update(tools=tools,parallel_tool_calls=False)
        async with httpx.AsyncClient(timeout=httpx.Timeout(cfg.timeout_seconds,connect=20),trust_env=False) as client:
            while self.calls<self.max_calls:
                self.calls+=1;directory=self.output/f'{self.calls:06d}';began=time.monotonic()
                write_json(directory/'request.json',payload)
                try:
                    response=await post(client,cfg.base_url.rstrip('/')+'/responses',cfg.api_key,payload,float('inf'),lambda:False,cfg.timeout_seconds)
                    response.raise_for_status();value=json.loads(response.text.replace(cfg.api_key,'[REDACTED]'))
                    if not isinstance(value,dict) or value.get('status')!='completed' or not isinstance(value.get('output'),list):raise RuntimeError('Incomplete model response')
                    write_json(directory/'response.json',value)
                    append(self.output/'usage.jsonl',dict(call=self.calls,elapsed_s=time.monotonic()-began,usage=value.get('usage'),error=None));return value
                except (httpx.HTTPError,ValueError,RuntimeError) as exc:
                    detail=error_details(exc);failures+=1
                    write_json(directory/'error.json',dict(**detail,physics_advanced=False))
                    append(self.output/'usage.jsonl',dict(call=self.calls,elapsed_s=time.monotonic()-began,usage=None,**detail))
                    if not detail['retryable']:raise RuntimeError('Non-retryable lesson API error') from exc
                    if self.calls<self.max_calls:await wait_delay(retry_delay(exc,failures),float('inf'),lambda:False)
        raise CallBudgetExceeded('Model request budget exhausted')
    def json(self,inputs,instructions):
        reply=self.request(inputs,instructions=instructions)
        text=''.join(c.get('text','') for row in reply['output'] if row.get('type')=='message' for c in row.get('content',[]) if c.get('type')=='output_text')
        value=json.loads(text)
        if not isinstance(value,dict):raise ValueError('Expected one JSON object')
        return value
