"""Durable JSON and provenance, independent of installation paths."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import gzip


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.')
    try:
        with os.fdopen(fd, 'wb') as stream:
            raw=(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()
            stream.write(gzip.compress(raw,mtime=0) if path.suffix=='.gz' else raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        Path(temporary).unlink(missing_ok=True)


def append(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab') as stream:
        raw=(json.dumps(value, ensure_ascii=False, allow_nan=False) + '\n').encode()
        stream.write(gzip.compress(raw,mtime=0) if path.suffix=='.gz' else raw)
        stream.flush()
        os.fsync(stream.fileno())
