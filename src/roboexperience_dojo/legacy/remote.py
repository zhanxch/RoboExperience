"""Audited IPC boundary equivalent to the old native HTTP worker separation."""
import base64,json,os,socket,subprocess,tempfile,threading,time
from pathlib import Path
from types import SimpleNamespace
from .backend import ActionRejected
from .nominal_ik import NominalRobot

class NativeWorker:
    def __init__(self,python,output):
        self.temp=tempfile.TemporaryDirectory(prefix='dojo-native-');address=str(Path(self.temp.name)/'rpc.sock')
        self.lock=threading.Lock();self.closed=False
        env={k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','LC_ALL','LD_LIBRARY_PATH','TMPDIR') or k.startswith(('CUDA_','NVIDIA_','XDG_'))}
        env.update(PYTHONPATH=str(Path(__file__).resolve().parents[2]),OMNI_KIT_ACCEPT_EULA='YES',ACCEPT_EULA='Y')
        self.log=Path(output).open('wb')
        self.process=subprocess.Popen([str(python),'-u','-m','roboexperience_dojo.legacy.worker',address],env=env,stdout=self.log,stderr=subprocess.STDOUT,start_new_session=True)
        self.socket=socket.socket(socket.AF_UNIX)
        deadline=time.monotonic()+600
        while True:
            if self.process.poll() is not None:raise RuntimeError('Native worker exited before ready')
            try:self.socket.connect(address);break
            except (FileNotFoundError,ConnectionRefusedError):
                if time.monotonic()>=deadline:raise TimeoutError('Native worker startup timeout')
                time.sleep(.1)
        self.stream=self.socket.makefile('rwb')
    def call(self,op,**arguments):
        with self.lock:
            self.socket.settimeout(None if op in ('finish','shutdown') else 900)
            self.stream.write(json.dumps(dict(op=op,**arguments),allow_nan=False).encode()+b'\n');self.stream.flush()
            line=self.stream.readline()
            if not line:raise RuntimeError('Native worker exited before acknowledgement')
            reply=json.loads(line)
            if not reply['ok']:
                if reply.get('rejected'):raise ActionRejected(reply['message'])
                raise RuntimeError('Native worker '+reply['error']+': '+reply['message'])
            return reply['value']
    def close(self):
        if self.closed:return
        self.closed=True
        try:
            if self.process.poll() is None:
                self.call('shutdown');self.process.wait()
        finally:self.stream.close();self.socket.close();self.log.close();self.temp.cleanup()

class RemoteBackend:
    def __init__(self,worker,config,output):
        self.worker=worker;self.task=SimpleNamespace(task_id=config['task']);self.output=Path(output)
        self.uncertain=False;self.collect(worker.call('start',config=config,output=str(output)))
        self.robot=NominalRobot(self.packet['robot_card'])
    def collect(self,packet):
        self.packet=packet;self.interface=packet['interface'];self.terminal=packet['terminal'];self.png=base64.b64decode(packet['image'])
    def state(self):return self.packet['state']
    def image(self):return self.png
    def measure_pixel(self,u,v):return self.worker.call('measure',u=u,v=v)
    def execute(self,rows):
        if self.uncertain:raise RuntimeError('Uncertain execution; no blind retry')
        self.uncertain=True
        from .audit import timing_event
        timing_event(self.output,'physics_execution_begin',step_index=self.state()['step'],requested_control_rows=len(rows))
        try:packet=self.worker.call('execute',rows=rows)
        except ActionRejected:self.uncertain=False;raise
        self.collect(packet);self.uncertain=False
        timing_event(self.output,'physics_execution_ack',step_index=self.state()['step'],terminated=self.terminal,physics_paused=True)
        return packet['receipt']
    def finish(self,reason,invalid=False):return self.worker.call('finish',reason=reason,invalid=invalid or self.uncertain)
