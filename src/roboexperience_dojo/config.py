"""Explicit configuration: reject misspellings and implicit machine defaults."""
from .io import read

ALLOWED={'benchmark_bundle','scenes','task','trial','experience_bank',
         'quality_reference','camera','max_model_calls','max_control_steps','base_limits','kinematics',
         'record_replay','save_observation_images','scoring_profile','execution_profile','controller'}

def load(path):
    value=read(path)
    if not isinstance(value,dict) or set(value)-ALLOWED:raise ValueError('Unknown configuration fields')
    if value.get('controller','groot')!='groot':raise ValueError('All tasks, including public H09, require GR00T WBC (controller=groot)')
    value.setdefault('controller','groot')
    for key in ('record_replay','save_observation_images'):
        if key in value and type(value[key]) is not bool:raise ValueError(key+' must be JSON true/false')
    if value.get('execution_profile','legacy_full40')=='legacy_full40' and any(k in value for k in ('base_limits','kinematics')):
        raise ValueError('legacy_full40 derives original limits and validated palm frames from the current robot; remove base_limits/kinematics overrides')
    return value
