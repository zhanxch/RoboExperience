"""Compact 50 Hz render states; native scorer owns per-physics-step score evidence."""
from pathlib import Path
import os
import time
import numpy as np
from .io import write, read, digest

# Parameters changed by native frozen-state restoration and native GR00T setup.
# Meshes/textures are referenced from the immutable Benchmark MJB, never copied.
MODEL_ARRAYS = ('body_pos','body_quat','geom_pos','geom_quat','geom_rgba','geom_group',
                'geom_contype','geom_conaffinity','actuator_gainprm','actuator_biastype','actuator_biasprm')


class Recorder:
    def __init__(self, env, directory, chunk_size=250):
        import mujoco as mj
        if type(chunk_size) is not int or chunk_size<1:raise ValueError('Positive chunk size required')
        self.env,self.directory,self.chunk_size=env,Path(directory),chunk_size
        self.directory.mkdir(parents=True,exist_ok=False)
        self.buffer=[];self.files=[];self.samples=0;self.closed=False;self.last_time=None
        self.spec=mj.mjtState.mjSTATE_INTEGRATION
        self.size=mj.mj_stateSize(env.model,self.spec)
        source=getattr(env,'model_path',None)
        if not source or not Path(source).is_file():
            raise ValueError('Compact recording requires the immutable source model_path')
        source=Path(source).resolve()
        overlay={name:getattr(env.model,name).copy() for name in MODEL_ARRAYS}
        overlay['integrator']=np.asarray(int(env.model.opt.integrator))
        np.savez_compressed(self.directory/'model-overlay.npz',**overlay)
        self.visual=env.model.geom_rgba.copy()
        write(self.directory/'model.json',dict(mujoco_version=mj.__version__,state_spec=int(self.spec),state_size=self.size,
            source_model=str(source),source_model_sha256=digest(source),overlay_sha256=digest(self.directory/'model-overlay.npz'),
            timestep=float(env.model.opt.timestep),recording_hz=50,physics_hz=1/env.model.opt.timestep,
            body_names=[env.model.body(i).name for i in range(env.model.nbody)],
            joint_names=[env.model.joint(i).name for i in range(env.model.njnt)],
            note='MuJoCo integration state includes qpos/qvel/act/ctrl/mocap/eq_active; derived poses and contacts are not duplicated. Native scorer stores quality evidence.'))

    def capture(self, command):
        import mujoco as mj
        if self.closed:raise RuntimeError('Recording already sealed')
        m,d=self.env.model,self.env.data
        if self.last_time==float(d.time):return
        state=np.empty(self.size);mj.mj_getState(m,d,state,self.spec)
        item=dict(state=state,command=np.asarray(command).copy(),sim_time=np.array(d.time),monotonic_s=np.array(time.monotonic()),
            ink_erased=np.asarray(self.env.whiteboard.erased).copy(),magnet_previous=self.env.magnet.previous.copy(),
            magnet_previous_drag=getattr(self.env.magnet,'previous_drag',np.empty(0)).copy())
        changed=np.flatnonzero(np.any(m.geom_rgba!=self.visual,axis=1))
        if len(changed):
            from .io import append
            append(self.directory/'visual-events.jsonl',dict(sample=self.samples,geom_ids=changed.tolist(),rgba=m.geom_rgba[changed].tolist()))
            self.visual[:]=m.geom_rgba
        self.buffer.append(item);self.samples+=1;self.last_time=float(d.time)
        if len(self.buffer)>=self.chunk_size:self.flush()

    def flush(self):
        if not self.buffer:return
        rows=self.buffer
        packet={k:np.stack([r[k] for r in rows]) for k in rows[0]}
        name=f'states-{len(self.files):05d}.npz'
        with (self.directory/name).open('wb') as stream:
            np.savez_compressed(stream,**packet);stream.flush();os.fsync(stream.fileno())
        self.files.append(dict(path=name,sha256=digest(self.directory/name),samples=len(rows)))
        self.buffer=[]
        write(self.directory/'manifest.json',dict(state='RECORDING',samples=self.samples,chunks=self.files))

    def close(self):
        if self.closed:return
        self.flush()
        visual=self.directory/'visual-events.jsonl'
        write(self.directory/'manifest.json',dict(state='SEALED',samples=self.samples,chunks=self.files,
            visual_events_sha256=digest(visual) if visual.exists() else None,
            model_metadata_sha256=digest(self.directory/'model.json')))
        self.closed=True


def verify(directory, source_model=None):
    directory=Path(directory);manifest=read(directory/'manifest.json');meta=read(directory/'model.json')
    if manifest['state']!='SEALED':raise ValueError('Recording has not been sealed')
    if digest(directory/'model.json')!=manifest['model_metadata_sha256']:raise ValueError('Model metadata changed')
    if digest(source_model or meta['source_model'])!=meta['source_model_sha256']:raise ValueError('Source model changed/missing')
    if digest(directory/'model-overlay.npz')!=meta['overlay_sha256']:raise ValueError('Model overlay changed')
    visual=directory/'visual-events.jsonl'
    if (digest(visual) if visual.exists() else None)!=manifest['visual_events_sha256']:raise ValueError('Visual evidence changed')
    total=0;last=None
    for chunk in manifest['chunks']:
        path=directory/chunk['path']
        if digest(path)!=chunk['sha256']:raise ValueError('State chunk changed')
        with np.load(path,allow_pickle=False) as data:
            times=data['sim_time']
            if len(times)!=chunk['samples'] or not np.isfinite(times).all() or np.any(np.diff(times)<=0):raise ValueError('Discontinuous state clock')
            if last is not None and times[0]<=last:raise ValueError('Overlapping chunks')
            if data['state'].shape!=(len(times),meta['state_size']):raise ValueError('State size mismatch')
            if not np.isfinite(data['state']).all():raise ValueError('Nonfinite physics state')
            last=times[-1];total+=len(times)
    if total!=manifest['samples'] or total<1:raise ValueError('Missing state samples')
    return dict(samples=total,final_sim_time=float(last),verified=True,recording_hz=meta['recording_hz'])


def restored_states(directory, source_model=None):
    """Yield model,data at stored times using mj_forward only; never mj_step."""
    import mujoco as mj
    import json
    directory=Path(directory);verify(directory,source_model)
    meta=read(directory/'model.json');manifest=read(directory/'manifest.json')
    if mj.__version__!=meta['mujoco_version']:raise ValueError('Use the recorded MuJoCo version')
    model=mj.MjModel.from_binary_path(str(source_model or meta['source_model']))
    data=mj.MjData(model)
    with np.load(directory/'model-overlay.npz',allow_pickle=False) as overlay:
        for name in MODEL_ARRAYS:getattr(model,name)[:]=overlay[name]
        model.opt.integrator=int(overlay['integrator'])
    mj.mj_setConst(model,data)
    events={}
    path=directory/'visual-events.jsonl'
    if path.exists():
        for line in path.read_text().splitlines():
            event=json.loads(line);events[event['sample']]=event
    index=0
    for chunk in manifest['chunks']:
        with np.load(directory/chunk['path'],allow_pickle=False) as packet:
            for state in packet['state']:
                if index in events:
                    event=events[index];model.geom_rgba[event['geom_ids']]=event['rgba']
                mj.mj_setState(model,data,state,meta['state_spec'])
                mj.mj_forward(model,data)
                yield model,data,index
                index+=1
