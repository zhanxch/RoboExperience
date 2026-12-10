import json
import shutil
import subprocess
import pytest
from roboexperience_dojo.dataset import import_lerobot
from roboexperience_dojo.experience import load_demo

def test_aligned_lerobot_import_and_mismatch_rejection(tmp_path):
    pa=pytest.importorskip('pyarrow');pq=pytest.importorskip('pyarrow.parquet')
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):pytest.skip('FFmpeg/ffprobe required')
    video=tmp_path/'video.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=16x16:r=50','-frames:v','5','-pix_fmt','yuv420p',str(video)],check=True)
    parquet=tmp_path/'episode.parquet';pq.write_table(pa.table({'observation.state':[[.1,.2]]*5}),parquet)
    info=tmp_path/'info.json';info.write_text(json.dumps({'fps':50,'features':{'observation.state':{'names':['left','right']}}}))
    result=import_lerobot(parquet,video,info,'H02','bowl to sink',tmp_path/'demo','source label',True)
    demo=load_demo(result)
    assert demo['frame_count']==5 and demo['frames'][-1]['frame']==4
    info.write_text(json.dumps({'fps':25,'features':{'observation.state':{'names':['left','right']}}}))
    with pytest.raises(ValueError,match='mismatch'):import_lerobot(parquet,video,info,'H02','task',tmp_path/'bad','source label')
    assert not (tmp_path/'bad').exists()
