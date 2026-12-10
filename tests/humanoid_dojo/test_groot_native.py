"""Real native GR00T ONNX inference on a synthetic G1-shaped interface fixture."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import numpy as np
import pytest
mj = pytest.importorskip("mujoco")
from roboexperience_dojo.actions import Command36Controller


def test_real_native_groot_command36(tmp_path):
    pytest.importorskip('onnxruntime')
    repo=os.getenv('HUMANOIDDOJO_BENCHMARK_SOURCE');weights=os.getenv('GROOT_WEIGHTS_ROOT')
    if not repo or not weights:pytest.skip('Explicit native source and verified GR00T weights required')
    from roboexperience_dojo import benchmark
    lock=json.loads(Path(benchmark.__file__).with_name('compatibility.lock.json').read_text())
    root=tmp_path/'runtime';module_path=root/'humanoidbench/controllers/groot_wbc.py';module_path.parent.mkdir(parents=True)
    rel='runtime/scene-bundles/full40-render-control/runtime_assets/humanoidbench/humanoidbench/controllers/groot_wbc.py'
    module_path.write_bytes(subprocess.check_output(['git','show','HEAD:'+rel],cwd=repo))
    for item in lock['controller_weights']:
        p=Path(weights)/Path(item['path']).name
        assert hashlib.sha256(p.read_bytes()).hexdigest()==item['sha256']
        dest=root/'models/groot_wbc'/p.name;dest.parent.mkdir(parents=True,exist_ok=True);os.link(p,dest)
    spec=importlib.util.spec_from_file_location('_tested_native_groot',module_path);native=importlib.util.module_from_spec(spec);spec.loader.exec_module(native)
    names=[s+'_'+p+'_joint' for s in ('left','right') for p in ('hip_pitch','hip_roll','hip_yaw','knee','ankle_pitch','ankle_roll')]
    names+=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']
    names += [s+'_'+p+'_joint' for s in ('left','right') for p in ('shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw')]
    names += [s+'_hand_'+p+'_joint' for s in ('left','right') for p in ('thumb_0','thumb_1','thumb_2','index_0','index_1','middle_0','middle_1')]
    bodies=''.join(f'<body pos="{i*.04} 0 0"><joint name="g1_{n}" range="-3 3"/><geom type="sphere" size=".01" mass=".1"/></body>' for i,n in enumerate(names))
    actuators=''.join(f'<motor name="g1_{n}" joint="g1_{n}"/>' for n in names)
    m=mj.MjModel.from_xml_string(f'<mujoco><compiler angle="radian"/><option timestep=".002" gravity="0 0 0"/><worldbody><body name="g1_pelvis" pos="0 0 .74"><freejoint/><geom type="sphere" size=".05" mass="2"/>{bodies}</body></worldbody><actuator>{actuators}</actuator></mujoco>')
    d=mj.MjData(m);mj.mj_forward(m,d)
    env=SimpleNamespace(model=m,data=d,robot=True,step=lambda:mj.mj_step(m,d))
    before=d.qpos.copy();wbc=native.GrootWBC(env);wbc.reset(initialize_pose=False)
    np.testing.assert_array_equal(d.qpos,before)
    adapter=Command36Controller(env,wbc,[[.45,.85],[-.4,.4],[-.25,.25],[0,1],[-np.pi,np.pi]])
    command=adapter.last.copy();command[14]=.1;adapter.set(command)
    for _ in range(10):wbc.update();env.step()
    assert d.time==pytest.approx(.02) and np.isfinite(wbc.action).all() and len(wbc.action)==15
    assert wbc.target[m.actuator('g1_left_shoulder_pitch_joint').id]==pytest.approx(.1)
    assert wbc.mode=='Balance'
    command[32]=.2;adapter.set(command);wbc.update()
    assert wbc.mode=='Walk' and np.isfinite(d.ctrl).all()
