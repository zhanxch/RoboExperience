"""Old MCP sensor/action contract bound to the official native environment."""
import io
from types import SimpleNamespace
import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation
from .tactile import hand_contact_feedback
from .rgbd import pixel_point

class ActionRejected(ValueError):pass

class Backend:
    def __init__(self,env):
        self.env=env;self.task=SimpleNamespace(task_id=env.task_id)
        self.interface=env.control.interface();self.robot=env.control.robot
        self.decision=0;self.uncertain=False;self.reset_heading=env.control.yaw()
        self.collect()

    @property
    def terminal(self):return self.env.terminal

    def collect(self):
        import mujoco as mj
        self.raw,self.rgb=self.env.observe()
        m,d,c=self.env.env.model,self.env.env.data,self.env.control.controller
        body=c.pelvis;r=d.xmat[body].reshape(3,3);yaw=self.env.control.yaw()
        velocity=np.zeros(6);mj.mj_objectVelocity(m,d,mj.mjtObj.mjOBJ_BODY,body,velocity,0)
        heading=Rotation.from_euler('z',yaw).as_matrix()
        self.depth=self.env.renderer.rgbd()
        self.public=dict(step=self.decision,state=np.r_[d.qpos[self.env.control.qadr],self.env.control.last[31]].tolist(),
            native_env_steps=self.env.steps,remaining_native_steps=max(0,self.env.max_steps-self.env.steps),
            media_fields={'head_stereo_left':0},control_feedback=self.env.control.feedback(),
            base_proprioception=dict(role='CURRENT_SIMULATED_ROBOT_PROPRIOCEPTION',heading_world_rad=yaw,
                reset_heading_world_rad=self.reset_heading,pelvis_rpy_rad=Rotation.from_matrix(r).as_euler('xyz').tolist(),
                base_height_m=float(d.xpos[body,2]),linear_velocity_heading_frame_m_s=(heading.T@velocity[3:]).tolist(),
                angular_velocity_world_rad_s=velocity[:3].tolist(),note='Measured robot motion, not the navigation command or environment object state.'),
            arm_bias_compensation=self.env.control.bias_feedback(),hand_tactile=hand_contact_feedback(m,d,mj),
            rgbd_calibration={k:v for k,v in self.depth.items() if k!='depth_data'})
        stream=io.BytesIO();Image.fromarray(self.rgb).save(stream,format='PNG');self.png=stream.getvalue()
        # Store each live frame once for post-episode lessons, not all API contexts.
        from ..io import write
        image_path=self.env.output/'evidence'/f'{self.decision:06d}.png'
        image_path.parent.mkdir(parents=True,exist_ok=True);image_path.write_bytes(self.png)
        write(image_path.with_suffix('.json'),self.public)

    def state(self):return self.public
    def image(self):return self.png
    def measure_pixel(self,u,v):return pixel_point(self.depth,u,v)

    def execute(self,rows):
        from ..actions import validate
        if self.uncertain:raise RuntimeError('Uncertain prior execution; blind retry forbidden')
        try:
            a=np.asarray(rows,float)
            if a.ndim!=2 or a.shape[1]!=36 or not 1<=len(a)<=100:raise ValueError('Expected 1..100 command36 rows')
            if len(a)>self.env.max_steps-self.env.steps:raise ValueError('Chunk exceeds remaining control budget')
            self.env.control.validate(rows,self.env.max_steps-self.env.steps)
        except (ValueError,TypeError) as exc:raise ActionRejected(str(exc)) from exc
        self.uncertain=True
        before=self.env.physics_steps
        self.env.execute(a,self.env.physics_steps,observe=False)
        self.decision+=1;self.collect();self.uncertain=False
        return dict(terminated=self.env.scoring.finished,truncated=self.env.steps>=self.env.max_steps,
            executed_rows=(self.env.physics_steps-before)/self.env.substeps,physics_steps=self.env.physics_steps-before)
