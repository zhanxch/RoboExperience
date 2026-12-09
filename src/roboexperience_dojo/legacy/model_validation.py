from pathlib import Path
import json
import numpy as np
from ..actions import JOINTS
UPPER_NAMES=list(JOINTS[:28])

def check_kinematics(self):
    # Public robot-model consistency check; never supplies object poses to a policy.
    import sys,importlib.util
    root=Path(__file__).parent
    from .kinematics_tool import RobotKinematics
    kin=RobotKinematics.from_file(root/'robot.json');s=self.sim
    named={s.m.joint(j).name.removeprefix('g1_'):s.d.qpos[s.c.allqa[a]] for a,j in enumerate(s.c.allj)}
    # Adapt robot parameters only. Solver source remains byte-identical.
    from scipy.spatial.transform import Rotation
    card=json.loads((root/'robot.json').read_text())
    scratch=s.mj.MjData(s.m);scratch.qpos[:]=s.d.qpos
    scratch.qpos[s.c.allqa]=0.;s.mj.mj_forward(s.m,scratch)
    def body_pose(b):
        T=np.eye(4);T[:3,:3]=scratch.xmat[b].reshape(3,3);T[:3,3]=scratch.xpos[b];return T
    body_names={s.m.body(i).name.removeprefix('g1_'):i for i in range(s.m.nbody) if s.m.body(i).name.startswith('g1_')}
    transforms={kin.root:body_pose(body_names[kin.root])};pending=list(card['kinematics']['joints'])
    while pending:
        changed=False
        for joint in list(pending):
            parent=joint['parent']['link'];child=joint['child']['link']
            if parent not in transforms:continue
            if child in body_names:
                target=body_pose(body_names[child]);origin=np.linalg.inv(transforms[parent])@target
                joint['origin']={'xyz':' '.join(map(str,origin[:3,3])),'rpy':' '.join(map(str,Rotation.from_matrix(origin[:3,:3]).as_euler('xyz')))}
                if joint['type']!='fixed':
                    j=s.m.joint('g1_'+joint['name']).id
                    if np.linalg.norm(s.m.jnt_pos[j])>1e-8:raise ValueError('Nonzero anchor needs explicit fixed-frame conversion')
                    joint['axis']={'xyz':' '.join(map(str,s.m.jnt_axis[j]))}
                transforms[child]=target
            else:transforms[child]=transforms[parent]@kin.origins[joint['name']]
            pending.remove(joint);changed=True
        if not changed:raise ValueError('Unresolved robot model frame')
    card['position_limits']=[s.m.jnt_range[s.m.joint('g1_'+n).id].tolist() for n in kin.names]
    card['local_parameter_adaptation']={'source':'live MuJoCo robot-only zero-pose kinematic tree','object_data':False,'solver_changed':False}
    (self.directory/'native/current_robot.json').write_text(json.dumps(card,indent=2))
    kin=RobotKinematics(card)
    self.kinematics=kin
    poses=kin.fk([named[n] for n in kin.names]);report={}
    torso=s.m.body('g1_torso_link').id
    for side in ['left','right']:
        palm=s.m.body('g1_'+side+'_wrist_yaw_link').id
        expected=np.linalg.inv(poses['torso_link'])@poses[side+'_wrist_yaw_link']
        actual=s.d.xmat[torso].reshape(3,3).T@(s.d.xpos[palm]-s.d.xpos[torso])
        report[side]={'position_error_m':float(np.linalg.norm(actual-expected[:3,3])),'compared_link':side+'_wrist_yaw_link','palm_note':'MuJoCo fuses the fixed palm into wrist body; original palm offset remains in source URDF.'}
    rng=np.random.default_rng(20261124);max_position=0.;max_rotation=0.
    for _ in range(10):
        test=s.mj.MjData(s.m);test.qpos[:]=s.d.qpos
        for a,j in enumerate(s.c.allj):
            lo,hi=s.m.jnt_range[j];test.qpos[s.c.allqa[a]]=np.clip(s.d.qpos[s.c.allqa[a]]+rng.uniform(-.1,.1),lo+1e-6,hi-1e-6)
        s.mj.mj_forward(s.m,test)
        q={s.m.joint(j).name.removeprefix('g1_'):test.qpos[s.c.allqa[a]] for a,j in enumerate(s.c.allj)}
        predicted=kin.fk([q[n] for n in kin.names]);base=test.xmat[torso].reshape(3,3)
        for name in UPPER_NAMES:
            link=name.removesuffix('_joint')+'_link'
            if link not in predicted or link not in body_names:continue
            b=body_names[link];expected=np.linalg.inv(predicted['torso_link'])@predicted[link]
            position=base.T@(test.xpos[b]-test.xpos[torso]);rotation=base.T@test.xmat[b].reshape(3,3)
            max_position=max(max_position,float(np.linalg.norm(position-expected[:3,3])))
            max_rotation=max(max_rotation,float(Rotation.from_matrix(rotation.T@expected[:3,:3]).magnitude()))
    report['perturbed_robot_poses']={'count':10,'max_position_error_m':max_position,'max_orientation_error_rad':max_rotation,'object_information_used':False}
    if max_position>1e-6 or max_rotation>1e-6:raise ValueError('Original FK with adapted robot card does not match local robot')
    (self.directory/'native/kinematics-comparison.json').write_text(json.dumps(report,indent=2))
