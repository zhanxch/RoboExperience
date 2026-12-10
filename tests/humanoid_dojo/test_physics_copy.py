import pytest
mj = pytest.importorskip("mujoco")
import numpy as np
from roboexperience_dojo.physics import copy_integration_state
from roboexperience_dojo.actions import solve_palm_target


def test_copy_and_ik_do_not_advance_or_mutate_live_data(monkeypatch):
    chain='<body name="torso">'
    for i in range(7):
        chain+=f'<body name="b{i}" pos=".05 0 0"><joint name="j{i}" axis="0 0 1" range="-2 2"/><geom size=".02"/>'
    chain+='<body name="palm" pos=".05 0 0"/>'+'</body>'*8
    m=mj.MjModel.from_xml_string('<mujoco><compiler angle="radian"/><worldbody>'+chain+'</worldbody></mujoco>')
    d=mj.MjData(m);d.time=1.25;d.qpos[:]=.05;mj.mj_forward(m,d)
    spec=mj.mjtState.mjSTATE_INTEGRATION
    before=np.empty(mj.mj_stateSize(m,spec));mj.mj_getState(m,d,before,spec)
    monkeypatch.setattr(mj,'mj_step',lambda *a,**k:(_ for _ in ()).throw(AssertionError('unexpected physics step')))
    target=mj.MjData(m);copy_integration_state(m,d,target)
    np.testing.assert_allclose(target.xpos,d.xpos)
    goal=d.xpos[m.body('palm').id]-d.xpos[m.body('torso').id]
    result=solve_palm_target(m,d,joint_names=[f'j{i}' for i in range(7)],palm_body='palm',torso_body='torso',position_torso=goal)
    assert result['success']
    after=np.empty_like(before);mj.mj_getState(m,d,after,spec)
    np.testing.assert_array_equal(before,after)
