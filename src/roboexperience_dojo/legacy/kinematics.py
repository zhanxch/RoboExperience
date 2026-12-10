"""Robot-only position IK with explicit local joint bounds; no scene access."""
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation


def bounded_position_ik(robot, command, side, xyz, max_joint_change):
    command=np.asarray(command,float);xyz=np.asarray(xyz,float)
    if command.shape!=(36,) or not np.isfinite(command).all():raise ValueError('Require finite command36')
    if xyz.shape!=(3,) or not np.isfinite(xyz).all():raise ValueError('Require finite target xyz')
    if side not in ('left','right') or not 0<max_joint_change<=1.2:raise ValueError('Invalid side or local joint bound')
    q=robot.q_from(command);start=21 if side=='right' else 14
    names=robot.action_names[start:start+7];indices=[robot.kin.indices[n] for n in names]
    poses=robot.kin.fk(q);inv_torso=np.linalg.inv(poses['torso_link']);link=f'{side}_hand_palm_link'
    initial=q[indices].copy();physical=robot.kin.limits[indices]
    lower=np.maximum(physical[:,0],initial-max_joint_change)
    upper=np.minimum(physical[:,1],initial+max_joint_change)
    if np.any(lower>=upper):raise ValueError('No local joint interval')
    def pose(x):
        candidate=q.copy();candidate[indices]=x
        return inv_torso@robot.kin.fk(candidate)[link]
    def residual(x):
        # Small regularization picks a nearby solution in a redundant arm.
        # Orientation is deliberately unconstrained only when the model asks.
        return np.r_[pose(x)[:3,3]-xyz,1e-4*(x-initial)]
    solution=least_squares(residual,np.clip(initial,lower,upper),bounds=(lower,upper),
        max_nfev=250,ftol=1e-10,xtol=1e-10,gtol=1e-10)
    actual=pose(solution.x);original=pose(initial)
    error=float(np.linalg.norm(actual[:3,3]-xyz));change=float(np.max(np.abs(solution.x-initial)))
    candidate=command.copy();candidate[start:start+7]=solution.x
    report=dict(success=error<=1e-3,position_error_m=error,
        orientation_change_rad=float(Rotation.from_matrix(original[:3,:3].T@actual[:3,:3]).magnitude()),
        solver_status=int(solution.status),nfev=int(solution.nfev),
        orientation_constraint='free_model_requested',achieved_palm_torso=actual.tolist())
    return candidate,report,change
