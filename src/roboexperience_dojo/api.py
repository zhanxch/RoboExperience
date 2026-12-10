"""Responses-compatible HTTP transport. Keys come only from explicit configuration."""
from dataclasses import dataclass, field
import json
import math
import base64
import hashlib
import os
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request
from .io import write, append


@dataclass(frozen=True)
class APIConfig:
    base_url: str
    api_key: str = field(repr=False)
    model: str = 'gpt-6-astra'
    effort: str = 'high'
    timeout_seconds: float = 600

    def __post_init__(self):
        url = urllib.parse.urlsplit(self.base_url)
        if url.scheme not in ('https', 'http') or not url.netloc or url.username or url.password or url.query or url.fragment:
            raise ValueError('Expected a credential-free HTTP(S) API base URL')
        if url.scheme == 'http' and url.hostname not in ('localhost', '127.0.0.1', '::1'):
            raise ValueError('Remote endpoints require HTTPS')
        if not self.api_key or not self.model or not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError('API key, model and positive timeout are required')
        if any(c in self.api_key for c in '\r\n'):
            raise ValueError('Invalid API key')

    @classmethod
    def from_env(cls):
        return cls(base_url=os.environ.get('GPT_BASE_URL') or os.environ.get('OPENAI_BASE_URL', ''),
                   api_key=os.environ.get('GPT_API_KEY') or os.environ.get('OPENAI_API_KEY') or os.environ.get('GPT_TOKEN') or os.environ.get('GPT_SK', ''),
                   model=os.environ.get('GPT_MODEL', 'gpt-6-astra'),
                   effort=os.environ.get('GPT_REASONING_EFFORT', 'high'),
                   timeout_seconds=float(os.environ.get('GPT_TIMEOUT_SECONDS', '600')))


class CallBudgetExceeded(RuntimeError):
    pass


class ResponsesClient:
    def __init__(self, config, output, max_calls=250, opener=None, sleep=time.sleep, retain_images=False):
        if type(max_calls) is not int or max_calls < 1:
            raise ValueError('max_calls must be positive')
        self.config, self.output = config, Path(output)
        self.max_calls, self.calls, self.sleep = max_calls, 0, sleep
        self.opener = opener or urllib.request.build_opener()
        self.retain_images=retain_images

    def request(self, inputs, *, instructions='', tools=None):
        failures = 0
        while self.calls < self.max_calls:
            self.calls += 1
            payload = dict(model=self.config.model, reasoning={'effort': self.config.effort},
                           input=inputs, instructions=instructions, stream=False)
            if tools:
                payload.update(tools=tools, parallel_tool_calls=False)
            folder = self.output / f'{self.calls:06d}'
            # Headers and credentials are never persisted, including on errors.
            def safe(obj):
                if isinstance(obj, str):
                    if obj.startswith('data:image/') and ';base64,' in obj:
                        prefix,encoded=obj.split(';base64,',1)
                        raw=base64.b64decode(encoded,validate=True);sha=hashlib.sha256(raw).hexdigest()
                        asset=self.output/'images'/sha
                        if self.retain_images and not asset.exists():
                            asset.parent.mkdir(parents=True,exist_ok=True);asset.write_bytes(raw)
                        return {'image_sha256':sha,'mime_type':prefix[5:],'path':'images/'+sha if self.retain_images else None}
                    return obj.replace(self.config.api_key, '[REDACTED]')
                if isinstance(obj, list):return [safe(x) for x in obj]
                if isinstance(obj, dict):return {safe(k):safe(v) for k,v in obj.items()}
                return obj
            write(folder / 'request.json.gz', safe(payload))
            began = time.monotonic()
            request = urllib.request.Request(self.config.base_url.rstrip('/') + '/responses',
                data=json.dumps(payload).encode(), headers={'Authorization': 'Bearer ' + self.config.api_key,
                'Content-Type': 'application/json','User-Agent':'RoboExperience-HumanoidDojo/0.1'}, method='POST')
            retryable, error = False, None
            try:
                with self.opener.open(request, timeout=self.config.timeout_seconds) as response:
                    reply = json.load(response)
                if not isinstance(reply, dict) or reply.get('status') != 'completed' or not isinstance(reply.get('output'), list):
                    raise ValueError('Incomplete Responses reply')
                write(folder / 'response.json.gz', safe(reply))
                append(self.output / 'usage.jsonl', dict(call=self.calls, usage=reply.get('usage'),
                       elapsed_s=time.monotonic()-began, physics_advanced=False))
                return reply
            except urllib.error.HTTPError as exc:
                retryable = exc.code in (408, 409, 429) or 500 <= exc.code < 600
                error = {'type': 'HTTPError', 'status_code': exc.code}
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                retryable, error = True, {'type': type(exc).__name__}
            except (ValueError, json.JSONDecodeError) as exc:
                retryable, error = True, {'type': type(exc).__name__}
            write(folder / 'error.json', dict(**error, retryable=retryable, physics_advanced=False))
            append(self.output / 'usage.jsonl', dict(call=self.calls, usage=None, error=error,
                   elapsed_s=time.monotonic()-began, physics_advanced=False))
            if not retryable:
                raise RuntimeError(f'Non-retryable API error: {error}')
            failures += 1
            if self.calls < self.max_calls:
                self.sleep(min(30, 2 ** min(failures, 5)))
        raise CallBudgetExceeded(f'Model request budget exhausted: {self.calls}/{self.max_calls}')

    def json(self, inputs, instructions):
        reply = self.request(inputs, instructions=instructions + '\nReturn one JSON object only.')
        text = ''.join(c.get('text', '') for o in reply['output'] if o.get('type') == 'message'
                       for c in o.get('content', []) if c.get('type') == 'output_text')
        value = json.loads(text)
        if not isinstance(value, dict):
            raise ValueError('Expected a JSON object')
        return value
