from types import SimpleNamespace
import json
import numpy as np
import pytest
from roboexperience_dojo.benchmark import NativeEnvironment, classify
from roboexperience_dojo.runner import run_episode
from roboexperience_dojo.api import CallBudgetExceeded

class Score:
    def __init__(self,stop=None):self.finished=False;self.captures=0;self.stop=stop;self.frozen=False
    def capture_step(self):
        self.captures+=1
        if self.captures==self.stop:self.finished=True
    def tick(self,force=False):pass
    def finish(self,reason,invalid=False):self.finished=True;self.invalid=invalid
    def mark_execution_frozen(self,reason):self.frozen=True
    def finalize(self):return {'valid':not self.invalid,'terminal':False,'terminated':False}


def backend(robot,tmp_path,stop=None):
    env=NativeEnvironment.__new__(NativeEnvironment)
    env.output=tmp_path/'episode';env.output.mkdir()
    env.env=robot;env.control=robot.control;env.scoring=Score(stop)
    env.steps=env.physics_steps=0;env.max_steps=3;env.substeps=10;env.closed=False
    env.recorder=None;env.native_adapter=None;env.task_id='H01'
    env.installation=SimpleNamespace(mapping={'H01':'H01'})
    env.renderer=SimpleNamespace(render=lambda:np.zeros((8,8,3),np.uint8),close=lambda:None)
    env.native_outcome=lambda s:('INVALID',None) if not s['valid'] else ('FAIL',False)
    return env


def test_full_segment_preflight_and_default_no_replay(robot,tmp_path):
    env=backend(robot,tmp_path)
    good=env.control.last.copy();bad=good.copy();bad[32]=10
    with pytest.raises(ValueError):env.execute([good,bad],0)
    assert env.physics_steps==0 and robot.data.time==0 and env.scoring.captures==0
    state,_=env.execute([good]*2,0)
    assert env.steps==2 and env.physics_steps==20 and env.scoring.captures==20
    assert 'objects' not in state and 'native_score' not in state
    with pytest.raises(ValueError,match='Stale'):env.execute([good],0)
    env.close('model_budget')
    assert env.scoring.frozen and not (env.output/'trajectory').exists()
    result=json.loads((env.output/'result.json').read_text())
    assert result['status']=='BUDGET_EXHAUSTED'


def test_native_mid_segment_termination(robot,tmp_path):
    env=backend(robot,tmp_path,stop=13)
    env.execute([env.control.last]*3,0)
    assert env.physics_steps==13 and env.steps==1 and env.scoring.captures==13
    env.close('native_terminal')


def test_initial_observation_failure_closes(robot,tmp_path):
    env=backend(robot,tmp_path)
    def fail():raise RuntimeError('render failed')
    env.renderer.render=fail
    with pytest.raises(RuntimeError,match='render failed'):run_episode(env,None,None,env.output,{})
    assert env.closed
    assert json.loads((env.output/'result.json').read_text())['status']=='ERROR'


def test_execution_exception_never_retried(robot,tmp_path):
    env=backend(robot,tmp_path)
    image=tmp_path/'demo.png'
    from PIL import Image
    Image.new('RGB',(8,8)).save(image)
    bank=SimpleNamespace(path=tmp_path/'bank.json',bank={'episodes':[{'instruction':'lift box'}]},
        retrieve=lambda **k:{'memories':[{'source':'demo:p01'}]},
        reference=lambda s:{'frames':[{'frame':0,'image':'demo.png'}]})
    def call(name,args,cid):return dict(type='function_call',name=name,arguments=json.dumps(args),call_id=cid)
    class Client:
        calls=0
        def request(self,*a,**k):
            self.calls+=1
            if self.calls==1:return {'output':[call('retrieve_evidence',{},'a'),call('read_action_reference',{'source':'demo:p01'},'b'),call('record_plan',{'steps':['lift']},'c')]}
            if self.calls==2:return {'output':[call('execute_target',{'command':env.control.last.tolist(),'steps':2,'intent':'lift','observation_id':0},'d')]}
            pytest.fail('Uncertain execution was retried')
    invocations=[]
    def fail_after_step(rows,obs):
        invocations.append(1);robot.step();env.physics_steps+=1
        raise RuntimeError('lost connection after a step')
    env.execute=fail_after_step
    with pytest.raises(RuntimeError,match='lost connection'):run_episode(env,bank,Client(),env.output,{})
    assert len(invocations)==1 and env.closed and env.physics_steps==1
    assert not list((env.output/'observations').glob('*.png'))


def test_classification_never_fills_unknown_score():
    assert classify('INVALID','system_error',{})=='ERROR'
    assert classify('REVIEW','native_terminal',{})=='REVIEW'
    assert classify('PASS','native_terminal',{})=='PASS'
