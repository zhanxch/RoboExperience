import io
import gzip
import json
import urllib.error
import pytest
from roboexperience_dojo.api import APIConfig, ResponsesClient, CallBudgetExceeded

KEY='sk-unit-test-not-a-real-secret'
class Opener:
    def __init__(self,replies):self.replies=iter(replies);self.requests=[]
    def open(self,request,timeout):
        self.requests.append(request);value=next(self.replies)
        if isinstance(value,Exception):raise value
        return io.BytesIO(json.dumps(value).encode())

def reply():return dict(status='completed',output=[],usage={'input_tokens':12,'output_tokens':4})
def error(code):return urllib.error.HTTPError('https://example.test/v1/responses',code,'test',{},None)

def test_environment_precedence(monkeypatch):
    for k in ('GPT_API_KEY','OPENAI_API_KEY','GPT_TOKEN','GPT_SK'):monkeypatch.delenv(k,raising=False)
    monkeypatch.setenv('GPT_BASE_URL','https://example.test/v1')
    monkeypatch.setenv('GPT_SK',KEY)
    assert APIConfig.from_env().api_key==KEY
    monkeypatch.setenv('OPENAI_API_KEY','alias')
    monkeypatch.setenv('GPT_API_KEY',KEY)
    config=APIConfig.from_env()
    assert config.api_key==KEY and config.model=='gpt-6-astra' and config.effort=='high'
    assert KEY not in repr(config)

def test_retry_budget_usage_and_redaction(tmp_path):
    transport=Opener([error(429),reply()])
    client=ResponsesClient(APIConfig('https://example.test/v1',KEY),tmp_path,2,transport,sleep=lambda _:None)
    client.request([{'role':'user','content':KEY}])
    assert client.calls==2
    assert transport.requests[0].get_header('Authorization')=='Bearer '+KEY
    logs=''.join(gzip.decompress(p.read_bytes()).decode() if p.suffix=='.gz' else p.read_text() for p in tmp_path.rglob('*.json*'))
    assert KEY not in logs
    usage=[json.loads(x) for x in (tmp_path/'usage.jsonl').read_text().splitlines()]
    assert usage[0]['usage'] is None and usage[1]['usage']['input_tokens']==12
    with pytest.raises(CallBudgetExceeded):client.request([])

def test_fatal_auth_does_not_retry(tmp_path):
    client=ResponsesClient(APIConfig('https://example.test/v1',KEY),tmp_path,10,Opener([error(401)]))
    with pytest.raises(RuntimeError,match='Non-retryable'):client.request([])
    assert client.calls==1

def test_transient_errors_exhaust_same_budget(tmp_path):
    client=ResponsesClient(APIConfig('https://example.test/v1',KEY),tmp_path,2,Opener([TimeoutError(),{}]),sleep=lambda _:None)
    with pytest.raises(CallBudgetExceeded):client.request([])
    assert client.calls==2

def test_images_not_saved_by_default(tmp_path):
    client=ResponsesClient(APIConfig('https://example.test/v1',KEY),tmp_path,1,Opener([reply()]))
    client.request([{'image_url':'data:image/png;base64,YWJj'}])
    saved=json.loads(gzip.decompress((tmp_path/'000001/request.json.gz').read_bytes()))
    assert saved['input'][0]['image_url']['path'] is None
    assert not (tmp_path/'images').exists()

@pytest.mark.parametrize('url',['https://secret@example.test','http://example.test','https://example.test/?key=x'])
def test_unsafe_endpoint_rejected(url):
    with pytest.raises(ValueError):APIConfig(url,KEY)
