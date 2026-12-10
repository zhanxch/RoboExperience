"""Validate optical depth against radial depth from the same USD render product.

USD visual surfaces need not equal MuJoCo collision surfaces. This audits the
camera projection and depth convention without claiming geometric equivalence.
"""
import numpy as np


def validate_depth(optical, radial, *, width, height, focal, horizontal_aperture,
                   vertical_aperture, camera_to_world, eye, forward, up):
    optical=np.asarray(optical);radial=np.asarray(radial)
    if optical.shape!=(height,width) or radial.shape!=optical.shape:
        raise ValueError('Isaac optical/radial image dimensions differ')
    matrix=np.asarray(camera_to_world,dtype=float)
    # Gf uses row-vector transforms; USD camera looks along local -Z, up +Y.
    pose_error=max(float(np.max(np.abs(matrix[3,:3]-eye))),
                   float(np.max(np.abs(-matrix[2,:3]-forward))),
                   float(np.max(np.abs(matrix[1,:3]-up))))
    if pose_error>1e-6:raise ValueError('Isaac USD camera pose differs from advertised rays')
    if min(focal,horizontal_aperture,vertical_aperture)<=0:raise ValueError('Invalid camera aperture')
    fx=width*focal/horizontal_aperture;fy=height*focal/vertical_aperture
    yy,xx=np.indices(optical.shape)
    norm=np.sqrt(1+((xx+.5-width/2)/fx)**2+((yy+.5-height/2)/fy)**2)
    valid=np.isfinite(optical)&np.isfinite(radial)&(optical>0)&(optical<990)&(radial>0)
    # Discontinuities may have different anti-aliasing coverage. Select interiors
    # solely by optical-depth continuity, never by depth agreement.
    low=optical.copy();high=optical.copy()
    for dy in (-1,0,1):
        for dx in (-1,0,1):
            shifted=np.roll(optical,(dy,dx),(0,1))
            low=np.minimum(low,shifted);high=np.maximum(high,shifted)
    valid&=(high-low<.01)
    valid[:2]=False;valid[-2:]=False;valid[:,:2]=False;valid[:,-2:]=False
    points=np.argwhere(valid)
    if len(points)<3:raise ValueError('Too few finite USD surfaces to verify RGB-D projection')
    selected=points[np.linspace(0,len(points)-1,min(64,len(points)),dtype=int)]
    errors=[abs(float(radial[v,u])-float(optical[v,u])*norm[v,u]) for v,u in selected]
    maximum=float(max(errors))
    report=dict(status='validated',source='Isaac optical versus radial depth; USD camera world transform',
        count=len(errors),max_error_m=maximum,tolerance_m=.015,pose_error=pose_error,
        pixels=[[int(u),int(v)] for v,u in selected],errors_m=[float(x) for x in errors],
        fx=float(fx),fy=float(fy),physics_advanced=False,
        geometry_scope='Actual USD visible surfaces; not MuJoCo collision geometry')
    if maximum>.015:raise ValueError('Isaac RGB-D projection mismatch: '+str(report))
    return report
