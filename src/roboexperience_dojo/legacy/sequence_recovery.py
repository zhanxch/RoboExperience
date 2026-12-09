"""Resume sealed rounds without replaying their physical actions."""
from pathlib import Path
from ..io import read,write,digest

def sealed_result(run):
    run=Path(run)
    result=read(run/'result.json');seal=read(run/'SEALED.json')
    if digest(run/'result.json')!=seal['result_sha256'] or not seal.get('physics_stopped'):
        raise ValueError('Unsealed physical result; refusing replay')
    if result['status'] not in ('PASS','FAIL','BUDGET_EXHAUSTED'):
        raise ValueError('Invalid physical attempt; no automatic replay')
    return result

def next_bank(run,parent,output):
    from .online import learn
    run,parent,output=map(Path,(run,parent,output));sealed_result(run)
    if output.exists():
        receipt=read(output.with_suffix('.committed.json'))
        if receipt.get('bank_sha256')!=digest(output) or receipt.get('parent_sha256')!=digest(parent) or Path(receipt.get('added_run','')).resolve()!=run.resolve():
            raise ValueError('Memory commit mismatch')
        if (run/'online-update.json').exists():
            stamp=read(run/'online-update.json')
            if stamp.get('result_sha256')!=digest(run/'result.json') or stamp.get('next_memory_sha256')!=digest(output):raise ValueError('Memory receipt mismatch')
        else:
            write(run/'online-update.json',dict(state='COMMITTED',result_sha256=digest(run/'result.json'),parent_sha256=digest(parent),next_memory=str(output),next_memory_sha256=digest(output),recovered_commit=True))
        return output
    if (run/'online-update.json').exists():raise ValueError('Committed memory is missing')
    return learn(run,parent,output)
