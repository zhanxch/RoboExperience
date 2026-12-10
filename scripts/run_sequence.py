#!/usr/bin/env python3
"""Full40-equivalent sequential task worker with immutable online memory revisions."""
import argparse,json,os,time
from pathlib import Path
from roboexperience_dojo.api import APIConfig
from roboexperience_dojo.config import load
from roboexperience_dojo.io import write,read,digest

def main():
    p=argparse.ArgumentParser(formatter_class=argparse.ArgumentDefaultsHelpFormatter);p.add_argument('--config',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--rounds',type=int,default=20,help='Number of fresh-environment evaluation rounds for this task');p.add_argument('--smoke-steps',type=int,default=0);p.add_argument('--isaac-python',type=Path,default=os.getenv('ISAAC_PYTHON'))
    args=p.parse_args()
    if not args.isaac_python:raise ValueError('Set ISAAC_PYTHON or --isaac-python')
    if not 1<=args.rounds<=20 or not 0<=args.smoke_steps<=100:raise ValueError('Invalid run count')
    cfg=load(args.config);out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    from roboexperience_dojo.experience import ExperienceBank
    from roboexperience_dojo.legacy.runner import run_remote_episode
    from roboexperience_dojo.legacy.remote import NativeWorker,RemoteBackend
    from roboexperience_dojo.legacy.autonomy import audit
    from roboexperience_dojo.legacy.online import learn
    src=Path(__file__).resolve().parents[1]/'src'
    hashes={str(f.relative_to(src)):digest(f) for f in src.rglob('*') if f.suffix in ('.py','.json','.txt')}
    config=APIConfig.from_env() if not args.smoke_steps else None
    if config and (config.model!='gpt-6-astra' or config.effort!='high' or config.timeout_seconds!=600):raise ValueError('Full40 protocol requires gpt-6-astra high and 600-second request timeout')
    if cfg.get('max_model_calls',250)!=250 or cfg.get('max_control_steps',9000)!=9000:raise ValueError('Full40 protocol requires 250 requests and 9000 control rows')
    if cfg.get('execution_profile','legacy_full40')!='legacy_full40':raise ValueError('Wrong execution profile')
    write(out/'protocol.json',dict(config=cfg,rounds=args.rounds,source_sha256=hashes,formal=not args.smoke_steps,experience_updates='success and failure after each sealed round',wall_clock_task_limit=None,scene_origin='pinned Git benchmark',initial_state='same frozen slot in each fresh native environment',renderer_lifecycle='one isolated native/Kit process per worker, scene reset per episode'))
    bank_path=Path(cfg['experience_bank']);initial=None;completed=[];state='preparing';worker=None
    try:
        worker=NativeWorker(args.isaac_python,out/'native-worker.log')
        for i in range(1,args.rounds+1):
            if (out/'STOP').exists():state='stopped';break
            if any(digest(src/rel)!=sha for rel,sha in hashes.items()):raise RuntimeError('Frozen runtime changed')
            run=out/f'round-{i:02d}';write(out/'status.json',dict(state='INITIALIZING',active_round=i,completed=completed))
            bank=ExperienceBank(bank_path) if not args.smoke_steps else None
            if bank is not None and bank.bank['task']!=cfg['task']:raise ValueError('Experience task mismatch')
            backend=RemoteBackend(worker,cfg,run);sealed=False
            try:
                stamp=read(run/'initial-state.json')['state_sha256']
                if initial is not None and stamp!=initial:raise ValueError('Repeated native initial state differs')
                initial=stamp
                write(run/'run.json',dict(task=cfg['task'],config=cfg,model='gpt-6-astra',reasoning='high',experience_bank=str(bank_path),experience_sha256=digest(bank_path) if bank else None,initial_state_sha256=stamp,renderer_epoch=backend.packet['renderer_epoch'],scene_reused=backend.packet['scene_reused'],mode='infrastructure_smoke_test' if args.smoke_steps else 'autonomous'))
                write(out/'status.json',dict(state='RUNNING',active_round=i,completed=completed))
                if args.smoke_steps:
                    (run/'initial-camera.png').write_bytes(backend.image())
                    backend.execute([backend.state()['control_feedback']['last_accepted_command']]*args.smoke_steps)
                    backend.finish('infrastructure_smoke_test',invalid=True)
                else:run_remote_episode(backend,bank,run,250)
                sealed=True
            finally:
                if not sealed and not (run/'SEALED.json').exists():backend.finish('system_error',invalid=True)
            result=read(run/'result.json');seal=read(run/'SEALED.json')
            if digest(run/'result.json')!=seal['result_sha256']:raise RuntimeError('Unsealed result')
            completed.append(dict(round=i,status='PREFLIGHT_OK' if args.smoke_steps else result['status'],success=result['native_success'],control_steps=result['control_steps'],score=(result.get('native_score') or {}).get('official_score'),evidence=str(run)))
            write(out/'results.json',completed)
            if args.smoke_steps:continue
            if result['status'] not in ('PASS','FAIL','BUDGET_EXHAUSTED'):raise RuntimeError('Invalid round retained; no blind physical retry')
            audit(run)
            write(out/'status.json',dict(state='REFLECTION',active_round=i,completed=completed))
            bank_path=learn(run,bank_path,bank_path.parent/f'bank-{out.name}-r{i:02d}.json')
        else:state='complete'
        write(out/'status.json',dict(state=state,active_round=None,completed=completed))
    except BaseException as exc:
        import traceback
        write(out/'status.json',dict(state='INTERRUPTED' if isinstance(exc,KeyboardInterrupt) else 'ERROR',completed=completed,error=type(exc).__name__,traceback=traceback.format_exc()))
        raise
    finally:
        if worker:worker.close()

if __name__=='__main__':main()
