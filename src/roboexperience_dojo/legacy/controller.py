"""Portable binding of the original decoupled, staged and bias-compensated WBC."""
from types import SimpleNamespace
import numpy as np
from ..actions import JOINTS, COMMAND36, validate
from .nominal_ik import NominalRobot
from .decoupled import DecoupledGrootCommand, contract_metadata
from .staged_groot import staged_groot
from .control import enable_arm_bias_compensation, compensation_feedback


class LegacyController:
    def __init__(self, env, output):
        self.env=env
        self.controller=c=staged_groot(env)
        c.reset(initialize_pose=False)
        self.joint_ids=[env.model.joint('g1_'+n).id for n in JOINTS]
        self.qadr=env.model.jnt_qposadr[self.joint_ids]
        mapping={int(j):i for i,j in enumerate(c.allj)}
        self.actuator_ids=np.array([mapping[j] for j in self.joint_ids[:28]])
        expected=[f'{s}_{j}_joint' for s in ('left','right') for j in ('hip_pitch','hip_roll','hip_yaw','knee','ankle_pitch','ankle_roll')]+['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']+list(JOINTS[14:28])
        if [env.model.joint(j).name.removeprefix('g1_') for j in c.joints]!=expected:
            raise ValueError('Native GR00T observation joint order does not match the pinned policy')
        limits=env.model.jnt_range[self.joint_ids].copy()
        limits[28:31,0]=np.maximum(limits[28:31,0],-.35)
        limits[28:31,1]=np.minimum(limits[28:31,1],.35)
        # Legacy yaw has no +/-pi gate: error wrapping is done by navigation_velocity.
        self.limits=np.r_[limits,[[c.reset_height-.08,c.reset_height+.04],[-.3,.3],[-.3,.3],[0,1],[-1e300,1e300]]]
        self.last=np.r_[env.data.qpos[self.qadr],c.height,0.,0.,0.,self.yaw()]
        import mujoco as mj
        from pathlib import Path
        from .model_validation import check_kinematics
        holder=SimpleNamespace(directory=Path(output),sim=SimpleNamespace(m=env.model,d=env.data,c=c,mj=mj))
        (Path(output)/'native').mkdir(parents=True,exist_ok=True)
        check_kinematics(holder)
        self.robot=NominalRobot(Path(output)/'native/current_robot.json')
        self.decoupled=DecoupledGrootCommand(self.robot.kin,self.last,float(env.data.time))
        self.runtime=SimpleNamespace(task=SimpleNamespace(native={'controller':'groot'}),
            sim=SimpleNamespace(c=c,m=env.model,d=env.data),bridge=SimpleNamespace(upper=self.actuator_ids))
        enable_arm_bias_compensation(self.runtime)

    def yaw(self):
        r=self.env.data.xmat[self.controller.pelvis].reshape(3,3)
        return float(np.arctan2(r[1,0],r[0,0]))

    def validate(self,rows,remaining):
        from .validation import validate_control
        return validate_control({'actions':rows},remaining,self.interface())

    def set(self,command):
        self.validate([np.asarray(command).tolist()],1)
        self.last=np.asarray(command,float).copy()
        self.decoupled.set_goal(self.last,float(self.env.data.time),self.yaw())

    def update(self):
        c=self.controller
        command=self.decoupled.get_action(float(self.env.data.time))
        c.target[self.actuator_ids]=command['upper_joint_targets']
        c.rpy[:]=command['torso_orientation_rpy']
        c.root_reference.height_goal=command['base_height_command']
        c.set_velocity(*command['navigate_cmd'])
        c.update()

    def feedback(self):return self.decoupled.feedback(self.controller)
    def bias_feedback(self):return compensation_feedback(self.runtime)

    def interface(self):
        return {**contract_metadata(),
            'single_lift_attempt':False,'upper_joint_names':list(JOINTS[:28]),
            'joint_limits':self.env.model.jnt_range[self.joint_ids[:28]].tolist(),
            'waist_joint_limits':self.env.model.jnt_range[self.joint_ids[28:]].tolist(),
            'height_bounds':self.limits[31].tolist(),'waist_reference_bound':.35,
            'planar_velocity_bound':.3,'turning_flag':[0,1],
            'physics_row_s':.02,'total_rows':9000,'simulation_limit_s':180,
            'inference_advances_physics':False,'physical_variant':'native_benchmark',
            'extra_manipulation_failure_policy':False,'friction_variant':{'enabled':False,'sliding_multiplier':1.0},
            'physics_backend':'mujoco','camera_backend':'isaac'}
