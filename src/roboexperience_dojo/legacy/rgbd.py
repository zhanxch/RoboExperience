"""Calibrated rendered surface depth, never task object state or semantic poses."""
import base64
import zlib
import numpy as np


def capture(runtime):
    s=runtime.sim;renderer=runtime.bridge.renderer
    # The preceding runtime.values() rendered CURRENT RGB using this same scene.
    renderer.enable_depth_rendering()
    try:depth=renderer.render().copy()
    finally:renderer.disable_depth_rendering()
    camera=renderer.scene.camera[0]
    torso=s.m.body('g1_torso_link').id
    rot=s.d.xmat[torso].reshape(3,3);origin=s.d.xpos[torso]
    packet=dict(role='CURRENT_SIMULATED_RGBD',width=int(depth.shape[1]),height=int(depth.shape[0]),
        eye_torso_m=(rot.T@(camera.pos-origin)).tolist(),forward_torso=(rot.T@camera.forward).tolist(),up_torso=(rot.T@camera.up).tolist(),
        near=float(camera.frustum_near),far=float(camera.frustum_far),top=float(camera.frustum_top),bottom=float(camera.frustum_bottom),
        frustum_width=float(camera.frustum_width),frustum_center=float(camera.frustum_center),sim_time_s=float(s.d.time),
        depth_encoding='zlib-base64-float32-little-endian-optical-axis-m',
        depth_data=base64.b64encode(zlib.compress(depth.astype('<f4').tobytes())).decode())
    return packet


def pixel_point(packet,u,v):
    width,height=packet['width'],packet['height']
    if type(u) is not int or type(v) is not int or not 0<=u<width or not 0<=v<height:
        raise ValueError('Pixel must be an integer inside the current RGB image')
    depth=np.frombuffer(zlib.decompress(base64.b64decode(packet['depth_data'])),dtype='<f4').reshape(height,width)
    z=float(depth[v,u])
    if not np.isfinite(z) or not 0<z<packet['far']*.99:raise ValueError('No finite visible surface depth at this pixel')
    near=packet['near'];full_width=packet['frustum_width'] or (packet['top']-packet['bottom'])*width/height
    x=(u+.5-width/2)/width*full_width+packet['frustum_center']
    y=packet['top']-(v+.5)/height*(packet['top']-packet['bottom'])
    forward=np.asarray(packet['forward_torso']);up=np.asarray(packet['up_torso']);right=np.cross(forward,up)
    direction=forward+x/near*right+y/near*up
    point=np.asarray(packet['eye_torso_m'])+z*direction
    return dict(role='CURRENT_VISIBLE_SURFACE_MEASUREMENT',pixel=[u,v],optical_axis_depth_m=z,
        point_torso_m=point.tolist(),ray_direction_torso=direction.tolist(),
        warning='Visible surface only; may be a hand or occluder. Not object center, grasp point, hidden geometry or task success.')


def ray_audit(runtime,packet):
    """Independent ray/renderer calibration check; never returned as scene truth."""
    s=runtime.sim;torso=s.m.body('g1_torso_link').id
    rot=s.d.xmat[torso].reshape(3,3);origin=s.d.xpos[torso]
    group=np.ones(6,dtype=np.uint8);group[2]=group[5]=0
    errors=[]
    for u,v in [(320,180),(220,270),(420,270),(100,100),(540,100)]:
        measurement=pixel_point(packet,u,v)
        ray=rot@measurement['ray_direction_torso'];length=np.linalg.norm(ray);ray/=length
        eye=origin+rot@packet['eye_torso_m'];geomid=np.array([-1],dtype=np.int32)
        distance=s.mj.mj_ray(s.m,s.d,eye,ray,group,1,-1,geomid)
        if distance>=0:errors.append(abs(float(distance)-measurement['optical_axis_depth_m']*length))
    report=dict(source='independent MuJoCo ray versus rendered optical depth',count=len(errors),max_error_m=max(errors,default=None),errors_m=errors,physics_advanced=False)
    if len(errors)<3 or max(errors)>.015:raise ValueError('RGB-D camera calibration mismatch: '+str(report))
    return report
