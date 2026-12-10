"""Compact persistence boundary. Payloads sent to the model are unchanged."""
import base64, hashlib, time
from pathlib import Path
from ..io import write, append


def sanitized(value):
    if isinstance(value,str) and value.startswith('data:image/') and ';base64,' in value:
        prefix,data=value.split(';base64,',1)
        return {'image_sha256':hashlib.sha256(base64.b64decode(data)).hexdigest(),'mime_type':prefix[5:]}
    if isinstance(value,dict):return {k:sanitized(v) for k,v in value.items()}
    if isinstance(value,list):return [sanitized(v) for v in value]
    return value


def write_json(path,value):
    write(path,sanitized(value))


def timing_event(output,event,**fields):
    append(Path(output)/'timing.jsonl',dict(event=event,monotonic_s=time.monotonic(),**fields))
