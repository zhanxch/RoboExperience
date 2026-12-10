import os
from ..api import APIConfig

def route():
    config=APIConfig.from_env()
    return dict(base_url=config.base_url,model=config.model,reasoning=config.effort,credential_source='environment; value never recorded')
def enrich(row,reply):return row
def summarize_records(records):
    keys=('input_tokens','output_tokens','total_tokens')
    return dict(requests=len(records),unknown_usage=sum(not isinstance(r.get('usage'),dict) for r in records),
        **{k:sum((r.get('usage') or {}).get(k,0) for r in records) for k in keys})
