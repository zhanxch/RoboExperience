"""Runs unchanged native scorer code with synthetic evidence, not simulated tasks."""
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import numpy as np
import pytest
from roboexperience_dojo.benchmark import restore_physics, classify
from roboexperience_dojo.io import digest

@pytest.fixture(scope='module')
def source():
    root=os.getenv('HUMANOIDDOJO_BENCHMARK_SOURCE')
    if not root:pytest.skip('Set HUMANOIDDOJO_BENCHMARK_SOURCE to validate actual native code')
    def get(path):return subprocess.check_output(['git','show','HEAD:'+path],cwd=root)
    return get

def function(source,name):
    node=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name==name)
    ns={'hashlib':hashlib}
    exec(compile(ast.Module(body=[node],type_ignores=[]),'<unchanged-native-function>','exec'),ns)
    return ns[name]

@pytest.fixture(scope='module')
def native_scorer(source,tmp_path_factory):
    out=tmp_path_factory.mktemp('native-scorer')
    inventory=json.loads(source('resources/scene-bundles/full40-render-control.json'))
    names={'g1_task_scoring.py','g1_phase_completion.py','g1_equal_quality.py','g1_scoring_copy.py',
           'configs/g1_task_scoring_rubric_20261201_unified_equal_weights.json',
           'configs/g1_task_scoring_thresholds_20261201_unified_equal_weights.json',
           'configs/g1_task_scoring_regrasp_policy.json'}
    prefix='bundle/runtime_assets/tools/'
    copied=set()
    for entry in inventory['code_files']:
        if entry['path'].startswith(prefix) and entry['path'][len(prefix):] in names:
            relative=entry['path'][len(prefix):];raw=source(entry['source'])
            assert hashlib.sha256(raw).hexdigest()==entry['sha256']
            p=out/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw);copied.add(relative)
    assert copied==names
    sys.path.insert(0,str(out))
    import g1_task_scoring
    return g1_task_scoring

@pytest.mark.parametrize('task',[f'{family}{n:02}' for family in 'HORI' for n in range(1,11)])
def test_native_forty_task_scoring_and_unknown_quality(native_scorer,source,task):
    scorer=native_scorer.TaskScorer(task,mode='autonomous');scorer.start(0.)
    evidence=dict(sim_time=1.,phases={p['id']:{'complete':True,'evidence':{'synthetic_fixture':True},'reason':'fixture'} for p in scorer.task['phases']},terminal=True,constraints_ok=True)
    scorer.update(evidence)
    snapshot=scorer.finish('completed')
    classify_native=function(source('runtime/scene-bundles/full40-render-control/runtime_assets/tools/g1_humanoidbench_eval.py'),'_scored_outcome')
    assert classify_native(snapshot)==('PASS',True)
    assert snapshot['official_score']==pytest.approx(100.)  # Completed stages need no quality measurements.
    assert snapshot['scoring_policy']['quality_affects_score'] is False
    for p in scorer.task['phases']:scorer.set_quality(p['id'],0,0,reviewer='synthetic-unit-test')
    full=scorer.snapshot()
    assert full['official_score']==pytest.approx(100.)
    assert classify('PASS','native_terminal',full)=='PASS'


def test_restore_matches_official_physics_fields(source,robot,tmp_path):
    native_source=source('runtime/scene-bundles/full40-render-control/python/full40.py')
    restore=function(native_source,'restore');restore.__globals__['file_sha']=function(native_source,'file_sha')
    m,d=robot.model,robot.data
    packet={'model_'+n:getattr(m,n).copy() for n in ('body_pos','body_quat','geom_pos','geom_quat','geom_rgba','geom_group','geom_contype','geom_conaffinity')}
    packet.update({'data_'+n:getattr(d,n).copy() for n in ('qpos','qvel','act','ctrl','qacc_warmstart','mocap_pos','mocap_quat','eq_active')})
    packet.update(ink_erased=robot.whiteboard.erased.copy(),magnet_previous=robot.magnet.previous.copy(),magnet_previous_drag=robot.magnet.previous_drag.copy())
    packet['data_qpos'][:]=.2
    path=tmp_path/'initial.npz';np.savez(path,**packet);case={'path':str(path),'sha256':digest(path)}
    robot.whiteboard.reset=lambda m:None
    from types import SimpleNamespace
    state_view=SimpleNamespace(data=d,qa=np.zeros(43,dtype=int),hand_targets=np.zeros(14),grasp_assist=SimpleNamespace(data=d))
    restore(robot,state_view,case);expected=d.qpos.copy()
    d.qpos[:]=.6
    restore_physics(robot,case)
    np.testing.assert_array_equal(d.qpos,expected)
    assert d.time==0


def test_runtime_lifecycle_signatures(source):
    tree=ast.parse(source('runtime/scene-bundles/full40-render-control/runtime_assets/tools/g1_scoring_runtime.py'))
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='ScoringRuntime')
    methods={n.name:n for n in cls.body if isinstance(n,ast.FunctionDef)}
    assert {'capture_step','tick','start','finish','finalize','mark_execution_frozen'}<=methods.keys()
    assert 'quality_reference' in [a.arg for a in methods['__init__'].args.kwonlyargs]
