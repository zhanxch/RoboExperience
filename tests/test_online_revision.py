"""A mocked valid run exercises sealing, lessons publication and next-round retrieval."""
import json,os
from pathlib import Path
from types import SimpleNamespace
from PIL import Image
import pytest
from roboexperience_dojo.io import read,write,digest
from roboexperience_dojo.legacy.online import learn


def fixture(tmp_path):
    run=tmp_path/'MOCK-episode';run.mkdir();bank=tmp_path/'bank.json'
    write(bank,dict(task='H01',episodes=[dict(instruction='lift box',frames=[])]))
    result=dict(status='FAIL',native_success=False,control_steps=10)
    write(run/'result.json',result);write(run/'SEALED.json',dict(result_sha256=digest(run/'result.json')))
    write(run/'autonomy-audit.json',dict(all_motion_from_this_run_model_calls=True))
    for i,step in enumerate((0,10)):
        folder=run/'evidence';folder.mkdir(exist_ok=True)
        Image.new('RGB',(8,8),(i*100,0,0)).save(folder/f'{i:06d}.png')
        write(folder/f'{i:06d}.json',dict(step=i,native_env_steps=step,state=[0.]*32))
    events=[dict(tool='record_plan',request=dict(observed_at_step=0,current_scene='box on table',steps=[])),dict(tool='execute_chunk',request=dict(intent='hold',actions=[[0]*36]*10,observation_id=0))]
    (run/'mcp-calls.jsonl').write_text('\n'.join(json.dumps(e) for e in events)+'\n')
    return run,bank


def test_reflection_revision_is_append_only_and_cited(tmp_path,monkeypatch):
    from roboexperience_dojo.legacy import online
    run,bank=fixture(tmp_path);before=bank.read_bytes();out=tmp_path/'bank-r1.json'
    def reply(payload,audit):
        evidence=json.loads(payload['input'][0]['content'][0]['text']);phase=next(iter(evidence['phases']))
        assert 'native_score' not in json.dumps(evidence)
        return dict(lessons=[dict(id='L01',kind='recommendation',statement='Check measured response',applies_when='after contact',check_next_time='look for object following',phase_sources=[phase],evidence_refs=[phase+':before',phase+':after'])])
    monkeypatch.setattr(online,'request',reply)
    learn(run,bank,out)
    assert bank.read_bytes()==before
    value=read(out);assert len(value['episodes'])==2
    lesson=value['episodes'][-1]['phases'][0]['lessons'][0]
    assert lesson['verification']=='model_synthesized_not_independently_verified'
    assert read(run/'online-update.json')['state']=='COMMITTED'
    assert read(out.with_suffix('.committed.json'))['parent_sha256']==digest(bank)
    with pytest.raises(ValueError,match='append-only'):learn(run,bank,out)


def test_unsealed_or_invalid_runs_cannot_enter_retrieval(tmp_path):
    run,bank=fixture(tmp_path)
    write(run/'result.json',dict(status='ERROR',control_steps=10))
    with pytest.raises(ValueError,match='sealed'):learn(run,bank,tmp_path/'next.json')
    write(run/'SEALED.json',dict(result_sha256=digest(run/'result.json')))
    with pytest.raises(ValueError,match='completed physical'):learn(run,bank,tmp_path/'next.json')


def test_next_round_loads_two_experts_plus_sealed_failure(tmp_path,monkeypatch):
    source=os.getenv('PORTABLE_H01_BANK')
    if not source:pytest.skip('Prepared expert fixture required')
    from roboexperience_dojo.legacy import online
    from roboexperience_dojo.experience import ExperienceBank
    from roboexperience_dojo.legacy.bank import LegacyBank
    run,parent=fixture(tmp_path);value=read(source)
    for ep in value['episodes']:
        for f in ep['frames']:f['image']=str((Path(source).parent/f['image']).resolve())
    write(parent,value);write(tmp_path/'COMMITTED.json',dict(bank_sha256=digest(parent)))
    def reply(payload,audit):
        evidence=json.loads(payload['input'][0]['content'][0]['text']);phase=next(iter(evidence['phases']))
        return dict(lessons=[dict(id='L01',kind='recommendation',statement='Verify actual lift',applies_when='box remains on table',check_next_time='compare before and after',phase_sources=[phase],evidence_refs=[phase+':before',phase+':after'])])
    monkeypatch.setattr(online,'request',reply)
    next_bank=tmp_path/'bank-r1.json';learn(run,parent,next_bank)
    updated=LegacyBank(ExperienceBank(next_bank))
    assert updated.identity['episodes']==3
    source_id=read(next_bank)['episodes'][-1]['id']+':p01'
    packet=updated.read(source_id)
    assert packet['origin']=='autonomous_model_online_evaluation'
    assert packet['native_verification']['success'] is False
    assert packet['lessons'][0]['statement']=='Verify actual lift'
    assert source_id in {r['id'] for r in updated.retriever.index['phases']}
    assert len(updated.references)==13  # only the two original experts expose numerical windows
