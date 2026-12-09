"""Adapter to the Benchmark full40 bundle and its native scoring lifecycle.

No source trees, thresholds, initial states or task objects are patched here.
Run each installation/task in a fresh process to avoid Python module collisions.
"""
import importlib.util
import json
from pathlib import Path
import sys
import copy
import inspect
import hashlib
import numpy as np
from .actions import Command36Controller, validate
from .io import read, write, digest, append
from .recording import Recorder


def load_module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
    return module


class BenchmarkInstallation:
    def __init__(self,bundle,scenes):
        self.bundle,self.scenes=Path(bundle).resolve(),Path(scenes).resolve()
        self.lock=read(Path(__file__).with_name('compatibility.lock.json'))
        for item in self.lock['files']:
            path=self.bundle/item['path']
            if not path.is_file() or digest(path)!=item['sha256']:
                raise ValueError('Benchmark source differs from pinned full40 version: '+item['path'])
        for path in (self.bundle/'python/full40.py',self.bundle/'task-numbering.json'):
            if not path.is_file():raise FileNotFoundError(f'Missing assembled Benchmark file: {path}')
        self.mapping=read(self.bundle/'task-numbering.json')['public_to_runtime']
        expected={f'{p}{i:02}' for p in 'HORI' for i in range(1,11)}
        if set(self.mapping)!=expected or len(set(self.mapping.values()))!=40:
            raise ValueError('Expected an explicit bijective 40-task public/runtime mapping')
        pinned=read(Path(__file__).with_name('task-numbering.json'))
        if self.mapping!=pinned['public_to_runtime']:
            raise ValueError('Task numbering differs from the pinned public task catalog')

    def task(self,task,trial):
        if task not in self.mapping or type(trial) is not int or not 0<=trial<20:
            raise ValueError('Invalid public task or native initial-state slot (0..19)')
        folder=self.scenes/self.mapping[task]
        spec=read(folder/'task.json')
        if spec.get('task_id')!=self.mapping[task] or spec.get('task',{}).get('id')!=self.mapping[task]:
            raise ValueError('Task spec does not match the public/runtime binding')
        model=folder/'model.mjb'
        if trial>=len(spec['cases']):raise ValueError('Initial-state slot is not included in this task package')
        case=spec['cases'][trial]
        initial=folder/f'initial-{trial:02d}.npz'
        if digest(model)!=spec['model_sha256'] or digest(initial)!=case['sha256']:
            raise ValueError('Native model or initial-state checksum mismatch')
        return dict(public_task=task,runtime_task=self.mapping[task],trial=trial,scene=spec['scene'],
                    model_sha256=digest(model),initial_sha256=digest(initial),spec=spec)

    def activate(self):
        root=self.bundle/'runtime_assets/humanoidbench'
        existing=sys.modules.get('humanoidbench')
        if existing and not Path(existing.__file__).resolve().is_relative_to(root):
            raise RuntimeError('Another humanoidbench installation is loaded; use a fresh process')
        return load_module('_roboexperience_full40',self.bundle/'python/full40.py')


def restore_physics(env, case):
    """Native full40.restore state fields, without initializing a SONIC controller.

    Adapted from HumanoidDojo-Benchmark (MIT; see THIRD_PARTY_NOTICES.md).
    The native restore's controller-reference checks are SONIC-specific. GR00T
    is constructed only after restoration and binds this same MjData directly.
    """
    import mujoco as mj
    if digest(case['path']) != case['sha256']:
        raise ValueError('Frozen initial state checksum mismatch')
    with np.load(case['path'], allow_pickle=False) as packet:
        for name in ('body_pos','body_quat','geom_pos','geom_quat','geom_rgba','geom_group','geom_contype','geom_conaffinity'):
            getattr(env.model,name)[:] = packet['model_'+name]
        mj.mj_setConst(env.model,env.data)
        for name in ('qpos','qvel','act','ctrl','qacc_warmstart','mocap_pos','mocap_quat','eq_active'):
            getattr(env.data,name)[:] = packet['data_'+name]
        env.whiteboard.reset(env.model)
        env.whiteboard.erased[:] = packet['ink_erased']
        for erased,gid in zip(env.whiteboard.erased,env.whiteboard.geoms,strict=True):
            if erased:env.model.geom_rgba[gid,3]=0
        env.magnet.previous[:] = packet['magnet_previous']
        env.magnet.previous_drag[:] = packet['magnet_previous_drag']
        env.data.time = 0.
    mj.mj_forward(env.model,env.data)


def classify(native_status,reason,snapshot):
    # Native evaluator owns the success predicate. This only labels run termination.
    if native_status=='PASS':return 'PASS'
    if reason=='interrupted':return 'INTERRUPTED'
    if native_status=='INVALID':return 'ERROR'
    if native_status=='REVIEW':return 'REVIEW'
    if reason in ('model_budget','control_step_limit','simulation_limit') and snapshot.get('finish_reason',reason) in ('model_budget','control_step_limit','simulation_limit'):
        return 'BUDGET_EXHAUSTED'
    if snapshot.get('terminated'):return 'FAIL'
    return 'FAIL' if native_status=='FAIL' else 'ERROR'


class NativeEnvironment:
    def __init__(self,installation,task,trial,output,base_limits,renderer_factory,max_control_steps=9000,quality_reference=None,record_replay=False,scoring_profile='phase_completion', execution_profile='legacy_full40'):
        if type(max_control_steps) is not int or not 1<=max_control_steps<=9000:
            raise ValueError('Control budget must be in 1..9000')
        self.output=Path(output);self.output.mkdir(parents=True,exist_ok=False)
        self.installation,self.task_id=installation,task
        self.steps=0;self.physics_steps=0;self.closed=False
        self.env=self.native_adapter=self.recorder=self.renderer=self.scoring=None
        try:
            identity=installation.task(task,trial)
            write(self.output/'binding.json',{k:v for k,v in identity.items() if k!='spec'})
            native=installation.activate()
            for item in installation.lock['controller_weights']:
                if digest(installation.bundle/item['path'])!=item['sha256']:
                    raise ValueError('GR00T controller weight checksum mismatch')
            spec=copy.deepcopy(identity['spec'])
            folder=installation.scenes/identity['runtime_task']
            spec['model']=str(folder/'model.mjb')
            case=copy.deepcopy(spec['cases'][trial]);case['path']=str(folder/f'initial-{trial:02d}.npz')
            self.env=native.load_environment(spec)
            restore_physics(self.env,case)
            import mujoco as mj
            state_spec=mj.mjtState.mjSTATE_INTEGRATION
            initial=np.empty(mj.mj_stateSize(self.env.model,state_spec),dtype=np.float64)
            mj.mj_getState(self.env.model,self.env.data,initial,state_spec)
            write(self.output/'initial-state.json',dict(state_spec=int(state_spec),
                state_sha256=hashlib.sha256(initial.astype('<f8').tobytes()).hexdigest(),
                state_elements=len(initial),sim_time=float(self.env.data.time),
                initial_file_sha256=identity['initial_sha256']))
            from humanoidbench.controllers.groot_wbc import GrootWBC
            from g1_scoring_runtime import ScoringRuntime
            if scoring_profile=='phase_completion':
                from .stage_runtime import StageOnlyRuntime as ScoringRuntime
            elif scoring_profile!='full40_native':raise ValueError('Unknown scoring profile')
            from g1_humanoidbench_eval import _scored_outcome
            self.native_outcome = _scored_outcome
            if execution_profile=='legacy_full40':
                from .legacy.controller import LegacyController
                self.control=LegacyController(self.env,self.output)
            elif execution_profile=='simplified':
                controller=GrootWBC(self.env);controller.reset(initialize_pose=False)
                self.control=Command36Controller(self.env,controller,base_limits)
            else:raise ValueError('Unknown execution profile')
            ratio=.02/float(self.env.model.opt.timestep)
            if not np.isclose(ratio,round(ratio)):raise ValueError('50Hz control must align with physical substeps')
            self.substeps=int(round(ratio));self.max_steps=max_control_steps
            self.renderer=renderer_factory(self.env,installation,identity)
            self.scoring=ScoringRuntime(self.env,self.output/'scoring',mode='autonomous',
                episode_id=f'{task}-{trial:02}',case=case,max_control_steps=max_control_steps,quality_reference=quality_reference)
            if record_replay:
                self.recorder=Recorder(self.env,self.output/'trajectory')
                self.recorder.capture(self.control.last)
            self.scoring.start()
            write(self.output/'interface.json',self.control.interface())
            sources={name:dict(path=str(path),sha256=digest(path)) for name,path in {
                'full40':installation.bundle/'python/full40.py',
                'numbering':installation.bundle/'task-numbering.json',
                'controller':Path(inspect.getfile(GrootWBC)),
                'scoring_runtime':Path(inspect.getfile(ScoringRuntime)),
                'task_scorer':Path(inspect.getfile(type(self.scoring.scorer))),
                'physical_observer':Path(inspect.getfile(type(self.scoring.observer)))}.items()}
            write(self.output/'provenance.json',dict(sources=sources,scoring_mode='autonomous',
                benchmark_commit=installation.lock['benchmark_commit'],scoring_profile=getattr(self.scoring,'profile',installation.lock['profile']),
                control_hz=50,physics_hz=1/self.env.model.opt.timestep,record_replay=record_replay,
                quality_reference_sha256=digest(quality_reference) if quality_reference else None))
        except BaseException as exc:
            write(self.output/'initialization-error.json',dict(type=type(exc).__name__))
            self.close('initialization_error',invalid=True)
            raise

    @property
    def terminal(self):
        return self.scoring.finished or self.steps>=self.max_steps

    def observe(self):
        # Public robot state only. No object truth, scorer evidence or hidden targets.
        import time
        rgb=self.renderer.render()
        state=dict(observation_id=self.physics_steps,control_steps=self.steps,sim_time=float(self.env.data.time),
            monotonic_s=time.monotonic(),joint_positions=self.env.data.qpos[self.control.qadr].tolist(),
            base_quaternion=self.env.data.xquat[self.control.controller.pelvis].tolist(),
            interface=self.control.interface(),terminal=bool(self.terminal))
        return state,rgb

    def execute(self,actions,observation_id,observe=True):
        if observation_id!=self.physics_steps:raise ValueError('Stale observation ID')
        rows=np.asarray(actions,float)
        if rows.ndim!=2 or rows.shape[1]!=36 or not 1<=len(rows)<=100:
            raise ValueError('Expected 1..100 full command36 rows')
        if hasattr(self.control,'validate'):rows=self.control.validate(rows.tolist(),self.max_steps-self.steps)
        else:rows=[validate(r,self.control.limits) for r in rows]  # Entire segment preflight.
        append(self.output/'actions.jsonl',dict(event='submitted',at_physics_step=self.physics_steps,rows=[np.asarray(r).tolist() for r in rows]))
        executed=0
        for command in rows:
            if self.terminal:break
            self.control.set(command)
            for _ in range(self.substeps):
                if self.scoring.finished:break
                if hasattr(self.control,'update'):self.control.update()
                else:self.control.controller.update()
                self.env.step()
                import mujoco as mj
                mj.mj_forward(self.env.model,self.env.data)
                self.physics_steps+=1
                self.scoring.capture_step()
                self.scoring.tick()
                if not np.isfinite(self.env.data.qpos).all() or not np.isfinite(self.env.data.qvel).all():raise RuntimeError('nonfinite physics state')
                if any(w.number for w in self.env.data.warning):raise RuntimeError('MuJoCo solver warning')
            if self.recorder:self.recorder.capture(self.control.last)
            executed+=1
            self.steps=self.steps+1 if hasattr(self.control,"validate") else self.physics_steps//self.substeps
        append(self.output/'actions.jsonl',dict(event='executed',rows=executed,physics_steps=self.physics_steps,
            completed_control_steps=self.steps,terminal=bool(self.terminal)))
        return self.observe() if observe else None

    def close(self,reason='policy_returned',invalid=False):
        if self.closed:return
        errors=[];snapshot=None
        if self.recorder:
            try:self.recorder.capture(self.control.last)
            except BaseException as exc:errors.append(type(exc).__name__)
        try:
            if self.scoring:
                self.scoring.tick(force=True)
                self.scoring.finish(reason,invalid=invalid)
                self.scoring.mark_execution_frozen(reason)
                snapshot=self.scoring.finalize()
                native_status,native_success=self.native_outcome(snapshot)
                write(self.output/'result.json',dict(status=classify(native_status,reason,snapshot),reason=reason,
                    native_status=native_status,native_success=native_success,
                    public_task=self.task_id,runtime_task=self.installation.mapping[self.task_id],
                    control_steps=self.steps,physics_steps=self.physics_steps,native_score=snapshot))
            else:
                write(self.output/'result.json',dict(status='ERROR',reason=reason,native_status='INVALID',native_success=None,
                    control_steps=self.steps,physics_steps=self.physics_steps,native_score=None))
        except BaseException as exc:errors.append(type(exc).__name__)
        # Kit's fast shutdown can exit this dedicated episode process. Seal all
        # evidence and close physics resources before closing the render app.
        for obj in (self.recorder,self.native_adapter,self.env):
            if obj and callable(getattr(obj,'close',None)):
                try:obj.close()
                except BaseException as exc:errors.append(type(exc).__name__)
        self.closed=True
        if errors:
            write(self.output/'close-error.json',dict(errors=errors))
            raise RuntimeError('Finalization failed; recording/score not acknowledged')
        write(self.output/'SEALED.json',dict(result_sha256=digest(self.output/'result.json'),
            scoring_sealed=bool(self.scoring and self.scoring.finalized) if hasattr(self.scoring,'finalized') else bool(self.scoring),
            physics_stopped=True,recording_closed=bool(self.recorder) if self.recorder else None))
        if self.renderer:self.renderer.close()


class MujocoCamera:
    """Explicit CPU/offscreen smoke-test camera; never silently substitutes for Isaac."""
    def __init__(self,env,*args,width=640,height=360):
        import mujoco
        self.env=env
        self.renderer=mujoco.Renderer(env.model,height=height,width=width)
    def render(self):
        self.renderer.update_scene(self.env.data,camera=self.env.camera_id,scene_option=self.env.options)
        return self.renderer.render().copy()
    def close(self):self.renderer.close()
