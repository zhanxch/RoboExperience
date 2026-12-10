"""Original nominal arm IK; portable robot card and by-name action mapping."""
from pathlib import Path
import json
import numpy as np
from scipy.spatial.transform import Rotation
from .kinematics_tool import RobotKinematics
from ..actions import JOINTS

class NominalRobot:
    def __init__(self,card=None):
        path=Path(card) if card is not None else Path(__file__).with_name('robot.json')
        self.kin=RobotKinematics.from_file(str(path))
        self.action_names=list(JOINTS) + ['base_height','forward_velocity','lateral_velocity','turning_flag','target_yaw']

    def q_from(self,vector):
        x=np.asarray(vector,float)
        if x.shape not in [(32,),(36,)] or not np.isfinite(x).all():
            raise ValueError('Expected finite policy state32 or command36')
        q=np.zeros(len(self.kin.names))
        for j in range(28): q[self.kin.indices[self.action_names[j]]]=x[j]
        # DO NOT set nominal waist joints from x[28:31], or translate by x[31].
        return q

    def pose(self,vector,side='right'):
        poses=self.kin.fk(self.q_from(vector))
        return np.linalg.inv(poses['torso_link'])@poses[f'{side}_hand_palm_link']

    def jacobian(self,vector,side='right',eps=1e-5):
        x=np.asarray(vector,float);base=self.pose(x,side);start=21 if side=='right' else 14
        J=np.zeros((6,7))
        for i in range(7):
            y=x.copy();y[start+i]+=eps;p=self.pose(y,side)
            J[:3,i]=(p[:3,3]-base[:3,3])/eps
            J[3:,i]=Rotation.from_matrix(p[:3,:3]@base[:3,:3].T).as_rotvec()/eps
        return J

    def nudge(self,command,delta_xyz,side='right',rotation_vector=None,max_joint_change=.25):
        """Small explicitly chosen torso-frame change, maintaining palm attitude.
        Bounded IK is a candidate, not proof of reachability under contact or AMO.
        <=5cm delta is a local trust restriction, NOT scene clearance. The default
        <=.25rad change check rejects rather than clips. All other commands are
        preserved, including continuous fingers, torso, height, movement flags.
        """
        x=np.asarray(command,float)
        if x.shape!=(36,) or not np.isfinite(x).all(): raise ValueError('Require complete finite command36')
        delta=np.asarray(delta_xyz,float)
        if delta.shape!=(3,) or not np.isfinite(delta).all() or np.linalg.norm(delta)>.05:
            raise ValueError('Specify finite torso-frame local delta within 5cm; not an absolute scene pose')
        if side not in ['left','right']: raise ValueError('Invalid side')
        q=self.q_from(x);p=self.kin.fk(q);torso=p['torso_link'];target=self.pose(x,side)
        target[:3,3]+=delta
        if rotation_vector is not None:
            r=np.asarray(rotation_vector,float)
            if r.shape!=(3,) or not np.isfinite(r).all() or np.linalg.norm(r)>.3:
                raise ValueError('Local rotation vector must be finite and <=.3rad')
            target[:3,:3]=Rotation.from_rotvec(r).as_matrix()@target[:3,:3]
        start=21 if side=='right' else 14;joints=self.action_names[start:start+7]
        result=self.kin.ik(q,f'{side}_hand_palm_link',torso@target,joints,max_nfev=150)
        candidate=x.copy();qout=np.asarray(result['qpos'])
        candidate[start:start+7]=[qout[self.kin.indices[n]] for n in joints]
        change=float(np.max(np.abs(candidate[start:start+7]-x[start:start+7])))
        result.pop('qpos');result['max_arm_joint_change_rad']=change
        result['candidate_allowed_by_local_checks']=bool(result['success'] and change<=max_joint_change)
        result['torso_frame_target']=target.tolist()
        result['warning']='Nominal local arm candidate only. No collision/contact/camera/base truth; fresh policy must inspect and choose a gradual command.'
        return candidate,result
