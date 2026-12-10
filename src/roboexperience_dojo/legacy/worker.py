"""Private single-threaded native worker. Kit and MuJoCo never enter API threads."""
import base64,json,os,socket,traceback
from pathlib import Path
from ..benchmark import BenchmarkInstallation,NativeEnvironment
from ..camera import PersistentIsaacFactory
from .backend import Backend,ActionRejected
from ..io import write,read


def serve(address):
    camera=PersistentIsaacFactory();backend=None;env=None
    sock=socket.socket(socket.AF_UNIX);sock.bind(address);os.chmod(address,0o600);sock.listen(1)
    connection,_=sock.accept();stream=connection.makefile('rwb')
    def packet():
        return dict(state=backend.state(),image=base64.b64encode(backend.image()).decode(),interface=backend.interface,terminal=backend.terminal,
            robot_card=str(env.output/'native/current_robot.json'))
    try:
        for line in stream:
            request=json.loads(line);op=request['op'];response={};shutdown=False
            try:
                if op=='start':
                    if env and not env.closed:raise RuntimeError('Previous episode has not sealed')
                    cfg=request['config'];install=BenchmarkInstallation(cfg['benchmark_bundle'],cfg['scenes'])
                    env=NativeEnvironment(install,cfg['task'],cfg.get('trial',1),request['output'],cfg.get('base_limits'),camera,max_control_steps=cfg.get('max_control_steps',9000),record_replay=cfg.get('record_replay',False),scoring_profile=cfg.get('scoring_profile','phase_completion'),execution_profile='legacy_full40')
                    backend=Backend(env);response=packet();response.update(scene_reused=camera.camera.scene_reused,renderer_epoch=camera.epoch,depth_audit=camera.camera.depth_audit)
                    write(env.output/'depth-audit.json',camera.camera.depth_audit)
                elif op=='execute':
                    receipt=backend.execute(request['rows']);response=packet();response['receipt']=receipt
                elif op=='measure':response=backend.measure_pixel(request['u'],request['v'])
                elif op=='finish':
                    env.close(request['reason'],invalid=request.get('invalid',False))
                    response=dict(result=read(env.output/'result.json'),seal=read(env.output/'SEALED.json'))
                elif op=='shutdown':
                    if env and not env.closed:env.close('interrupted',invalid=True)
                    shutdown=True;response={'acknowledged':True}
                else:raise ValueError('Unknown native worker operation')
                message=dict(ok=True,value=response)
            except BaseException as exc:
                message=dict(ok=False,error=type(exc).__name__,rejected=isinstance(exc,ActionRejected),message=str(exc))
                if env:write(env.output/'worker-error.json',dict(operation=op,**message,traceback=traceback.format_exc()))
            stream.write(json.dumps(message,ensure_ascii=False,allow_nan=False).encode()+b'\n');stream.flush()
            if shutdown:break
    finally:
        if env and not env.closed:env.close('interrupted',invalid=True)
        stream.close();connection.close();sock.close()
        camera.shutdown()

if __name__=='__main__':
    import sys
    serve(sys.argv[1])
