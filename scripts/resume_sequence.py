#!/usr/bin/env python3
"""Continue a frozen sequence after reflection failure; never replay existing rounds."""
import argparse,fcntl,os,time
from pathlib import Path
from roboexperience_dojo.io import read,write,digest
from roboexperience_dojo.api import APIConfig
from roboexperience_dojo.legacy.sequence_recovery import sealed_result,next_bank

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--isaac-python',type=Path,required=True)
    args=p.parse_args();out=args.output.resolve()
    lock=(out/'resume.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    launch=out.with_suffix('.launch.json')
    if launch.exists():
        pid=read(launch).get('pid');proc=Path(f'/proc/{pid}/cmdline')
        if proc.exists() and b'run_sequence.py' in proc.read_bytes():raise RuntimeError('Original sequence is still active')
    protocol=read(out/'protocol.json');cfg=protocol['config']
    if not protocol.get('formal'):raise ValueError('Formal resume only')
    api=APIConfig.from_env()
    if (api.model,api.effort,api.timeout_seconds)!=('gpt-6-astra','high',600):raise ValueError('API protocol changed')
    src=Path(__file__).resolve().parents[1]/'src'
    hashes={str(f.relative_to(src)):digest(f) for f in src.rglob('*') if f.suffix in ('.py','.json','.txt')}
    before=protocol['source_sha256']
    changed={k for k in set(before)|set(hashes) if before.get(k)!=hashes.get(k)}
    allowed={f'roboexperience_dojo/legacy/{n}.py' for n in ['online','offline_lessons','reflection_transport','sequence_recovery']}
    if changed-allowed:raise RuntimeError('Execution or algorithm changed outside reflection recovery: '+str(sorted(changed-allowed)))
    revisions=out/'recovery-revisions';revisions.mkdir(exist_ok=True)
    revision=revisions/f'{time.time_ns()}.json'
    write(revision,dict(source_sha256=hashes,changed_files=sorted(changed),original_protocol_sha256=digest(out/'protocol.json'),scope='reflection JPEG95 transport and sealed-round resume only',previous_status=read(out/'status.json'),physical_rounds_replayed=False))
    from roboexperience_dojo.experience import ExperienceBank
    from roboexperience_dojo.legacy.runner import run_remote_episode
    from roboexperience_dojo.legacy.remote import NativeWorker,RemoteBackend
    from roboexperience_dojo.legacy.autonomy import audit
    parent=Path(cfg['experience_bank']);initial=None;completed=[];worker=None;i=None
    try:
        for i in range(1,protocol['rounds']+1):
            if (out/'STOP').exists():
                write(out/'status.json',dict(state='stopped',active_round=None,completed=completed));return
            if any(digest(src/k)!=v for k,v in hashes.items()):raise RuntimeError('Recovery runtime changed')
            run=out/f'round-{i:02d}'
            if run.exists():
                result=sealed_result(run)
                stamp=read(run/'initial-state.json')['state_sha256']
                original=read(run/'run.json')
                if original['experience_sha256']!=digest(parent):raise ValueError('Round parent memory mismatch')
            else:
                write(out/'status.json',dict(state='INITIALIZING',active_round=i,completed=completed))
                bank=ExperienceBank(parent)
                if bank.bank['task']!=cfg['task']:raise ValueError('Experience task mismatch')
                if worker is None:worker=NativeWorker(args.isaac_python,out/f'native-worker-resume-{revision.stem}.log')
                backend=RemoteBackend(worker,cfg,run)
                try:
                    stamp=read(run/'initial-state.json')['state_sha256']
                    if initial is not None and stamp!=initial:raise ValueError('Repeated native initial state differs')
                    write(run/'run.json',dict(task=cfg['task'],config=cfg,model='gpt-6-astra',reasoning='high',experience_bank=str(parent),experience_sha256=digest(parent),initial_state_sha256=stamp,renderer_epoch=backend.packet['renderer_epoch'],scene_reused=backend.packet['scene_reused'],mode='autonomous',runtime_revision=str(revision)))
                    write(out/'status.json',dict(state='RUNNING',active_round=i,completed=completed))
                    run_remote_episode(backend,bank,run,cfg.get('max_model_calls',250))
                finally:
                    if not (run/'SEALED.json').exists():backend.finish('system_error',invalid=True)
                result=sealed_result(run)
            if initial is not None and stamp!=initial:raise ValueError('Repeated native initial state differs')
            initial=stamp
            completed.append(dict(round=i,status=result['status'],success=result['native_success'],control_steps=result['control_steps'],score=(result.get('native_score') or {}).get('official_score'),evidence=str(run)))
            write(out/'results.json',completed)
            if not (run/'autonomy-audit.json').exists():audit(run)
            write(out/'status.json',dict(state='REFLECTION',active_round=i,completed=completed))
            parent=next_bank(run,parent,parent.parent/f'bank-{out.name}-r{i:02d}.json')
        write(out/'status.json',dict(state='complete',active_round=None,completed=completed))
    except BaseException as exc:
        import traceback
        write(out/'status.json',dict(state='ERROR',active_round=i,completed=completed,error=type(exc).__name__,traceback=traceback.format_exc()))
        raise
    finally:
        if worker:worker.close()
        lock.close()

if __name__=='__main__':main()
