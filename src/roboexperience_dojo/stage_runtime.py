"""Phase-only lifecycle over unchanged native physics observers and frozen scorer.

No motion-quality observer, quality reference replay, or quality trace is created.
Native failure capture and terminal-review gates are reused without rewriting
physical predicates. Only changed verdict/evidence snapshots are persisted.
"""
import json
import math
from pathlib import Path
import time
from .io import write,append,digest,read
from .vendor.phase_completion.g1_task_scoring import TaskScorer,load_thresholds


class StageOnlyRuntime:
    profile='phase-completion-v1-20261203'

    def __init__(self,env,output_dir,*,mode='autonomous',episode_id=None,case=None,max_control_steps=9000,
                 quality_reference=None,observer_factory=None,native_runtime=None):
        if quality_reference is not None:raise ValueError('Phase-only scoring does not consume quality references')
        if mode!='autonomous':raise ValueError('This adapter evaluates autonomous execution only')
        lock=read(Path(__file__).parent/'vendor/phase_completion/source-lock.json')
        for item in lock['files']:
            if digest(Path(__file__).parent/'vendor/phase_completion'/item['path'])!=item['installed_sha256']:
                raise ValueError('Phase scorer differs from the pinned source')
        if native_runtime is None:
            import g1_scoring_runtime as native_runtime
        self.native=native_runtime
        if observer_factory is None:
            from g1_factory_scoring_backend import module
            observer_factory=module('g1_scoring_observer',env.scene,env.task['id']).SceneScoringObserver
        self.env,self.output_dir=env,Path(output_dir)
        self.episode_id,self.case=episode_id,case
        self.thresholds=load_thresholds(task_id=env.task['id'])
        self.scorer=TaskScorer(env.task['id'],mode=mode,thresholds=self.thresholds)
        self.observer=observer_factory(env,thresholds=self.thresholds);self.observer.start()
        self.sample_hz=float(self.thresholds['values'].get('sample_hz',20.))
        self.max_control_steps=max_control_steps
        ratio=.02/float(env.model.opt.timestep)
        if not math.isclose(ratio,round(ratio)):raise ValueError('Control/physics clocks do not align')
        self.control_substeps=round(ratio)
        self.auto_finish_on_success=env.task.get('auto_finish_on_success',True)
        self.finished=False;self.active=False;self.started_at=None;self.timeout_s=None
        self.completed_control_steps=0;self.captured_physics_steps=0
        self.last_observation={};self.next_observation=-float('inf');self.last_signature=None
        self.quality_engine=None  # The native failure gate checks this before optional diagnostics.
        self.execution_frozen=False;self.finalized=False
        write(self.output_dir/'protocol.json',dict(profile=self.profile,mode=mode,thresholds=self.thresholds,
            source=lock,quality_measurements=False,event_deductions=False,case=case,
            max_control_steps=max_control_steps,observer_file=__import__('inspect').getfile(type(self.observer))))

    def start(self):
        if self.active or self.finished:return
        self.started_at=float(self.env.data.time);self.scorer.start(self.started_at);self.active=True
        self.tick(force=True)

    def _record(self,force=False):
        obs=self.last_observation
        signature=json.dumps(dict(phases={k:v.get('complete') for k,v in obs.get('phases',{}).items()},
            **{k:obs.get(k) for k in ('terminal','terminal_available','constraints_ok','valid','unavailable','fatal_events','system_error')}),sort_keys=True)
        if force or signature!=self.last_signature:
            append(self.output_dir/'observations.jsonl.gz',dict(physics_step=self.captured_physics_steps,
                monotonic_s=time.monotonic(),observation=obs))
            self.last_signature=signature

    def capture_step(self):
        if not self.active or self.finished:return
        self.captured_physics_steps+=1
        self.completed_control_steps=self.captured_physics_steps//self.control_substeps
        self.observer.capture_step()
        # Reuse the native immediate fatal/system-error gate, including its evidence.
        self.native.ScoringRuntime._finish_captured_failure(self)
        if not self.finished and self.completed_control_steps>=self.max_control_steps:self.tick(force=True)

    def tick(self,*,force=False):
        if not self.active or self.finished:return
        now=float(self.env.data.time)
        if not force and now+1e-9<self.next_observation:return
        self.last_observation=self.observer.observe()
        snap=self.scorer.update(self.last_observation);self._record()
        self.next_observation=now+1/self.sample_hz
        if snap.get('execution_valid') is False:return self.finish('system_error',invalid=True)
        if snap.get('terminated') or snap.get('status')=='failed':return self.finish('terminated')
        if self.auto_finish_on_success and snap.get('ready_to_finish'):return self.finish('completed')
        if self.auto_finish_on_success and self.native.terminal_review_ready(snap):return self.finish('terminal_pending_review')
        if self.completed_control_steps>=self.max_control_steps:return self.finish('control_step_limit')
        return snap

    def finish(self,reason,*,invalid=False):
        if not self.finished:
            self.scorer.update({'sim_time':float(self.env.data.time)})
            self.scorer.finish(reason,invalid=invalid)
            self.finished=True;self.active=False;self._record(force=True)
        return self.snapshot()

    def mark_execution_frozen(self,reason=None):
        if not self.finished:raise RuntimeError('Cannot freeze unfinished execution')
        self.execution_frozen=True
        return self.snapshot()

    def snapshot(self):
        return self.scorer.snapshot()

    def finalize(self):
        if not self.finished or not self.execution_frozen:raise RuntimeError('Stop execution before sealing scoring')
        snapshot=self.snapshot()
        if not self.finalized:
            write(self.output_dir/'score.json',snapshot)
            write(self.output_dir/'SEALED.json',dict(score_sha256=digest(self.output_dir/'score.json'),
                observation_sha256=digest(self.output_dir/'observations.jsonl.gz'),
                captured_physics_steps=self.captured_physics_steps,completed_control_steps=self.completed_control_steps,
                execution_frozen=True,profile=self.profile))
            self.finalized=True
        return snapshot
