"""Decode a completed offline Responses SSE stream without inventing a result."""
import json


def completed_response(raw):
    responses=[];data=[]
    def event():
        if not data:return
        payload='\n'.join(data);data.clear()
        if payload=='[DONE]':return
        value=json.loads(payload)
        kind=value.get('type')
        if kind in ('error','response.failed','response.incomplete'):
            raise RuntimeError('Offline response stream ended with '+str(kind))
        if kind=='response.completed':responses.append(value.get('response'))
    for line in raw.splitlines():
        if line=='':event()
        elif line.startswith('data:'):data.append(line[5:].lstrip(' '))
    event()
    if len(responses)!=1 or not isinstance(responses[0],dict) or responses[0].get('status')!='completed':
        raise RuntimeError('Offline stream requires exactly one completed response')
    return responses[0]
