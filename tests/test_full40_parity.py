import asyncio,ast,copy,json,os
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from roboexperience_dojo.legacy.decoupled import DecoupledGrootCommand,navigation_velocity
from roboexperience_dojo.legacy.nominal_ik import NominalRobot
from roboexperience_dojo.legacy.kinematics import bounded_position_ik
from roboexperience_dojo.legacy.context import compact
from roboexperience_dojo.legacy.tools import Session,create_server,interpolate
from roboexperience_dojo.legacy.validation import validate_control


def test_original_fk_and_free_ik_preserve_other_columns():
    robot=NominalRobot();command=np.zeros(36);command[31]=.76;command[7:14]=.2;command[21]=-.2
    xyz=robot.pose(command,'right')[:3,3]+[.005,0,.005]
    candidate,report,change=bounded_position_ik(robot,command,'right',xyz,.5)
    assert report['success'] and change<=.5
    np.testing.assert_array_equal(candidate[:21],command[:21]);np.testing.assert_array_equal(candidate[28:],command[28:])


def test_substep_interpolation_and_yaw_conditioning():
    robot=NominalRobot();start=np.zeros(36);start[31]=.76
    c=DecoupledGrootCommand(robot.kin,start,0.)
    row=start.copy();row[14]=.2;row[28:31]=[.1,.15,.2];row[32]=.2;row[34]=1;row[35]=3
    c.set_goal(row,0.,0.)
    assert c.get_action(0.)['upper_joint_targets'][14]==0.
    assert c.get_action(.01)['upper_joint_targets'][14]==pytest.approx(.1)
    assert c.get_action(.02)['upper_joint_targets'][14]==pytest.approx(.2)
    assert c.get_action(.02)['navigate_cmd'][2]==pytest.approx(.3)
    assert not np.allclose(c.get_action(.02)['torso_orientation_rpy'],row[28:31])
    np.testing.assert_array_equal(c.get_action(.02)['upper_joint_targets'],c.get_action(.02)['upper_joint_targets'])


def test_compaction_retains_current_and_citations():
    current={'role':'user','content':[{'type':'input_text','text':'CURRENT head-left'},{'type':'input_image','image_url':'live'}]}
    cycles=[[current]]+[[{'role':'user','content':[{'type':'input_text','text':'HISTORICAL'},{'type':'input_image','image_url':str(i)}]}] for i in range(12)]
    value=compact([],cycles)
    assert current in value
    assert sum(any(c['type']=='input_image' for c in x.get('content',[])) for x in value)==3


class Backend:
    task=SimpleNamespace(task_id='H01');interface={};terminal=False
    def __init__(self):self.rows=[];self.steps=0
    def state(self):return dict(step=self.steps,control_feedback={'last_accepted_command':[0.]*31+[.76,0,0,0,0]},native_env_steps=len(self.rows))
    def image(self):return b'png'
    def execute(self,rows):self.rows+=rows;self.steps+=1;return {'ok':True}


def test_public_h09_has_no_sonic_leg_reference_tool(tmp_path):
    backend=Backend();backend.task=SimpleNamespace(task_id='H09')
    backend.interface={'supports_leg_reference':True}
    server=create_server(Session(SimpleNamespace(identity={'kind':'online'}),backend,tmp_path))
    names={t.name for t in asyncio.run(server.list_tools())}
    assert 'execute_target' in names
    assert 'execute_leg_reference' not in names
    assert len(names)==10


def test_mcp_integral_float_and_rejected_fraction_do_not_move(tmp_path):
    backend=Backend();bank=SimpleNamespace(identity={'kind':'online'})
    session=Session(bank,backend,tmp_path);session.plan={'recorded':True};server=create_server(session)
    async def check():
        from mcp.server.mcpserver.exceptions import ToolError
        args=dict(command=backend.state()['control_feedback']['last_accepted_command'],steps=20.0,intent='interface test',observation_id=0)
        await server.call_tool('execute_target',args)
        assert len(backend.rows)==20
        args.update(steps=20.5,observation_id=1)
        with pytest.raises(ToolError):await server.call_tool('execute_target',args)
        assert len(backend.rows)==20
        args.update(steps=20,observation_id=0)
        with pytest.raises(ToolError):await server.call_tool('execute_target',args)
        assert len(backend.rows)==20
    asyncio.run(check())


def test_core_functions_are_source_equivalent():
    root=os.getenv('LEGACY_FULL40_SOURCE')
    if not root:pytest.skip('Explicit old combined40 source needed for equivalence audit')
    old=Path(root)/'src/roborag'
    from roboexperience_dojo.legacy import context,kinematics,api_recovery
    def bodies(path,names):
        return {n.name:ast.dump(n,include_attributes=False) for n in ast.parse(Path(path).read_text()).body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names}
    for original,module,names in [(old/'h02/runner.py',context,{'compact','model_content','labeled_images'}),(old/'h02/kinematics.py',kinematics,{'bounded_position_ik'}),(old/'benchmark_eval/api_recovery.py',api_recovery,{'post','retry_delay','error_details','wait_delay'})]:
        assert bodies(original,names)==bodies(module.__file__,names)


def test_http_recovery_uses_same_call_budget_and_no_physics(tmp_path,monkeypatch):
    import httpx
    from roboexperience_dojo.legacy import model_loop
    backend=Backend();original=backend.execute
    def execute(rows):
        value=original(rows);backend.terminal=True;return value
    backend.execute=execute
    session=Session(SimpleNamespace(identity={'kind':'online'}),backend,tmp_path);session.plan={'recorded':True}
    calls=[]
    def response(request):
        calls.append(dict(rows=len(backend.rows),payload=json.loads(request.content)))
        if len(calls)==1:return httpx.Response(524,request=request)
        command=backend.state()['control_feedback']['last_accepted_command']
        return httpx.Response(200,json=dict(status='completed',usage={'input_tokens':10,'output_tokens':2,'total_tokens':12},output=[dict(type='function_call',call_id='move',name='execute_target',arguments=json.dumps(dict(command=command,steps=20.0,intent='test',observation_id=0)))]),request=request)
    client=httpx.AsyncClient
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:client(transport=httpx.MockTransport(response),**kwargs))
    async def no_wait(*args):pass
    monkeypatch.setattr(model_loop,'wait_delay',no_wait)
    monkeypatch.setenv('GPT_API_KEY','test-only-key');monkeypatch.setenv('GPT_BASE_URL','https://example.test/v1')
    value=asyncio.run(model_loop.run_model(session,create_server(session),tmp_path,None,600,2,'test'))
    assert value=='TERMINATED' and len(calls)==2 and len(backend.rows)==20
    assert all(c['rows']==0 for c in calls)
    assert calls[0]['payload']==calls[1]['payload']
    usage=[json.loads(x) for x in (tmp_path/'usage.jsonl').read_text().splitlines()]
    assert usage[0]['usage'] is None and usage[1]['usage']['total_tokens']==12
    assert 'test-only-key' not in ''.join(p.read_text() for p in tmp_path.rglob('*.json'))
