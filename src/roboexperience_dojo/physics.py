"""State copying supported by the pinned MuJoCo 3.3.1 Python bindings."""
import numpy as np


def copy_integration_state(model, source, destination):
    import mujoco as mj
    spec=mj.mjtState.mjSTATE_INTEGRATION
    state=np.empty(mj.mj_stateSize(model,spec),dtype=np.float64)
    mj.mj_getState(model,source,state,spec)
    mj.mj_setState(model,destination,state,spec)
    mj.mj_forward(model,destination)
