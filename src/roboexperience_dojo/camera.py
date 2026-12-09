"""Isaac render-only mirror of a Benchmark full40 task; physics remains in MuJoCo."""
import asyncio
import time
from pathlib import Path
import numpy as np
from .io import read
from .physics import copy_integration_state


class IsaacCamera:
    def __init__(self,env,installation,identity,width=640,height=360):
        # Must run in an Isaac-capable Python environment. No private interpreter fallback.
        import pyexpat  # Bind Python's Expat before Kit's private libraries.
        from isaacsim import SimulationApp
        self.app=SimulationApp(dict(headless=True,renderer='RayTracedLighting',width=width,height=height,
                                   multi_gpu=False,fast_shutdown=True,limit_cpu_threads=8,anti_aliasing=3,
                                   extra_args=['--/app/useFabricSceneDelegate=false','--/UJITSO/enabled=false']))
        self.env=env;self.width=width;self.height=height;self.closed=False
        try:self._initialize(installation,identity)
        except BaseException:
            self.app.close(wait_for_replicator=False);self.closed=True
            raise

    def _initialize(self,installation,identity):
        import mujoco as mj
        import carb
        import omni.usd
        import omni.timeline
        import omni.replicator.core as rep
        from pxr import Gf,UsdGeom,Vt
        self.mj,self.Gf,self.UsdGeom,self.Vt,self.rep=mj,Gf,UsdGeom,Vt,rep
        self.data=mj.MjData(self.env.model)
        native=identity['runtime_task'];scene=identity['scene'];figure=installation.bundle/'figure_dojo'
        folders={'H':'公寓_IsaacSim_USD','O':'办公室_IsaacSim_USD','R':'超市_IsaacSim_USD'}
        stage_path=(figure/'_fixed_render/task_entries/factory'/f'{native}_replay.usda' if native.startswith('I')
                    else figure/folders[native[0]]/'benchmark_replays'/f'{native}_replay.usda')
        reused=getattr(self,'stage_path',None)==stage_path
        if reused:
            # Restore authored scene state before rebinding the new environment.
            from pxr import Sdf
            baseline=Sdf.Layer.CreateAnonymous('episode-baseline');baseline.ImportFromString(self.baseline_session)
            session=self.stage.GetSessionLayer();self.stage.SetEditTarget(session)
            engine_roots={'Render','Replicator','OmniverseKit'}
            for prim in list(session.rootPrims):
                if prim.name not in engine_roots:self.stage.RemovePrim(str(prim.path))
            for prim in baseline.rootPrims:
                if prim.name not in engine_roots:Sdf.CopySpec(baseline,prim.path,session,prim.path)
        else:
            try:asyncio.get_event_loop()
            except RuntimeError:asyncio.set_event_loop(asyncio.new_event_loop())
            future=asyncio.ensure_future(omni.usd.get_context().open_stage_async(str(stage_path)))
            deadline=time.monotonic()+600
            while not future.done():
                self.app.update()
                if time.monotonic()>deadline:
                    future.cancel();raise TimeoutError('Isaac USD composition exceeded 600 seconds')
            if not future.result()[0]:raise RuntimeError('Unable to compose Benchmark task USD')
            self.stage=omni.usd.get_context().get_stage();self.stage.SetEditTarget(self.stage.GetSessionLayer())
            self.baseline_session=self.stage.GetSessionLayer().ExportToString()
            self.stage_path=stage_path
        self.scene_reused=reused
        self.timeline=omni.timeline.get_timeline_interface()
        self.timeline.stop();self.timeline.set_current_time(0.)
        self.app.reset_render_settings()
        rep.settings.set_render_rtx_realtime(antialiasing='DLSS')
        profile=figure/'_fixed_render/scene_profiles'/f'{scene}.json'
        for key,value in read(profile)['settings'].items():
            if isinstance(value,str) and key.endswith('cfgFilePath'):
                if not Path(value).is_absolute():value=str(installation.bundle/value)
                if not Path(value).is_file():raise FileNotFoundError('Required scene color-management profile: '+value)
            carb.settings.get_settings().set(key,value)
        carb.settings.get_settings().set('/rtx/rendermode','RaytracedLighting')
        carb.settings.get_settings().set('/app/asyncRendering',False)
        carb.settings.get_settings().set('/omni/replicator/captureOnPlay',False)
        mapping=read(installation.bundle/'runtime_assets/humanoidbench/isaac_assets'/scene/'dual_render.json')
        self.bindings=[];covered=set()
        for row in mapping['mappings']:
            bid=mj.mj_name2id(self.env.model,mj.mjtObj.mjOBJ_BODY,row['body']);prim=self.stage.GetPrimAtPath(row['path'])
            if bid<0 or not prim:continue
            x=UsdGeom.Xformable(prim);x.ClearXformOpOrder();x.SetResetXformStack(True)
            self.bindings.append((bid,x.AddTransformOp(opSuffix='roboexperiencePhysics'),Gf.Matrix4d(*np.asarray(row['offset']).ravel().tolist()),
                UsdGeom.Imageable(prim).GetVisibilityAttr(),np.flatnonzero(self.env.model.geom_bodyid==bid)))
            covered.add(row['body'])
        additions=self.stage.GetPrimAtPath('/World/RecordedBodies')
        if additions:
            for prim in additions.GetChildren():
                name=prim.GetName();bid=mj.mj_name2id(self.env.model,mj.mjtObj.mjOBJ_BODY,name)
                if bid<0 or name in covered:continue
                x=UsdGeom.Xformable(prim);x.ClearXformOpOrder();x.SetResetXformStack(True)
                self.bindings.append((bid,x.AddTransformOp(opSuffix='roboexperiencePhysics'),Gf.Matrix4d(1),
                    UsdGeom.Imageable(prim).GetVisibilityAttr(),np.flatnonzero(self.env.model.geom_bodyid==bid)))
                covered.add(name)
        missing=set(self.env.task['objects'])-covered
        if missing:raise ValueError(f'Missing task-object USD mappings: {sorted(missing)}')
        self.skins=[]
        from humanoidbench.deformable import Skinner
        for row in mapping.get('skins',[]):
            self.skins.append((Skinner(self.env.model,self.env.model.skin(row['skin']).id),
                UsdGeom.Mesh(self.stage.GetPrimAtPath(row['path']))))
        self.epoch=getattr(self,'epoch',0)+1
        self.camera=UsdGeom.Camera.Define(self.stage,f'/World/RoboExperienceCamera_{self.epoch}')
        x=UsdGeom.Xformable(self.camera.GetPrim());x.ClearXformOpOrder();self.camera_op=x.AddTransformOp()
        self.camera.GetFocalLengthAttr().Set(18.)
        self.camera.GetClippingRangeAttr().Set(Gf.Vec2f(.01,1000))
        from omni.kit.viewport.utility import get_active_viewport
        self.viewport=get_active_viewport()
        if self.viewport is None:raise RuntimeError('Isaac realtime viewport unavailable')
        self.viewport.resolution=(self.width,self.height)
        self.viewport.camera_path=str(self.camera.GetPath())
        self.viewport.set_hd_engine('rtx','RaytracedLighting')
        self.product=str(self.viewport.render_product_path)
        self.annotator=rep.AnnotatorRegistry.get_annotator('rgb');self.annotator.attach([self.product])
        self.depth_annotator=rep.AnnotatorRegistry.get_annotator('distance_to_image_plane');self.depth_annotator.attach([self.product])
        self.radial_annotator=rep.AnnotatorRegistry.get_annotator('distance_to_camera');self.radial_annotator.attach([self.product])
        carb.settings.get_settings().set('/rtx-transient/dlssg/enabled',False)
        carb.settings.get_settings().set('/rtx/post/motionblur/enabled',False)
        self.first=True

    def render(self):
        timeline_time=self.timeline.get_current_time()
        if self.timeline.is_playing():raise RuntimeError('Render-only Isaac timeline must remain stopped')
        m,d=self.env.model,self.data;Gf=self.Gf
        # Forward kinematics only on a copy; never changes the live solver state.
        copy_integration_state(m,self.env.data,d)
        for bid,op,offset,visibility,geoms in self.bindings:
            q=d.xquat[bid]
            pose=Gf.Matrix4d().SetRotate(Gf.Quatd(float(q[0]),Gf.Vec3d(*map(float,q[1:])))).SetTranslateOnly(Gf.Vec3d(*map(float,d.xpos[bid])))
            op.Set(offset*pose)
            if len(geoms):visibility.Set('invisible' if np.all(m.geom_rgba[geoms,3]<=0) else 'inherited')
        for skinner,mesh in self.skins:
            points=skinner.vertices(d)
            mesh.GetPointsAttr().Set(self.Vt.Vec3fArray.FromNumpy(points.astype(np.float32)))
            mesh.GetNormalsAttr().Set(self.Vt.Vec3fArray.FromNumpy(skinner.normals(points).astype(np.float32)))
        cid=self.env.camera_id;matrix=Gf.Matrix4d(1)
        matrix.SetRotate(Gf.Matrix3d(*d.cam_xmat[cid].reshape(3,3).T.ravel().tolist()))
        matrix.SetTranslateOnly(Gf.Vec3d(*map(float,d.cam_xpos[cid])));self.camera_op.Set(matrix)
        vertical=36*np.tan(np.deg2rad(float(m.cam_fovy[cid]))/2)
        self.camera.GetVerticalApertureAttr().Set(float(vertical))
        self.camera.GetHorizontalApertureAttr().Set(float(vertical*self.width/self.height))
        for _ in range(32):self.app.update()
        for attempt in range(10):
            self.rep.orchestrator.step(rt_subframes=2,delta_time=0.,pause_timeline=True,wait_for_render=True)
            buffer=np.asarray(self.annotator.get_data())
            depth=np.asarray(self.depth_annotator.get_data())
            radial=np.asarray(self.radial_annotator.get_data())
            if attempt>=2 and buffer.shape[:2]==(self.height,self.width) and depth.shape==radial.shape==(self.height,self.width):break
        else:raise RuntimeError('Isaac RGB-D annotators did not produce a frame')
        import carb
        if carb.settings.get_settings().get('/rtx/post/aa/op')!=3:raise RuntimeError('USD overrode DLSS setting')
        self.depth=depth.astype('<f4').copy()
        self.depth[(self.depth<=0)|~np.isfinite(self.depth)]=np.inf
        from .legacy.depth_audit import validate_depth
        r=d.cam_xmat[cid].reshape(3,3)
        self.depth_audit=validate_depth(self.depth,radial,width=self.width,height=self.height,
            focal=self.camera.GetFocalLengthAttr().Get(),horizontal_aperture=self.camera.GetHorizontalApertureAttr().Get(),
            vertical_aperture=self.camera.GetVerticalApertureAttr().Get(),
            camera_to_world=np.asarray(self.camera.ComputeLocalToWorldTransform(0)),eye=d.cam_xpos[cid],forward=-r[:,2],up=r[:,1])
        if self.timeline.is_playing() or self.timeline.get_current_time()!=timeline_time:
            raise RuntimeError('Isaac timeline advanced during render-only observation')
        self.first=False
        buffer=np.asarray(self.annotator.get_data())
        if buffer.ndim!=3:raise RuntimeError('Isaac annotator did not produce an RGB frame')
        rgb=buffer[:,:,:3].copy()
        if rgb.shape!=(self.height,self.width,3) or rgb.dtype!=np.uint8 or rgb.std()<=1:
            raise RuntimeError('Isaac camera returned a blank or malformed observation')
        return rgb

    def rgbd(self):
        import base64,zlib
        m,d=self.env.model,self.data;cid=self.env.camera_id
        torso=m.body('g1_torso_link').id;rot=d.xmat[torso].reshape(3,3);origin=d.xpos[torso]
        r=d.cam_xmat[cid].reshape(3,3);top=.01*np.tan(np.deg2rad(float(m.cam_fovy[cid]))/2)
        return dict(role='CURRENT_SIMULATED_RGBD',width=self.width,height=self.height,near=.01,far=1000.,top=float(top),bottom=float(-top),
            frustum_width=float(2*top*self.width/self.height),frustum_center=0.,eye_torso_m=(rot.T@(d.cam_xpos[cid]-origin)).tolist(),
            forward_torso=(rot.T@(-r[:,2])).tolist(),up_torso=(rot.T@r[:,1]).tolist(),sim_time_s=float(d.time),
            depth_encoding='zlib-base64-float32-little-endian-optical-axis-m',
            depth_data=base64.b64encode(zlib.compress(self.depth.tobytes())).decode())

    def close(self):
        if not self.closed:
            try:
                for annotator in (self.annotator,self.depth_annotator,self.radial_annotator):annotator.detach([self.product])
            finally:self.app.close(wait_for_replicator=False);self.closed=True


class PersistentIsaacFactory:
    """One Kit per sequential worker; new native physics and USD reset per episode."""
    def __init__(self):self.camera=None;self.active=False;self.epoch=0
    def __call__(self,env,installation,identity):
        if self.active:raise RuntimeError('Camera lease already active')
        if self.camera is None:self.camera=IsaacCamera(env,installation,identity)
        else:
            for annotator in (self.camera.annotator,self.camera.depth_annotator,self.camera.radial_annotator):annotator.detach([self.camera.product])
            self.camera.env=env;self.camera._initialize(installation,identity)
        self.active=True;self.epoch+=1
        return CameraLease(self,self.epoch)
    def shutdown(self):
        if self.active:raise RuntimeError('Cannot shut down before episode release')
        if self.camera:self.camera.close();self.camera=None


class CameraLease:
    def __init__(self,owner,epoch):self.owner=owner;self.epoch=epoch;self.closed=False
    def _check(self):
        if self.closed or self.owner.epoch!=self.epoch or not self.owner.active:raise RuntimeError('Stale camera lease')
    def render(self):self._check();return self.owner.camera.render()
    def rgbd(self):self._check();return self.owner.camera.rgbd()
    def close(self):
        if not self.closed:self._check();self.owner.active=False;self.closed=True
