import asyncio,base64,io,json,sys,time
from pathlib import Path
import httpx
import pytest
from PIL import Image
from roboexperience_dojo.io import write,read,digest
from roboexperience_dojo.legacy.reflection_transport import post_reflection
from roboexperience_dojo.legacy.sequence_recovery import sealed_result,next_bank
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_online_revision import fixture

def test_upload_stall_cancels_before_total_deadline(tmp_path):
    cancelled=[]
    class Client:
        async def post(self,*args,**kwargs):
            assert kwargs['timeout'].write<1
            await kwargs['extensions']['trace']('http11.send_request_body.started',{})
            try:await asyncio.sleep(10)
            finally:cancelled.append(True)
    async def run():
        with pytest.raises(httpx.WriteTimeout):
            await post_reflection(Client(),'https://example.invalid','test',{},time.monotonic()+2,lambda:False,2,tmp_path,upload_timeout=.02)
    asyncio.run(run());assert cancelled
    assert read(tmp_path/'transport.json')['state']=='UPLOADING'

def test_completed_upload_does_not_apply_upload_deadline_to_inference(tmp_path):
    class Client:
        async def post(self,*args,**kwargs):
            trace=kwargs['extensions']['trace']
            await trace('http11.send_request_body.started',{})
            await trace('http11.send_request_body.complete',{})
            await asyncio.sleep(.08)
            return 'ok'
    assert asyncio.run(post_reflection(Client(),'https://example.invalid','test',{},time.monotonic()+2,lambda:False,2,tmp_path,upload_timeout=.02))=='ok'
    assert read(tmp_path/'transport.json')['state']=='WAITING_RESPONSE'

def test_recovery_keeps_failed_audit_and_all_images(tmp_path,monkeypatch):
    from roboexperience_dojo.legacy import online
    run,parent=fixture(tmp_path);write(run/'SEALED.json',dict(result_sha256=digest(run/'result.json'),physics_stopped=True))
    failed=run/'reflection';failed.mkdir();write(failed/'request.json',{'old':True})
    old=(failed/'request.json').read_bytes();original={p.name:p.read_bytes() for p in (run/'evidence').glob('*.png')}
    def reply(payload,audit):
        assert audit.name=='recovery-001'
        content=payload['input'][0]['content'];images=[x for x in content if x['type']=='input_image']
        assert len(images)==2
        for im in images:
            assert im['image_url'].startswith('data:image/jpeg;base64,')
            assert Image.open(io.BytesIO(base64.b64decode(im['image_url'].split(',')[1]))).size==(8,8)
        ev=json.loads(content[0]['text']);phase=next(iter(ev['phases']))
        return {'lessons':[dict(id='L01',kind='recommendation',statement='Check lift',applies_when='after contact',check_next_time='compare support',phase_sources=[phase],evidence_refs=[phase+':before',phase+':after'])]}
    monkeypatch.setattr(online,'request',reply)
    output=tmp_path/'next.json';assert next_bank(run,parent,output)==output
    assert (failed/'request.json').read_bytes()==old
    assert {p.name:p.read_bytes() for p in (run/'evidence').glob('*.png')}==original
    # Resuming an already committed reflection never requests lessons again.
    monkeypatch.setattr(online,'request',lambda *a:pytest.fail('Must not rerun'))
    (run/'online-update.json').unlink()
    assert next_bank(run,parent,output)==output
    assert read(run/'online-update.json')['recovered_commit']
    write(run/'result.json',{'status':'PASS'})
    with pytest.raises(ValueError,match='Unsealed'):sealed_result(run)
