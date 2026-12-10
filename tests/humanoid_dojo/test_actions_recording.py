import numpy as np
import pytest
mj = pytest.importorskip("mujoco")
from roboexperience_dojo.actions import validate,interpolate,COMMAND36
from roboexperience_dojo.recording import Recorder,verify,restored_states


def test_name_mapping_and_interpolation(robot):
    target=robot.control.last.copy();target[0]=.3;target[14]=.5;target[34]=1;target[35]=1
    rows=interpolate(robot.control.last,target,10,robot.control.limits)
    assert len(COMMAND36)==36 and rows.shape==(10,36)
    assert np.all(rows[:,34]==1)
    robot.control.set(rows[-1])
    assert robot.controller.targets['motor0']==.3
    assert robot.controller.targets['motor14']==.5
    assert robot.controller.velocity[-1]==.6
    assert robot.data.time==0

@pytest.mark.parametrize('bad',[float('nan'),100.])
def test_rejected_action_no_physics(robot,bad):
    command=robot.control.last.copy();command[32]=bad
    with pytest.raises(ValueError):validate(command,robot.control.limits)
    assert robot.data.time==0


def test_compact_record_restore_and_tamper(robot,tmp_path,monkeypatch):
    folder=tmp_path/'recording';r=Recorder(robot,folder,chunk_size=2)
    r.capture(robot.control.last);r.capture(robot.control.last)
    for step in range(3):
        for _ in range(10):robot.step()
        if step==1:robot.model.geom_rgba[0,3]=0
        r.capture(robot.control.last)
    r.close();r.close()
    assert verify(folder)['samples']==4
    assert not list(folder.glob('*.mjb'))
    # Forward restoration is permitted, physics integration is not.
    monkeypatch.setattr(mj,'mj_step',lambda *a,**k:pytest.fail('offline replay advanced physics'))
    restored=[]
    for m,d,_ in restored_states(folder):restored.append((d.time,d.qpos.copy(),m.geom_rgba.copy()))
    assert restored[-1][0]==robot.data.time
    np.testing.assert_allclose(restored[-1][1],robot.data.qpos)
    assert restored[-1][2][0,3]==0 and restored[0][2][0,3]>0
    with np.load(folder/'states-00000.npz') as z:
        assert 'qpos' not in z and 'body_xpos' not in z and 'contacts' not in z
    with (folder/'states-00000.npz').open('ab') as f:f.write(b'changed')
    with pytest.raises(ValueError,match='chunk changed'):verify(folder)
