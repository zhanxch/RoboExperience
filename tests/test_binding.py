import json
import numpy as np
import pytest
from roboexperience_dojo.benchmark import BenchmarkInstallation
from roboexperience_dojo.io import write,digest
from roboexperience_dojo.config import load


def test_default_replay_disabled():
    from inspect import signature
    from roboexperience_dojo.benchmark import NativeEnvironment
    assert signature(NativeEnvironment).parameters['record_replay'].default is False


def test_public_numbering_and_case_hash(tmp_path):
    install=BenchmarkInstallation.__new__(BenchmarkInstallation)
    install.scenes=tmp_path;install.mapping={'H04':'H07'}
    folder=tmp_path/'H07';folder.mkdir()
    model=folder/'model.mjb';model.write_bytes(b'fixture model')
    initial=folder/'initial-00.npz';np.savez(initial,qpos=np.zeros(3))
    spec={'task_id':'H07','task':{'id':'H07'},'scene':'reference_apartment','model_sha256':digest(model),'cases':[{'sha256':digest(initial)}]}
    write(folder/'task.json',spec)
    assert install.task('H04',0)['runtime_task']=='H07'
    initial.write_bytes(b'changed initial state')
    with pytest.raises(ValueError,match='checksum'):install.task('H04',0)
    spec['task']['id']='H04';write(folder/'task.json',spec)
    with pytest.raises(ValueError,match='binding'):install.task('H04',0)


def test_retention_is_explicit_boolean(tmp_path):
    path=tmp_path/'config.json'
    write(path,{'record_replay':'false'})
    with pytest.raises(ValueError,match='true/false'):load(path)
    write(path,{'record_replay':False})
    assert load(path)['record_replay'] is False
    write(path,{'GPT_API_KEY':'not-a-real-key'})
    with pytest.raises(ValueError,match='Unknown'):load(path)


def test_every_task_uses_groot_and_sonic_is_rejected(tmp_path):
    path=tmp_path/'config.json'
    for family in 'HORI':
        for i in range(1,11):
            task=f'{family}{i:02}'
            write(path,dict(task=task))
            assert load(path)['controller']=='groot'
            write(path,dict(task=task,controller='sonic'))
            with pytest.raises(ValueError,match='GR00T'):load(path)


def test_all_public_tasks_and_phases_bind_to_native_rules():
    from pathlib import Path
    import roboexperience_dojo
    from roboexperience_dojo.vendor.phase_completion.g1_task_scoring import load_rubric
    root=Path(roboexperience_dojo.__file__).parent
    mapping=json.loads((root/'task-numbering.json').read_text())
    tasks={t['id']:t for t in load_rubric()['tasks']}
    assert len(mapping['public_to_runtime'])==len(tasks)==40
    assert mapping['public_to_runtime']['H09']=='H10'
    assert mapping['public_to_runtime']['H10']=='H09'
    assert '脚踩垃圾桶踏板' in tasks[mapping['public_to_runtime']['H09']]['name']
    assert '小熊玩偶' in tasks[mapping['public_to_runtime']['H10']]['name']
    assert '抱箱' in tasks[mapping['public_to_runtime']['H10']]['name']
    phase_count=0
    for public,runtime in mapping['public_to_runtime'].items():
        assert mapping['runtime_to_public'][runtime]==public
        for phase in tasks[runtime]['phases']:
            public_phase=mapping['runtime_phase_to_public'][phase['id']]
            assert public_phase.startswith(public+'-')
            assert mapping['public_phase_to_runtime'][public_phase]==phase['id']
            phase_count+=1
    assert phase_count==129


def test_wrong_task_memory_rejected_before_model_or_actions(tmp_path):
    from types import SimpleNamespace
    from roboexperience_dojo.legacy.runner import run_remote_episode
    backend=SimpleNamespace(task=SimpleNamespace(task_id='H09'))
    bank=SimpleNamespace(bank={'task':'H10'})
    with pytest.raises(ValueError,match='Experience task mismatch'):
        run_remote_episode(backend,bank,tmp_path)
    assert not list(tmp_path.iterdir())
