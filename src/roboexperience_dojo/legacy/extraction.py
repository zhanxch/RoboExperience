import json,hashlib,base64,io
from pathlib import Path
from ..io import digest
from .audit import write_json as write
from .offline_lessons import request
def review_image(path):
    """Full-resolution JPEG transport; retain original PNG evidence unchanged."""
    from PIL import Image
    with Image.open(path) as source:
        rgb=source.convert('RGB');size=rgb.size
        buffer=io.BytesIO();rgb.save(buffer,format='JPEG',quality=95,subsampling=0)
    encoded=buffer.getvalue()
    return ('data:image/jpeg;base64,'+base64.b64encode(encoded).decode(),
            dict(source_sha256=digest(path),transport_sha256=hashlib.sha256(encoded).hexdigest(),
                 width=size[0],height=size[1],format='JPEG',quality=95,subsampling=0,
                 resizing=False,source_evidence_preserved=True,transport_bytes=len(encoded)))

def stage(folder, prompt, content, validate):
    """Completed stages reuse validated output; failed stages append new attempts."""
    folder.mkdir(parents=True, exist_ok=True)
    payload = dict(model='gpt-6-astra', reasoning={'effort':'high'}, instructions=prompt,
        input=[dict(role='user',content=content)], max_output_tokens=5000, stream=True)
    identity = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    receipt = folder/'identity.json'
    if receipt.exists() and json.loads(receipt.read_text())['sha256'] != identity:
        raise ValueError('Stage input changed; use a new version')
    write(receipt, dict(sha256=identity))
    parsed = folder/'parsed.json'
    if parsed.exists():
        value = json.loads(parsed.read_text()); validate(value); return value
    # Recover an already completed paid response before considering another API call.
    attempts = sorted(folder.glob('attempt-*'))
    for previous in attempts:
        reply_path = previous/'api/response.json'
        if not reply_path.exists() or (previous/'validation-error.json').exists():continue
        try:
            reply = json.loads(reply_path.read_text())
            if reply.get('status') != 'completed':continue
            text = '\n'.join(c['text'] for item in reply['output'] if item.get('type')=='message'
                for c in item['content'] if c.get('type')=='output_text')
            value = json.loads(text); validate(value)
        except (ValueError, KeyError, TypeError):continue
        write(parsed,value);write(folder/'status.json',dict(state='COMPLETE',recovered=True));return value
    audit = folder/f'attempt-{len(attempts)+1:03d}'/'api';audit.mkdir(parents=True)
    write(folder/'status.json',dict(state='RUNNING',attempt=len(attempts)+1))
    try:
        value = request(payload,audit)
    except Exception as exc:
        write(folder/'status.json',dict(state='API_ERROR',error=type(exc).__name__));raise
    try:validate(value)
    except (ValueError,KeyError,TypeError) as exc:
        write(audit.parent/'validation-error.json',dict(error=type(exc).__name__))
        write(folder/'status.json',dict(state='INVALID_OUTPUT',error=type(exc).__name__));raise
    write(parsed,value);write(folder/'status.json',dict(state='COMPLETE',attempt=len(attempts)+1))
    return value

def content_for(facts, frames, roster):
    content = [dict(type='input_text',text=json.dumps(facts,ensure_ascii=False))]
    for frame in frames:
        uri,_ = review_image(roster[frame]['image'])
        content += [dict(type='input_text',text=f'HISTORICAL source frame {frame}'),dict(type='input_image',image_url=uri)]
    return content

def citations(value, allowed):
    if not isinstance(value,list) or not value or any(type(x) is not int or x not in allowed for x in value):
        raise ValueError('Unknown or missing frame citations')

def validate_observations(value,frames):
    if set(value) != {'observations'} or not 1 <= len(value['observations']) <= 6:
        raise ValueError('Invalid observations')
    seen=set()
    for item in value['observations']:
        if set(item) != {'frames','fact','uncertainty'}:raise ValueError('Invalid observation fields')
        citations(item['frames'],frames);seen.update(item['frames'])
        if not isinstance(item['fact'],str) or not item['fact'].strip() or not isinstance(item['uncertainty'],str):
            raise ValueError('Invalid observation text')
    if min(frames) not in seen or max(frames) not in seen:raise ValueError('Missing window boundary evidence')

def validate_phases(value,frames):
    if set(value) != {'task_matches','reason','phases'} or type(value['task_matches']) is not bool:
        raise ValueError('Invalid phase response')
    if not isinstance(value['reason'],str) or not value['reason'].strip():raise ValueError('Missing task match reason')
    if not value['task_matches']:return
    if not 2 <= len(value['phases']) <= 8:raise ValueError('Expected 2..8 phases')
    prior=min(frames)
    for p in value['phases']:
        if set(p)!={'start_frame','end_frame','title','cue','operation','feedback'}:raise ValueError('Invalid phase fields')
        a,b=p['start_frame'],p['end_frame']
        citations([a,b],frames)
        if a!=prior or b<=a:raise ValueError('Phases must cover full episode without gaps')
        for key in ('title','cue','operation','feedback'):
            if not isinstance(p[key],str) or not 1<=len(p[key])<=3000:raise ValueError('Invalid phase text')
        prior=b
    if prior!=max(frames):raise ValueError('Missing final frame')

def validate_lessons(value,phases):
    if set(value)!={'phases'} or len(value['phases'])!=len(phases):raise ValueError('Missing lesson phases')
    seen=set()
    for item in value['phases']:
        if set(item)!={'id','lessons'} or item['id'] not in phases or item['id'] in seen:
            raise ValueError('Unknown or duplicate lesson phase')
        seen.add(item['id']);p=phases[item['id']]
        if not 1<=len(item['lessons'])<=3:raise ValueError('Expected 1..3 lessons per phase')
        for lesson in item['lessons']:
            if set(lesson)!={'kind','statement','applies_when','check_next_time','evidence_frames'}:
                raise ValueError('Invalid lesson fields')
            if lesson['kind'] not in ('observed_fact','recommendation','hypothesis'):raise ValueError('Invalid lesson kind')
            citations(lesson['evidence_frames'],{p['start_frame'],p['end_frame']})
            for key in ('statement','applies_when','check_next_time'):
                if not isinstance(lesson[key],str) or not 1<=len(lesson[key])<=400:raise ValueError('Invalid lesson text')
