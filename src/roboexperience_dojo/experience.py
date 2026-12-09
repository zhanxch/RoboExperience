"""Two complete demonstrations -> observations -> phases -> conditional lessons.

The graph schema is RoboExperience-compatible. No motor arrays enter retrieval.
"""
import base64
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import numpy as np
from .io import digest, read, write

from .legacy.expert_stages_prompts import COMMON, OBSERVE, PHASES, LESSONS


def image_input(path):
    from PIL import Image
    import io
    with (Image.fromarray(path) if isinstance(path,np.ndarray) else Image.open(path)) as im:
        im = im.convert('RGB')
        im.thumbnail((960, 720))
        stream = io.BytesIO()
        im.save(stream, format='JPEG', quality=85)
    return dict(type='input_image', image_url='data:image/jpeg;base64,' + base64.b64encode(stream.getvalue()).decode())


def load_demo(path):
    path = Path(path).resolve()
    demo = read(path)
    if demo.get('schema') != 'roboexperience-dojo.demo.v1':
        raise ValueError('Unsupported demo manifest schema')
    if not re.fullmatch(r'[HORI](0[1-9]|10)', demo.get('task', '')):
        raise ValueError('Unknown Main task ID')
    if type(demo.get('frame_count')) is not int or demo['frame_count'] < 3 or not np.isfinite(demo.get('frequency_hz', 0)) or demo.get('frequency_hz', 0) <= 0:
        raise ValueError('Invalid complete trajectory length/frequency')
    if demo.get('source_outcome', {}).get('success') is False:
        raise ValueError('Explicit source failure cannot initialize an expert-success pair')
    if not demo.get('verification_label') or not demo.get('instruction') or not demo.get('sources'):
        raise ValueError('Instruction, source files and verification label are required')
    for source in demo['sources']:
        file = (path.parent / source['path']).resolve()
        if digest(file) != source['sha256']:
            raise ValueError('Source checksum mismatch')
    frames = demo['frames']
    ids = [f['frame'] for f in frames]
    if len(ids)<3 or ids != sorted(set(ids)) or ids[0] != 0 or ids[-1] != demo['frame_count'] - 1:
        raise ValueError('Ordered unique sampled frames must include both episode endpoints')
    for frame in frames:
        if type(frame['frame']) is not int or not 0 <= frame['frame'] < demo['frame_count']:
            raise ValueError('Invalid frame index')
        image = (path.parent / frame['image']).resolve()
        if digest(image) != frame['image_sha256']:
            raise ValueError('Image checksum mismatch')
        frame['image'] = str(image)
        if not np.isfinite(frame['time_s']) or abs(frame['time_s'] - frame['frame'] / demo['frequency_hz']) > 1 / demo['frequency_hz']:
            raise ValueError('Frame timestamp is not aligned with the source clock')
    demo['manifest_sha256'] = digest(path)
    return demo


def validate_phases(phases, demo):
    if not 2 <= len(phases) <= 8:
        raise ValueError('Expected 2-8 phases')
    available = {f['frame'] for f in demo['frames']}
    previous = 0
    for i, phase in enumerate(phases, 1):
        a, b = phase['start_frame'], phase['end_frame']
        if type(a) is not int or type(b) is not int or a != previous or not a < b or a not in available or b not in available:
            raise ValueError('Phase coverage must use ordered sampled shared boundaries')
        for key in ('title', 'cue', 'operation', 'feedback'):
            if not isinstance(phase.get(key), str) or not phase[key].strip():
                raise ValueError(f'Missing phase {key}')
        phase['id'] = f'p{i:02d}'
        previous = b
    if previous != demo['frame_count'] - 1:
        raise ValueError('Phases do not cover final state')


def validate_lessons(value, phases):
    rows = value['phases']
    if len(rows) != len(phases) or [r['id'] for r in rows] != [p['id'] for p in phases]:
        raise ValueError('Lessons must cover every phase once, in order')
    for row, phase in zip(rows, phases):
        if not 1 <= len(row['lessons']) <= 3:
            raise ValueError('Expected 1-3 lessons per phase')
        for lesson in row['lessons']:
            if lesson['kind'] not in ('observed_fact', 'recommendation', 'hypothesis'):
                raise ValueError('Unknown lesson evidence kind')
            for key in ('statement', 'applies_when', 'check_next_time'):
                if not isinstance(lesson.get(key), str) or not lesson[key].strip():
                    raise ValueError('Incomplete lesson')
            frames = lesson['evidence_frames']
            if not frames or any(type(f) is not int or f not in (phase['start_frame'], phase['end_frame']) for f in frames):
                raise ValueError('Lesson citations must refer to supplied phase boundary evidence')
        phase['lessons'] = row['lessons']


def extract(demo, client):
    from .legacy.extraction import stage,content_for,validate_observations,validate_phases as check_phases,validate_lessons as check_lessons
    roster={f['frame']:f for f in demo['frames']};frames=sorted(roster);observations=[]
    facts=dict(target=dict(task=demo['task'],instruction=demo['instruction']),recorded_instruction=demo['instruction'],visual_limitations=demo['verification_label'],source_frames=demo['frame_count'])
    directory=Path(client.output)
    for start in range(0,len(frames),16):
        window=frames[max(0,start-1):start+16]
        content=content_for({**facts,'window_frames':window},window,roster)
        value=stage(directory/f'01-observations-{start//16+1:02d}',OBSERVE,content,lambda v,w=window:validate_observations(v,set(w)))
        observations.extend(value['observations'])
    verdict=dict(task_matches=True,verdict='supported_success',reason='Hash-bound recorded native success; not current benchmark validation.',evidence_frames=[frames[0],frames[-1]])
    admission=dict(source_native_success=demo.get('source_outcome',{}).get('success') is True,current_benchmark_validated=False)
    if not admission['source_native_success']:raise ValueError('This extraction path requires source success; visual review must be performed separately')
    value=stage(directory/'03-phases',PHASES,content_for({**facts,'admission':admission,'verification':verdict,'observations':observations,'allowed_frames':frames},[],roster),lambda v:check_phases(v,set(frames)))
    if not value['task_matches']:raise ValueError('Historical task mismatch')
    phases={f'p{i:02d}':p for i,p in enumerate(value['phases'],1)}
    boundaries=sorted({f for phase in phases.values() for f in (phase['start_frame'],phase['end_frame'])})
    lessons=stage(directory/'04-lessons',LESSONS,content_for({**facts,'phases':phases,'verification':verdict},boundaries,roster),lambda v:check_lessons(v,phases))
    byid={v['id']:v['lessons'] for v in lessons['phases']}
    return dict(observations=observations,phases=[dict(**phase,id=pid,lessons=byid[pid]) for pid,phase in phases.items()])


def build_pair(manifests, output, client_factory):
    demos = [load_demo(p) for p in manifests]
    if len(demos) != 2 or len({d['task'] for d in demos}) != 1:
        raise ValueError('Exactly two expert demonstrations of the same task are required')
    source_ids = [tuple(sorted(s['sha256'] for s in d['sources'])) for d in demos]
    if source_ids[0] == source_ids[1]:
        raise ValueError('Duplicate expert trajectory')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    episodes = []
    for i, demo in enumerate(demos, 1):
        directory = output / f'expert-{i:02d}'
        annotation = extract(demo, client_factory(directory / 'api'))
        frames = deepcopy(demo['frames'])
        for frame in frames:
            dest = directory / 'images' / f'{frame["frame"]:08d}{Path(frame["image"]).suffix}'
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(frame['image'], dest)
            frame['image'] = str(dest.relative_to(output))
        episode = dict(id=f'{demo["task"]}-expert-{i:02d}', task=demo['task'], instruction=demo['instruction'],
            origin='historical_expert', verification_label=demo['verification_label'],
            source_outcome=demo.get('source_outcome'), current_benchmark_validated=False,
            source_hashes=[s['sha256'] for s in demo['sources']], manifest_sha256=demo['manifest_sha256'], source_manifest=str(Path(manifests[i-1]).resolve()),
            frequency_hz=demo['frequency_hz'], frame_count=demo['frame_count'], frames=frames, **annotation)
        episodes.append(episode)
        write(directory / 'experience.json', episode)
    bank = dict(schema='roboexperience-dojo.bank.v1', task=demos[0]['task'], episodes=episodes)
    write(output / 'bank.json', bank)
    write(output / 'COMMITTED.json', dict(bank_sha256=digest(output / 'bank.json'), expert_episodes=2))
    return bank


class ExperienceBank:
    """Reuses upstream GraphRetriever; lessons augment cue/action text and evidence packets."""
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.bank = read(self.path)
        receipt = read(self.path.with_suffix('.committed.json') if self.path.with_suffix('.committed.json').exists() else self.path.parent / 'COMMITTED.json')
        if digest(self.path) != receipt['bank_sha256']:
            raise ValueError('Uncommitted or changed experience bank')
        for episode in self.bank['episodes']:
            for frame in episode['frames']:
                if digest(self.path.parent/frame['image'])!=frame['image_sha256']:
                    raise ValueError('Experience image checksum mismatch')
        import roborag
        root = Path(__file__).resolve().parents[1] / 'roborag'
        if Path(roborag.__file__).resolve().parent != root:
            raise RuntimeError('Install this repository so roborag and roboexperience_dojo load from the same package installation')
        lock=read(Path(__file__).with_name('compatibility.lock.json'))
        for item in lock['roboexperience_files']:
            if digest(root/Path(item['path']).relative_to('src/roborag'))!=item['sha256']:
                raise ValueError('RoboExperience retrieval implementation differs from the tested version')
        from roborag import graph_bank as graph_api, graph_retrieval as retrieval
        self.graphs, self.packets = {}, {}
        index = dict(method='RoboExperience GraphRetriever with conditional lessons', graphs=[], phases=[], chunks=[])
        for episode in self.bank['episodes']:
            meta = dict(id=episode['id'], task=episode['task'], instruction=episode['instruction'], episode=episode['id'],
                        path='historical-evidence', sha256=episode['manifest_sha256'], frames=episode['frame_count'],
                        frequency=episode['frequency_hz'], cameras=['historical'])
            phases = [dict(start_frame=p['start_frame'], end_frame=p['end_frame']+1 if j==len(episode['phases'])-1 else p['end_frame'],
                title=p['title'], summary=p['operation'], objects=[], cue=p['cue'], action=p['operation'], feedback=p['feedback'])
                for j,p in enumerate(episode['phases'])]
            graph = graph_api.make_graph(meta, dict(title=episode['instruction'], summary=episode['verification_label'], phases=phases), 'gpt')
            graph['construction']['method'] = 'responses_multimodal_conditional_lessons'
            self.graphs[graph['id']] = graph
            records = retrieval.phase_records(graph)
            for record, phase in zip(records, episode['phases']):
                record['cue'] += '\n' + '\n'.join(l['applies_when'] for l in phase['lessons'])
                record['action'] += '\n' + '\n'.join(l['statement'] for l in phase['lessons'])
                self.packets[record['id']] = dict(role='HISTORICAL_REFERENCE', source=record['id'], phase=phase,
                    verification_label=episode['verification_label'], current_benchmark_validated=False,
                    frames=[f for f in episode['frames'] if f['frame'] in (phase['start_frame'],phase['end_frame'])],
                    executable_commands_available=False)
                index['chunks'].append(dict(id=record['id']+':evidence', graph_id=graph['id'], node_id=record['node_id'],
                    start=record['start'], end=record['end'], frequency=episode['frequency_hz'], before_state={},
                    action_space='historical-evidence/no-command-playback'))
            index['phases'].extend(records)
            index['graphs'].append(dict(id=graph['id'], graph_id=graph['id'], task=episode['task'], task_name=episode['instruction'],
                title=episode['instruction'], instruction=episode['instruction'], initial_cue=records[0]['cue'],
                reported_outcome=episode['verification_label'], episode_trace=[dict(id=p['node_id'],recorded_step=p['title']) for p in records]))
        self.retriever = retrieval.GraphRetriever(index, self.graphs.__getitem__, lambda g: None)
        self.index = index

    def export(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=False)
        for name, graph in self.graphs.items():write(directory/'graphs'/f'{name}.json',graph)
        write(directory/'execution-index.json',self.index)

    def retrieve(self, goal, observation, mode='plan'):
        result = self.retriever.retrieve(dict(task=self.bank['task'], goal=goal, observation=observation, mode=mode, k=2))
        packet = json.loads(result['model_context'])
        for memory in packet['memories']:
            memory.pop('initial_image', None)
            memory.pop('action_reference', None)
            if memory['source'] in self.packets:
                memory['lessons'] = self.packets[memory['source']]['phase']['lessons']
        return packet

    def reference(self, source):
        return deepcopy(self.packets[source])
