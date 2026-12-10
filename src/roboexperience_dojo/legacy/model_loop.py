"""Existing model decision loop, with task prompt supplied by the new adapter."""
import asyncio
import json
import os
import time
from pathlib import Path
from mcp.server.mcpserver.exceptions import ToolError,UnexpectedToolError
from .audit import write_json
from .context import compact,model_content,labeled_images
from ..io import append
from .audit import timing_event
from .api_recovery import post,error_details,retry_delay,wait_delay,RequestStopped,RequestDeadline

async def run_model(session, server, output, max_wall_seconds, timeout, max_model_calls=None, prompt=None):
    import httpx
    from ..api import APIConfig
    config=APIConfig.from_env()
    key=config.api_key
    endpoint=config.base_url.rstrip('/')+'/responses'
    tools=[dict(type='function',name=t.name,description=t.description,parameters=t.input_schema,strict=False) for t in await server.list_tools()]
    initial=[dict(role='user',content=[dict(type='input_text',text=f'Begin {session.task}. Inspect the current observation and interface.')]+model_content(session.observation()))]
    cycles=[]
    call=0
    started=time.monotonic()
    deadline=float("inf") if max_wall_seconds is None else started+max_wall_seconds
    failures=0
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout,connect=20),trust_env=False) as client:
        while not session.backend.terminal:
            if (output/'STOP').exists():return 'STOPPED'
            if time.monotonic() >= deadline:return 'WALL_LIMIT_UNSCORED'
            if max_model_calls is not None and call>=max_model_calls:return 'MODEL_CALL_BUDGET_EXHAUSTED'
            call+=1
            # The plan and citations survive context compaction; evidence is not injected in full.
            context=dict(current_plan=session.plan,retrieved_sources=sorted(session.references),
                         retrieved_development_notes=session.evidence_notes,current_step=session.state()['step'])
            inputs=compact(initial,cycles)+[dict(role='user',content=[dict(type='input_text',text=json.dumps(context,ensure_ascii=False))])]
            payload=dict(model=config.model,reasoning={'effort':config.effort},instructions=prompt,
                         input=inputs,tools=tools,parallel_tool_calls=False,stream=False)
            request_dir=output/'api'/f'{call:06d}';request_dir.mkdir(parents=True)
            write_json(request_dir/'request.json',payload)
            write_json(output/'status.json',dict(state='INFERENCE',call=call,step=session.state()['step'],native_rows=session.state()['native_env_steps']))
            expert_sent=sorted(getattr(session,'expert_read_sources',set()))
            began=time.monotonic()
            timing_event(output,'model_request_begin',call=call,native_rows=session.state()['native_env_steps'],physics_paused=True)
            try:
                response=await post(client,endpoint,key,payload,deadline,lambda:(output/'STOP').exists(),timeout)
                # Never log request headers or the credential.
                raw=response.text.replace(key,'[REDACTED]')
                write_json(request_dir/'response.json', json.loads(raw))
                response.raise_for_status()
                reply=json.loads(raw)
                if not isinstance(reply,dict) or reply.get('status')!='completed' or not isinstance(reply.get('output'),list):raise RuntimeError('Incomplete model response')
            except (RequestStopped,RequestDeadline) as exc:
                timing_event(output,'model_request_end',call=call,status=type(exc).__name__,physics_paused=True)
                append(output/'usage.jsonl',dict(call=call,elapsed_s=time.monotonic()-began,usage=None,error=type(exc).__name__))
                write_json(request_dir/'error.json',dict(error=type(exc).__name__,physics_advanced=False))
                return 'STOPPED' if isinstance(exc,RequestStopped) else 'WALL_LIMIT_UNSCORED'
            except (httpx.HTTPError,ValueError,RuntimeError) as exc:
                timing_event(output,'model_request_end',call=call,status=type(exc).__name__,physics_paused=True)
                failures+=1
                detail=error_details(exc)
                append(output/'usage.jsonl',dict(call=call,elapsed_s=time.monotonic()-began,usage=None,**detail))
                write_json(request_dir/'error.json',dict(**detail,physics_advanced=False))
                if not detail['retryable']:return 'API_UNSCORED'
                if max_model_calls is not None and call>=max_model_calls:return 'MODEL_CALL_BUDGET_EXHAUSTED'
                delay=retry_delay(exc,failures)
                write_json(output/'status.json',dict(state='RETRYING_API',call=call,physics_advanced=False,
                    **detail,backoff_seconds=delay,calls_remaining=None if max_model_calls is None else max_model_calls-call))
                try:await wait_delay(delay,deadline,lambda:(output/'STOP').exists())
                except RequestStopped:return 'STOPPED'
                except RequestDeadline:return 'WALL_LIMIT_UNSCORED'
                continue
            timing_event(output,'model_request_end',call=call,status='completed',physics_paused=True)
            append(output/'usage.jsonl',dict(call=call,elapsed_s=time.monotonic()-began,usage=reply.get('usage'),error=None))
            failures=0
            if expert_sent and not getattr(session,'expert_consumed',False):
                from ..io import digest
                write_json(output/'expert-exposure.json',dict(expert_sha256=session.bank.identity['sha256'],
                    sources=expert_sent,consumed_by_call=call,request_sha256=digest(request_dir/'request.json'),
                    response_sha256=digest(request_dir/'response.json'),native_rows_before=session.state()['native_env_steps']))
                session.expert_consumed=True
            if (output/'STOP').exists():return 'STOPPED'
            if time.monotonic()>=deadline:return 'WALL_LIMIT_UNSCORED'
            cycle=[]
            function_calls=[x for x in reply['output'] if x.get('type')=='function_call']
            for item in reply['output']:
                if item.get('type')=='function_call':
                    cycle.append({k:item[k] for k in ('type','call_id','name','arguments')})
                elif item.get('type')=='message':
                    text='\n'.join(c.get('text','') for c in item.get('content',[]) if c.get('type')=='output_text')
                    if text:cycle.append(dict(role='assistant',content=[dict(type='output_text',text=text)]))
            for item in function_calls:
                if (output/'STOP').exists():return 'STOPPED'
                if time.monotonic()>=deadline:return 'WALL_LIMIT_UNSCORED'
                write_json(output/'status.json',dict(state='TOOL',call=call,tool=item['name'],step=session.state()['step']))
                try:
                    arguments=json.loads(item['arguments'])
                    result=await server.call_tool(item['name'],arguments)
                    texts=[x.text for x in result.content if x.type=='text']
                    cycle.append(dict(type='function_call_output',call_id=item['call_id'],output='\n'.join(texts)))
                    media=labeled_images(result)
                    # Labels accompany images, preserving CURRENT vs HISTORICAL provenance.
                    if media:cycle.append(dict(role='user',content=media))
                except UnexpectedToolError:
                    # MCP's crash wrapper subclasses ToolError. A native error
                    # may follow partial execution: never invite a blind retry.
                    raise
                except (ToolError,json.JSONDecodeError) as exc:
                    cycle.append(dict(type='function_call_output',call_id=item['call_id'],output=json.dumps({'error':str(exc),'retry_with_corrected_request':True})))
                    append(output/'tool-errors.jsonl',dict(call=call,tool=item['name'],error=str(exc)))
                if session.backend.terminal:break
            if not function_calls:
                cycle.append(dict(role='user',content=[dict(type='input_text',text='The native task is still active. Continue using tools; a prose completion is not a score.')]))
            cycles.append(cycle)
            write_json(request_dir/'tool-results.json',cycle)
    return 'TERMINATED'
