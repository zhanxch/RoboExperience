import argparse
import json
from pathlib import Path
from .io import read


def parser():
    p=argparse.ArgumentParser(description='Portable RoboExperience / HumanoidDojo adapter')
    sub=p.add_subparsers(dest='command',required=True)
    a=sub.add_parser('build-experts');a.add_argument('--manifest',type=Path,nargs=2,required=True);a.add_argument('--output',type=Path,required=True)
    a=sub.add_parser('export-graphs');a.add_argument('--bank',type=Path,required=True);a.add_argument('--output',type=Path,required=True)
    a=sub.add_parser('verify-recording');a.add_argument('--trajectory',type=Path,required=True)
    a=sub.add_parser('import-lerobot')
    for name in ('parquet','video','info','output'):a.add_argument('--'+name,type=Path,required=True)
    for name in ('task','instruction','verification-label'):a.add_argument('--'+name,required=True)
    a.add_argument('--source-success',choices=['true','false','unknown'],default='unknown')
    a=sub.add_parser('inspect-benchmark');a.add_argument('--bundle',type=Path,required=True);a.add_argument('--scenes',type=Path,required=True)
    a.add_argument('--task');a.add_argument('--trial',type=int,default=0)
    a=sub.add_parser('run');a.add_argument('--config',type=Path,required=True);a.add_argument('--output',type=Path,required=True)
    a.add_argument('--smoke-steps',type=int,default=0,help='Explicit non-scoring hold-only interface test; no GPT calls')
    return p


def main():
    args=parser().parse_args()
    if args.command=='verify-recording':
        from .recording import verify
        print(json.dumps(verify(args.trajectory),indent=2))
    elif args.command=='export-graphs':
        from .experience import ExperienceBank
        ExperienceBank(args.bank).export(args.output)
    elif args.command=='import-lerobot':
        from .dataset import import_lerobot
        print(import_lerobot(args.parquet,args.video,args.info,args.task,args.instruction,args.output,args.verification_label,
                            {'true':True,'false':False,'unknown':None}[args.source_success]))
    elif args.command=='build-experts':
        from .api import APIConfig
        from .legacy.client import LegacyResponsesClient as ResponsesClient
        from .experience import build_pair
        config=APIConfig.from_env()
        build_pair(args.manifest,args.output,lambda output:ResponsesClient(config,output,max_calls=100))
    elif args.command=='inspect-benchmark':
        from .benchmark import BenchmarkInstallation
        install=BenchmarkInstallation(args.bundle,args.scenes)
        value=install.task(args.task,args.trial) if args.task else install.mapping
        print(json.dumps(value,ensure_ascii=False,indent=2))
    elif args.command=='run':
        from .benchmark import BenchmarkInstallation,NativeEnvironment,MujocoCamera
        from .camera import IsaacCamera
        from .api import APIConfig
        from .legacy.client import LegacyResponsesClient as ResponsesClient
        from .experience import ExperienceBank
        from .legacy.runner import run_remote_episode
        from .config import load
        from .io import write, digest
        cfg=load(args.config)
        install=BenchmarkInstallation(cfg['benchmark_bundle'],cfg['scenes'])
        if cfg.get('camera','isaac') not in ('isaac','mujoco'):raise ValueError('Unknown camera')
        if cfg.get('camera','isaac')=='mujoco' and not args.smoke_steps:
            raise ValueError('MuJoCo camera is for explicit smoke tests; formal runs use Isaac')
        if args.smoke_steps and not 1<=args.smoke_steps<=100:raise ValueError('smoke-steps must be in 1..100')
        # Check credentials/memory before allocating expensive simulator resources.
        bank=client=None
        if not args.smoke_steps:
            bank=ExperienceBank(cfg['experience_bank'])
            if bank.bank['task']!=cfg['task']:raise ValueError('Experience task mismatch')
            client=ResponsesClient(APIConfig.from_env(),args.output/'api',max_calls=cfg.get('max_model_calls',250))
        if not args.smoke_steps:
            import os
            from .legacy.remote import NativeWorker,RemoteBackend
            python=os.environ.get('ISAAC_PYTHON')
            if not python:raise ValueError('Set ISAAC_PYTHON for the isolated renderer/physics worker')
            args.output.parent.mkdir(parents=True,exist_ok=True)
            worker=NativeWorker(python,args.output.with_suffix('.worker.log'))
            try:
                backend=RemoteBackend(worker,cfg,args.output)
                write(args.output/'run.json',dict(config=cfg,task=cfg['task'],mode='autonomous',model=client.config.model,reasoning_effort=client.config.effort,experience_bank=str(bank.path),experience_sha256=digest(bank.path)))
                run_remote_episode(backend,bank,args.output,client.max_calls)
            finally:worker.close()
            return
        env=NativeEnvironment(install,cfg['task'],cfg.get('trial',0),args.output,cfg.get('base_limits'),
            IsaacCamera if cfg.get('camera','isaac')=='isaac' else MujocoCamera,max_control_steps=cfg.get('max_control_steps',9000),
            quality_reference=cfg.get('quality_reference'),record_replay=cfg.get('record_replay',False),
            scoring_profile=cfg.get('scoring_profile','phase_completion'),execution_profile=cfg.get('execution_profile','legacy_full40'))
        try:
            write(args.output/'run.json',dict(config=cfg,config_sha256=digest(args.config),
                mode='infrastructure_smoke_test' if args.smoke_steps else 'autonomous',
                model=client.config.model if client else None,reasoning_effort=client.config.effort if client else None,
                max_model_calls=cfg.get('max_model_calls',250),max_control_steps=cfg.get('max_control_steps',9000),
                inference_physics='paused',wall_clock_task_limit=None))
            if args.smoke_steps:
                try:
                    from PIL import Image
                    state,rgb=env.observe()
                    Image.fromarray(rgb).save(args.output/'initial-camera.png')
                    write(args.output/'initial-observation.json',state)
                    env.execute([env.control.last]*args.smoke_steps,0)
                except BaseException as exc:
                    import traceback
                    write(args.output/'smoke-error.json',dict(type=type(exc).__name__,traceback=traceback.format_exc()))
                    raise
                finally:env.close('infrastructure_smoke_test',invalid=True)

        finally:
            if not env.closed:env.close('system_error',invalid=True)


if __name__=='__main__':main()
