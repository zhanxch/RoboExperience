"""Import named robot proprioception from LeRobot parquet and aligned video.

Actions are not coerced: SONIC latent / wbc43 recordings remain historical evidence.
"""
from pathlib import Path
import subprocess
import json
from fractions import Fraction
import numpy as np
from .io import digest,read,write


def import_lerobot(parquet,video,info,task,instruction,output,verification_label,source_success=None,samples=40):
    import pyarrow.parquet as pq
    if samples<3:raise ValueError('At least three samples are required')
    parquet,video,info=map(lambda p:Path(p).resolve(),(parquet,video,info))
    metadata=read(info)
    frequency=float(metadata.get('fps',metadata.get('frequency',0)))
    names=metadata['features']['observation.state']['names']
    table=pq.read_table(parquet,columns=['observation.state'])
    count=len(table)
    if count<3 or not np.isfinite(frequency) or frequency<=0:raise ValueError('Explicit positive source FPS required')
    probe=json.loads(subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-count_frames',
        '-show_entries','stream=avg_frame_rate,nb_read_frames','-of','json',str(video)],check=True,capture_output=True,text=True).stdout)
    stream=probe['streams'][0]
    if int(stream['nb_read_frames'])!=count or not np.isclose(float(Fraction(stream['avg_frame_rate'])),frequency):
        raise ValueError('Video/parquet frame count or FPS mismatch; provide an explicitly aligned source')
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    frames=[]
    for frame in sorted(set(np.linspace(0,count-1,min(samples,count),dtype=int).tolist())):
        path=output/f'{frame:08d}.png'
        # Select the exact decoded source frame. Do not interpolate missing frames.
        subprocess.run(['ffmpeg','-v','error','-i',str(video),'-vf',f'select=eq(n\\,{frame})',
                        '-frames:v','1','-vsync','0',str(path)],check=True,capture_output=True)
        if not path.is_file():raise ValueError('Video does not cover the complete trajectory')
        state=table.column(0)[frame].as_py()
        if len(state)!=len(names):raise ValueError('Proprioception dimension/name mismatch')
        frames.append(dict(frame=frame,time_s=frame/frequency,image=path.name,image_sha256=digest(path),
                           robot_state=dict(zip(names,state))))
    # Preserve frame-index alignment and source provenance; never resample actions.
    manifest=dict(schema='roboexperience-dojo.demo.v1',task=task,instruction=instruction,
        frame_count=count,frequency_hz=frequency,frames=frames,verification_label=verification_label,
        source_outcome={'success':source_success},sources=[dict(path=str(p),sha256=digest(p)) for p in (parquet,video,info)])
    write(output/'demo.json',manifest)
    return output/'demo.json'
