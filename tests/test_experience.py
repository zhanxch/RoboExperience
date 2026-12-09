import os
from pathlib import Path
import pytest
from PIL import Image
from roboexperience_dojo.io import digest,write
from roboexperience_dojo.experience import build_pair,ExperienceBank,load_demo,validate_phases

class AnnotationClient:
    def json(self,inputs,instructions):
        if 'chronological window' in instructions:return {'observations':[{'frames':[0,2,4],'fact':'box lifted','uncertainty':'contacts unknown'}]}
        if 'Organize the supplied' in instructions:return {'task_matches':True,'reason':'matching task','phases':[dict(start_frame=a,end_frame=b,title='lift box',cue='box on table',operation='raise arm',feedback='box moved') for a,b in [(0,2),(2,4)]]}
        return {'phases':[{'id':f'p{i:02}', 'lessons':[dict(kind='recommendation',statement='verify secure grip',applies_when='box begins to rise',check_next_time='box follows hand',evidence_frames=[a])]} for i,a in [(1,0),(2,2)]]}

def demo(tmp_path,i):
    root=tmp_path/f'demo{i}';root.mkdir()
    source=root/'source.txt';source.write_text(str(i))
    frames=[]
    for n in [0,2,4]:
        path=root/f'{n}.png';Image.new('RGB',(10,10),(i*20,n*20,20)).save(path)
        frames.append(dict(frame=n,time_s=n/50,image=path.name,image_sha256=digest(path)))
    value=dict(schema='roboexperience-dojo.demo.v1',task='H01',instruction='lift box',frame_count=5,frequency_hz=50,
        verification_label='source reported success; not native reverified',source_outcome={'success':True},frames=frames,
        sources=[dict(path=source.name,sha256=digest(source))])
    write(root/'demo.json',value);return root/'demo.json'

def test_pair_extraction_and_integrated_retrieval(tmp_path,monkeypatch):
    from roboexperience_dojo.legacy import extraction
    monkeypatch.setattr(extraction,"request",lambda payload,audit:AnnotationClient().json(payload["input"],payload["instructions"]))
    manifests=[demo(tmp_path,1),demo(tmp_path,2)]
    bank=build_pair(manifests,tmp_path/'bank',lambda path:__import__('types').SimpleNamespace(output=path))
    assert len(bank['episodes'])==2 and len(bank['episodes'][0]['phases'])==2
    loaded=ExperienceBank(tmp_path/'bank/bank.json')
    for mode in ['plan','action']:
        packet=loaded.retrieve('lift box','box on table',mode)
        assert packet['memories']
        m=packet['memories'][0]
        assert 'action_reference' not in m and 'initial_image' not in m
        source=m['source']+':'+m['episode_trace'][0]['id'] if mode=='plan' else m['source']
        evidence=loaded.reference(source)
        assert evidence['phase']['lessons'] and not evidence['executable_commands_available']
        assert all((loaded.path.parent/f['image']).exists() for f in evidence['frames'])
    loaded.export(tmp_path/'graphs')
    assert len(list((tmp_path/'graphs/graphs').glob('*.json')))==2

def test_failed_or_duplicate_experts_not_imported(tmp_path):
    path=demo(tmp_path,1)
    with pytest.raises(ValueError,match='Duplicate'):build_pair([path,path],tmp_path/'bank',lambda path:__import__('types').SimpleNamespace(output=path))
    import json
    value=json.loads(path.read_text());value['source_outcome']['success']=False;write(path,value)
    with pytest.raises(ValueError,match='failure'):load_demo(path)

def test_phase_gaps_rejected():
    d={'frame_count':5,'frames':[{'frame':n} for n in range(5)]}
    p=[dict(start_frame=a,end_frame=b,title='t',cue='c',operation='o',feedback='f') for a,b in [(0,1),(2,4)]]
    with pytest.raises(ValueError,match='coverage'):validate_phases(p,d)
