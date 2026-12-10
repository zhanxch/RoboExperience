"""Optional simulated hand tactile observations; no task object identities/poses."""
import numpy as np


def hand_contact_feedback(model, data, mj):
    result={side:dict(external_normal_force_sum_n=0.,self_collision_normal_force_sum_n=0.,segments={}) for side in ('left','right')}
    for index, contact in enumerate(data.contact):
        bodies=[(model.body(int(model.geom_bodyid[g])).name or '') if g >= 0 else '' for g in (contact.geom1,contact.geom2)]
        force=np.zeros(6);mj.mj_contactForce(model,data,index,force)
        normal=max(float(force[0]),0.)
        if normal <= 0:continue
        for j,name in enumerate(bodies):
            for side in ('left','right'):
                if not name.startswith((f'g1_{side}_hand_',f'g1_{side}_wrist_')):continue
                other=bodies[1-j]
                kind='self_collision' if other.startswith('g1_') else 'external'
                key=kind+'_normal_force_sum_n'
                result[side][key]+=normal
                segment=result[side]['segments'].setdefault(name.removeprefix('g1_'),dict(external_normal_force_sum_n=0.,self_collision_normal_force_sum_n=0.))
                segment[key]+=normal
    return dict(role='CURRENT_SIMULATED_HAND_TACTILE',sim_time_s=float(data.time),hands=result,
                interpretation='Instantaneous sum of contact normal magnitudes, not resultant grip force. External contact may be table, bowl or other environment; no object identities are supplied. Contact does not prove grasp/lift/success.')
