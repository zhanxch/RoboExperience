"""SIMPLE goal -> upper interpolation/FK -> GR00T lower-body conditioning.

Follows the pinned G1DecoupledWholeBodyPolicy split, with waist in both groups:
its nominal reference conditions the lower policy; the lower policy owns the
executed waist. Reuses upstream interpolation and the original SIMPLE FK solver.
The clock is explicitly simulation time, never time spent waiting for the model.
"""
import math
import numpy as np
from scipy.spatial.transform import Rotation
from .interpolation import InterpolationPolicy

WAIST_NAMES=['waist_roll_joint','waist_pitch_joint','waist_yaw_joint']
UPPER_SPEED_RAD_S=1000.0  # Pinned ControlLoopConfig.upper_body_joint_speed default.


def contract_metadata():
    return {
        'contract_version':'simple-groot-decoupled-v2',
        'backend':'groot','controller':'GR00T WBC Balance/Walk',
        'control_layout':'decoupled',
        'waist_location':'lower_and_upper_body',
        'waist_output_owner':'GR00T lower-body policy, not direct joint overwrite',
        'action_28_31':'nominal waist joint reference in roll,pitch,yaw order; original FK converts this to torso orientation conditioning',
        'state_28_31':'measured waist joint angles in roll,pitch,yaw order; not world torso Euler angles',
        'state_31':'previous accepted absolute base-height command, not measured height',
        'navigation_input':'[forward m/s, lateral m/s, turning flag 0/1, world-heading target yaw rad]',
        'navigation_policy_input':'[forward m/s, lateral m/s, yaw rate rad/s]; wrap target-current heading, gain 2, limit +/-0.3',
        'upper_execution':'upstream interpolation on simulation clock, then position actuator PD',
        'upper_max_joint_speed_rad_s':UPPER_SPEED_RAD_S,
        'height_reference_max_rate_m_s':0.03,
        'force_control':False,
        'hold_source':'control_feedback.last_accepted_command; do not replace accepted grip targets with measured deflected joints',
    }


def navigation_velocity(command, measured_heading):
    x=np.asarray(command,float)
    error=math.atan2(math.sin(x[3]-measured_heading),math.cos(x[3]-measured_heading))
    return np.array([x[0],x[1],np.clip(2*error,-.3,.3) if x[2]==1 else 0.],float)


class DecoupledGrootCommand:
    def __init__(self,kinematics,initial_command,sim_time):
        self.kinematics=kinematics
        self.last_accepted_command=np.asarray(initial_command,float).copy()
        if self.last_accepted_command.shape!=(36,):raise ValueError('Expected command36')
        self.upper=InterpolationPolicy(
            init_time=sim_time,
            init_values={'target_upper_body_pose':self.last_accepted_command[:31].copy(),
                         'base_height_command':self.last_accepted_command[31:32].copy(),
                         'navigate_cmd':np.zeros(3)},
            max_change_rate=UPPER_SPEED_RAD_S)
        self._waist=None;self._torso=None;self.last_goal=None
        self.applied=self.get_action(sim_time)

    def set_goal(self,row,sim_time,measured_heading):
        row=np.asarray(row,float)
        if row.shape!=(36,) or not np.isfinite(row).all():raise ValueError('Expected finite command36')
        if row[34] not in (0.,1.):raise ValueError('Turning flag must be 0 or 1')
        self.last_accepted_command=row.copy()
        goal={'target_upper_body_pose':row[:31].copy(),
              'base_height_command':row[31:32].copy(),
              'navigate_cmd':navigation_velocity(row[32:36],measured_heading),
              'target_time':sim_time+.02,'interpolation_garbage_collection_time':sim_time}
        self.last_goal={k:v.copy() if isinstance(v,np.ndarray) else v for k,v in goal.items()}
        self.upper.set_goal(goal)  # Upstream consumes its own goal dictionary.

    def torso_condition(self,waist):
        if self._waist is None or not np.array_equal(self._waist,waist):
            q=np.zeros(len(self.kinematics.names))
            for name,value in zip(WAIST_NAMES,waist):q[self.kinematics.indices[name]]=value
            poses=self.kinematics.fk(q)
            pelvis=poses['pelvis'][:3,:3];torso=poses['torso_link'][:3,:3]
            yaw=math.atan2(pelvis[1,0],pelvis[0,0])
            heading=Rotation.from_euler('z',yaw).as_matrix()
            self._torso=Rotation.from_matrix(heading.T@torso).as_euler('xyz')
            self._waist=np.asarray(waist).copy()
        return self._torso.copy()

    def get_action(self,sim_time):
        goal=self.upper.get_action(time=sim_time)
        waist=goal['target_upper_body_pose'][28:31]
        self.applied={'upper_joint_targets':goal['target_upper_body_pose'][:28].copy(),
                      'nominal_waist_reference':waist.copy(),
                      'torso_orientation_rpy':self.torso_condition(waist),
                      'base_height_command':float(goal['base_height_command'][0]),
                      'navigate_cmd':goal['navigate_cmd'].copy()}
        return self.applied

    def feedback(self,controller):
        return {'contract_version':'simple-groot-decoupled-v2',
                'last_accepted_command':self.last_accepted_command.tolist(),
                'interpolated_upper_reference':self.applied['upper_joint_targets'].tolist(),
                'nominal_waist_reference':self.applied['nominal_waist_reference'].tolist(),
                'torso_orientation_condition':self.applied['torso_orientation_rpy'].tolist(),
                'height_reference_m':float(controller.height),
                'navigation_velocity_reference':controller.velocity.tolist(),
                'lower_policy_mode':controller.mode}
