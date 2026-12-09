"""Optional upper-arm inverse-dynamics bias feedforward, through native actuators.

No object forces, target changes, mass/friction edits, or bypassed effort limits.
"""
import numpy as np


def enable_arm_bias_compensation(runtime):
    if runtime.task.native['controller']!='groot':
        raise ValueError('Arm bias compensation is currently validated only for GR00T')
    controller=runtime.sim.c
    indices=np.asarray(runtime.bridge.upper[14:28],dtype=int)
    m=runtime.sim.m
    if not np.allclose(m.actuator_gear[indices,0],1) or not np.all(m.jnt_actfrclimited[controller.allj[indices]]):
        raise ValueError('Require unit gear and original native joint effort limits')
    if np.any(m.actuator_gainprm[indices,0]<=0):raise ValueError('Require positive native position gains')

    class ArmBiasCompensated(type(controller)):
        def update(self):
            super().update()
            model,data=self.env.model,self.env.data
            ids=self._bias_arm_indices
            # Native PD: kp*(ctrl-q)-kd*qvel. This realizes +qfrc_bias at
            # the same actuators; original actuator/joint force limits still apply.
            bias=data.qfrc_bias[self.allva[ids]].copy()
            data.ctrl[ids]+=bias/model.actuator_gainprm[ids,0]
            limited=model.actuator_ctrllimited[ids].astype(bool)
            if np.any(limited):
                selected=ids[limited]
                data.ctrl[selected]=np.clip(data.ctrl[selected],*model.actuator_ctrlrange[selected].T)
            self._last_arm_bias=bias

    controller.__class__=ArmBiasCompensated
    controller._bias_arm_indices=indices
    controller._last_arm_bias=np.zeros(14)


def compensation_feedback(runtime):
    c=runtime.sim.c
    if not hasattr(c,'_bias_arm_indices'):return None
    ids=c._bias_arm_indices
    return dict(version='g1-upper-bias-feedforward-v1',scope='14 arm joints only; fingers and lower body unchanged',
                bias_torque_nm=c._last_arm_bias.tolist(),
                actuator_force_nm=runtime.sim.d.actuator_force[ids].tolist(),
                effort_limits_preserved=True,
                effort_limits_nm=runtime.sim.m.jnt_actfrcrange[c.allj[ids]].tolist(),
                interpretation='Inverse-dynamics gravity/Coriolis/centrifugal bias via native PD actuator control offset; not object assistance or proof of grasp.')
