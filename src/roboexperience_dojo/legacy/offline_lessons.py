import json,time
from pathlib import Path
from .audit import write_json as write
MODEL='gpt-6-astra'
def validate(value, records, phases):
    if not isinstance(value, dict) or set(value) != {'lessons'}:
        raise ValueError('Expected only the lessons object')
    from copy import deepcopy
    items = deepcopy(value['lessons'])
    if not isinstance(items, list) or not 1 <= len(items) <= 12:
        raise ValueError('No usable lessons, or more than 12; pause instead of silently evaluating without lessons')
    seen = set(); required = {'id','kind','statement','applies_when','check_next_time','phase_sources','evidence_refs'}
    for item in items:
        if not isinstance(item, dict) or set(item) != required:
            raise ValueError('Unexpected lesson fields')
        for key in ('id','kind','statement','applies_when','check_next_time'):
            if not isinstance(item[key], str) or not item[key].strip() or len(item[key]) > 1800:
                raise ValueError('Missing or overlong lesson text')
        if item['id'] in seen or item['kind'] not in ('observed_fact','recommendation','hypothesis'):
            raise ValueError('Duplicate lesson ID or invalid kind')
        seen.add(item['id'])
        for key, allowed in [('phase_sources',phases),('evidence_refs',records)]:
            refs=item[key]
            if not isinstance(refs,list) or (key=='evidence_refs' and not refs) or not all(isinstance(x,str) for x in refs) or not set(refs)<=set(allowed):
                raise ValueError('Unknown or missing evidence/phase references')
            if len(refs)!=len(set(refs)):
                raise ValueError('Duplicate evidence references')
        local = {records[r].get('phase') for r in item['evidence_refs'] if records[r].get('phase')}
        if not local <= set(item['phase_sources']):
            raise ValueError('Evidence belongs to an unlisted phase')
        if not item['phase_sources'] and any(records[r]['kind'] not in ('public_tool_rejection','coarse_final_outcome') for r in item['evidence_refs']):
            raise ValueError('Episode-scoped lessons require episode-level evidence')
        if item['kind']=='observed_fact' and all(records[r]['kind']=='model_interpretation_not_verified' for r in item['evidence_refs']):
            raise ValueError('A model interpretation alone cannot establish an observed fact')
        item['verification'] = 'model_synthesized_not_independently_verified'
        item['scope'] = 'phase' if item['phase_sources'] else 'episode'
    return items

def request(payload, audit):
    """One offline reflection, with transport attempts audited independently."""
    import asyncio
    return asyncio.run(request_async(payload,audit))

async def request_async(payload,audit):
    import httpx
    from .api_recovery import post,error_details,retry_delay,wait_delay,RequestStopped,RequestDeadline
    from .usage import route,enrich as usage_row,summarize_records
    from ..io import append
    BUDGET={"max_model_calls":250}
    from ..api import APIConfig
    config=APIConfig.from_env()
    key=config.api_key;endpoint=config.base_url.rstrip('/')+'/responses'
    write(audit/'request.json',payload);write(audit/'api-route.json',route())
    deadline=time.monotonic()+600;records=[]
    async with httpx.AsyncClient(trust_env=False) as client:
        for attempt in range(1,BUDGET['max_model_calls']+1):
            if time.monotonic()>=deadline:raise RequestDeadline()
            began=time.monotonic();reply={};failure=None;value=None
            folder=audit/'attempts'/f'{attempt:06d}';folder.mkdir(parents=True)
            try:
                if payload.get('stream'):
                    from .offline_transport import post_stream
                    response=await post_stream(client,endpoint,key,payload,deadline,
                        lambda:(audit/'STOP').exists(),600,folder)
                else:
                    from .reflection_transport import post_reflection
                    response=await post_reflection(client,endpoint,key,payload,deadline,lambda:(audit/'STOP').exists(),600,folder)
                raw=response.text.replace(key,'[REDACTED]')
                if 'text/event-stream' in response.headers.get('content-type','') or raw.lstrip().startswith(('event:','data:')):
                    (folder/'response-stream.sse').write_text(raw)
                    response.raise_for_status()
                    from .offline_stream import completed_response
                    reply=completed_response(raw)
                    write(folder/'response.json',reply);write(audit/'response.json',reply)
                else:
                    (folder/'response.json').write_text(raw);(audit/'response.json').write_text(raw)
                    try:reply=json.loads(raw)
                    except ValueError:reply={}
                response.raise_for_status()
                if not isinstance(reply,dict) or reply.get('status')!='completed' or not isinstance(reply.get('output'),list):
                    raise RuntimeError('Incomplete model response')
                if any(x.get('type')=='function_call' for x in reply['output']):raise RuntimeError('Unexpected reflection tool output')
                text='\n'.join(c.get('text','') for x in reply['output'] if x.get('type')=='message'
                    for c in x.get('content',[]) if c.get('type')=='output_text')
                value=json.loads(text)
            except (httpx.HTTPError,ValueError,RuntimeError,RequestStopped,RequestDeadline) as exc:
                failure=exc
            if not isinstance(reply,dict):reply={}
            detail=error_details(failure) if failure else dict(error=None)
            row=usage_row(dict(call=attempt,model=MODEL,elapsed_s=time.monotonic()-began,
                usage=reply.get('usage'),**detail,budget_scope='offline_construction_reflection_not_evaluation',simulation_steps=0),reply)
            records.append(row);append(audit/'usage.jsonl',row);write(audit/'usage.json',row)
            write(audit/'token-usage-summary.json',summarize_records(records))
            if failure is None:return value
            write(folder/'error.json',detail)
            write(audit/'error.json',dict(**detail,model_calls=attempt,simulation_steps=0))
            if not detail['retryable'] or attempt>=BUDGET['max_model_calls']:raise failure
            delay=retry_delay(failure,attempt)
            write(audit/'retry-status.json',dict(state='RETRYING_API',attempt=attempt,backoff_seconds=delay,**detail))
            await wait_delay(delay,deadline,lambda:(audit/'STOP').exists())
    raise RuntimeError('Offline reflection attempt budget exhausted')
