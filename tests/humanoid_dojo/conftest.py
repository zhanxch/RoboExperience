from types import SimpleNamespace
import pytest

@pytest.fixture
def robot(tmp_path):
    np = pytest.importorskip("numpy")
    mj = pytest.importorskip("mujoco")
    from roboexperience_dojo.actions import JOINTS, Command36Controller
    # A small articulated fixture tests actual MuJoCo state and name lookup,
    # not balance policy performance or benchmark task success.
    bodies=''.join(f'<body name="b{i}" pos="{i*.03} 0 .2"><joint name="g1_{n}" range="-2 2"/><geom type="sphere" size=".01" mass=".1"/></body>' for i,n in enumerate(JOINTS))
    actuators=''.join(f'<position name="motor{i}" joint="g1_{n}" kp="10"/>' for i,n in reversed(list(enumerate(JOINTS))))
    model=mj.MjModel.from_xml_string(f'<mujoco><compiler angle="radian"/><option timestep=".002" gravity="0 0 0"/><worldbody><body name="g1_pelvis">{bodies}</body><camera name="ego" pos="1 -2 1" xyaxes="1 0 0 0 .5 1"/></worldbody><actuator>{actuators}</actuator></mujoco>')
    data=mj.MjData(model);mj.mj_forward(model,data)
    source=tmp_path/'source.mjb';mj.mj_saveModel(model,str(source),None)
    env=SimpleNamespace(model=model,data=data,model_path=source,whiteboard=SimpleNamespace(erased=np.zeros(0,dtype=bool),geoms=[]),
        magnet=SimpleNamespace(previous=np.zeros(3),previous_drag=np.zeros(6)),step=lambda:mj.mj_step(model,data))
    class Controller:
        pelvis=model.body('g1_pelvis').id
        height=.74
        rpy=np.zeros(3)
        def set_upper_targets(self,targets):self.targets=targets
        def set_velocity(self,*v):self.velocity=v
        def update(self):
            for name,q in getattr(self,'targets',{}).items():data.ctrl[model.actuator(name).id]=q
    env.controller=Controller()
    env.control=Command36Controller(env,env.controller,[[.4,.9],[-.5,.5],[-.3,.3],[0,1],[-3.142,3.142]])
    return env
