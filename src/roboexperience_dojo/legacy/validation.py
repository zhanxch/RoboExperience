from typing import Any
import math
def validate_actions(data: dict[str, Any], remaining: int) -> list[list[float]]:
    """Validate a complete chunk without clipping targets or dropping rows."""
    if set(data) != {"actions"} or not isinstance(data["actions"], list):
        raise ValueError("expected exactly an actions array")
    rows = data["actions"]
    if not 1 <= len(rows) <= min(remaining, 512):
        raise ValueError("action chunk exceeds remaining native budget")
    for row in rows:
        if not isinstance(row, list) or len(row) != 36:
            raise ValueError("each SIMPLE action needs 36 columns")
        if any(
            type(v) not in (int, float)
            or abs(v) > 3.4028234663852886e38
            or not math.isfinite(v)
            for v in row
        ):
            raise ValueError("actions must be finite float32 numbers")
    return rows

def native_action_data(data,requires_phase):
    if requires_phase:raise ValueError("Legacy single-lift rule is not enabled in full40")
    return data

"""One public controller contract used by model preflight and native execution."""


def validate_control(data, remaining, interface):
    rows=validate_actions(native_action_data(data,interface.get('single_lift_attempt',False)),remaining)
    for r,row in enumerate(rows):
        for c,(lo,hi) in enumerate(interface['joint_limits']):
            if not lo-1e-7<=row[c]<=hi+1e-7:
                raise ValueError(f'actions[{r}][{c}] ({interface["upper_joint_names"][c]})={row[c]} outside [{lo}, {hi}] rad')
        waist_bound=interface.get('waist_reference_bound',interface.get('torso_rpy_bound'))
        for c in range(28,31):
            if abs(row[c])>waist_bound:
                raise ValueError(f'actions[{r}][{c}] waist reference={row[c]} exceeds +/-{waist_bound} rad')
        if 'waist_joint_limits' in interface:
            for c,(lo,hi) in enumerate(interface['waist_joint_limits'],28):
                if not lo<=row[c]<=hi:raise ValueError(f'actions[{r}][{c}] waist reference outside joint range [{lo}, {hi}]')
        lo,hi=interface['height_bounds']
        if not lo<=row[31]<=hi:
            raise ValueError(f'actions[{r}][31] absolute body height={row[31]} m outside [{lo}, {hi}] m. Zero is not a hold command; preserve the current accepted height when height should not change.')
        for c in (32,33):
            if abs(row[c])>interface['planar_velocity_bound']:
                raise ValueError(f'actions[{r}][{c}] velocity={row[c]} exceeds +/-{interface["planar_velocity_bound"]} m/s')
        if row[34] not in interface['turning_flag']:
            raise ValueError(f'actions[{r}][34] turning flag={row[34]} must be 0 or 1')
    return rows
