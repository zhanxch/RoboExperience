"""Explicit command36 contract, joint-name mapping and robot-only IK."""
import numpy as np
from .physics import copy_integration_state

HAND = ('thumb_0','thumb_1','thumb_2','middle_0','middle_1','index_0','index_1')
RIGHT_HAND = ('thumb_0','thumb_1','thumb_2','index_0','index_1','middle_0','middle_1')
ARM = ('shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw')
JOINTS = tuple([f'left_hand_{j}_joint' for j in HAND] + [f'right_hand_{j}_joint' for j in RIGHT_HAND]
               + [f'{s}_{j}_joint' for s in ('left','right') for j in ARM]
               + [f'waist_{j}_joint' for j in ('roll','pitch','yaw')])
COMMAND36 = JOINTS + ('base_height','forward_velocity','lateral_velocity','turning_flag','target_yaw')


def validate(command, limits):
    command = np.asarray(command, dtype=float)
    bounds = np.asarray(limits, dtype=float)
    if command.shape != (36,) or bounds.shape != (36,2) or not np.isfinite(command).all():
        raise ValueError('Expected 36 finite absolute command values and explicit limits')
    if not np.isfinite(bounds).all() or (bounds[:,0] > bounds[:,1]).any():
        raise ValueError('Invalid command limits')
    if (command < bounds[:,0]-1e-9).any() or (command > bounds[:,1]+1e-9).any() or command[34] not in (0,1):
        raise ValueError('command36 exceeds bounded interface; no clipping or execution')
    return command.copy()


def interpolate(previous, target, steps, limits):
    if type(steps) is not int or not 1 <= steps <= 100:
        raise ValueError('steps must be an integer in 1..100')
    target = validate(target, limits)
    previous = validate(previous, limits)
    rows = previous + np.linspace(1/steps,1,steps)[:,None]*(target-previous)
    rows[:,34] = target[34]
    return rows


class Command36Controller:
    def __init__(self, env, controller, base_limits, joint_prefix='g1_'):
        self.env, self.controller = env, controller
        self.joint_ids = [env.model.joint(joint_prefix+n).id for n in JOINTS]
        self.qadr = env.model.jnt_qposadr[self.joint_ids]
        # Resolve actuator by transmitted joint ID; never assume model actuator ordering.
        self.actuator_ids = []
        for jid in self.joint_ids[:28]:
            matches = np.flatnonzero(env.model.actuator_trnid[:,0] == jid)
            if len(matches) != 1:
                raise ValueError('Expected one actuator per upper-body joint')
            self.actuator_ids.append(int(matches[0]))
        limits = env.model.jnt_range[self.joint_ids].copy()
        if not np.all(env.model.jnt_limited[self.joint_ids]):
            raise ValueError('Explicit finite joint limits are required')
        self.limits = np.concatenate([limits, np.asarray(base_limits,float)])
        if self.limits.shape != (36,2):
            raise ValueError('Five base command bounds are required')
        self.last = np.r_[env.data.qpos[self.qadr], controller.height, 0.,0.,0., self.yaw()]
        validate(self.last,self.limits)

    def yaw(self):
        from scipy.spatial.transform import Rotation
        q = self.env.data.xquat[self.controller.pelvis]
        return float(Rotation.from_quat(q[[1,2,3,0]]).as_euler('xyz')[2])

    def set(self, command):
        command = validate(command,self.limits)
        self.controller.set_upper_targets({self.env.model.actuator(a).name:float(q) for a,q in zip(self.actuator_ids,command[:28])})
        self.controller.height = float(command[31])
        # GR00T's rpy is roll,pitch,yaw; world-heading error is a yaw-rate command.
        self.controller.rpy[:] = command[28:31]
        error = np.arctan2(np.sin(command[35]-self.yaw()),np.cos(command[35]-self.yaw()))
        yaw_rate = float(np.clip(1.5*error,-.6,.6)) if command[34] else 0.
        self.controller.set_velocity(float(command[32]),float(command[33]),yaw_rate)
        self.last = command

    def interface(self):
        return dict(action_space='g1-dex3-command36-groot-v1', frequency_hz=50,
                    columns=list(COMMAND36), limits=self.limits.tolist(), max_segment_steps=100,
                    waist_semantics='nominal GR00T rpy references', heading_semantics='world yaw; bounded proportional yaw-rate servo',
                    last_accepted_command=self.last.tolist())


def solve_palm_target(model, data, *, joint_names, palm_body, torso_body, position_torso,
                      quaternion_wxyz=None, max_joint_change=.5):
    """Bounded nominal IK on a private MjData copy. No scene collision guarantee."""
    import mujoco as mj
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation
    target = np.asarray(position_torso,float)
    if target.shape != (3,) or not np.isfinite(target).all() or not 0 < max_joint_change <= 1.2 or len(joint_names)!=7:
        raise ValueError('Expected finite torso xyz, seven arm joints and a bounded joint change')
    copy = mj.MjData(model)
    copy_integration_state(model,data,copy)
    palm,torso = model.body(palm_body).id,model.body(torso_body).id
    qa = model.jnt_qposadr[[model.joint(n).id for n in joint_names]]
    ranges = model.jnt_range[[model.joint(n).id for n in joint_names]]
    q0 = copy.qpos[qa].copy()
    mj.mj_forward(model,copy)
    rotation = copy.xmat[torso].reshape(3,3).copy()
    destination = copy.xpos[torso] + rotation @ target
    if quaternion_wxyz is None:
        desired_rotation = copy.xmat[palm].reshape(3,3).copy()
    else:
        q=np.asarray(quaternion_wxyz,float)
        if q.shape!=(4,) or not np.isfinite(q).all() or abs(np.linalg.norm(q)-1)>.01:
            raise ValueError('Expected normalized wxyz quaternion')
        desired_rotation=rotation@Rotation.from_quat(q[[1,2,3,0]]).as_matrix()
    def residual(q):
        copy.qpos[qa]=q
        mj.mj_forward(model,copy)
        dr=Rotation.from_matrix(desired_rotation@copy.xmat[palm].reshape(3,3).T).as_rotvec()
        return np.r_[copy.xpos[palm]-destination,.15*dr]
    result=least_squares(residual,q0,bounds=(np.maximum(ranges[:,0],q0-max_joint_change),np.minimum(ranges[:,1],q0+max_joint_change)),max_nfev=150)
    error=residual(result.x)
    return dict(success=bool(np.linalg.norm(error[:3])<.015 and np.linalg.norm(error[3:])/.15<.15),
                joint_names=joint_names, joint_targets=result.x.tolist(), position_error_m=float(np.linalg.norm(error[:3])),
                warning='Nominal IK only; no execution, collision checking or grasp guarantee')
