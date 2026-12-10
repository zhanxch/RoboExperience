"""Compare execution submissions against tool invocations; never infer success."""
import json
from pathlib import Path
import numpy as np
from ..io import read,write,digest
from .tools import interpolate


def audit(run):
    run=Path(run)
    events=[json.loads(l) for l in (run/'mcp-calls.jsonl').read_text().splitlines()]
    accepted=[e['request'] for e in events if e['tool']=='execute_chunk']
    actual=[json.loads(l)['rows'] for l in (run/'actions.jsonl').read_text().splitlines() if json.loads(l)['event']=='submitted'] if (run/'actions.jsonl').exists() else []
    initial=read(run/'evidence/000000.json')['control_feedback']['last_accepted_command']
    expected=[];last=initial
    for folder in sorted((run/'api').glob('[0-9]*')):
        response=folder/'response.json';results=folder/'tool-results.json'
        if not response.exists() or not results.exists():continue
        replies={r['call_id']:r['output'] for r in read(results) if r.get('type')=='function_call_output'}
        for call in read(response).get('output',[]):
            if call.get('type')!='function_call' or call['name'] not in ('execute_target','execute_chunk'):continue
            if call['call_id'] not in replies:continue
            try:value=json.JSONDecoder().raw_decode(replies[call['call_id']].lstrip())[0]
            except ValueError:continue
            if 'error' in value:continue
            args=json.loads(call['arguments'])
            rows=interpolate(last,args['command'],int(args['steps'])) if call['name']=='execute_target' else args['actions']
            expected.append(rows)
            obs=value.get('current_observation',{})
            last=obs.get('control_feedback',{}).get('last_accepted_command',rows[-1])
    matched=len(expected)==len(actual)==len(accepted) and all(np.array_equal(a,b) and np.array_equal(a,c['actions']) for a,b,c in zip(expected,actual,accepted))
    result=read(run/'result.json')
    value=dict(all_motion_from_this_run_model_calls=bool(matched),autonomous_native_success=bool(matched and result['status']=='PASS'),incomplete_api_calls=[],submitted_chunks=len(actual),verified_model_chunks=len(expected),source_actions_sha256=digest(run/'mcp-calls.jsonl'))
    write(run/'autonomy-audit.json',value)
    if not matched:raise ValueError('Model-to-execution audit mismatch; cannot publish experience')
    return value
