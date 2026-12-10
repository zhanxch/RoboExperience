"""Original full40 evidence presentation over portable expert manifests."""
import io,json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from PIL import Image
from ..io import read,digest
from ..actions import JOINTS

class LegacyBank:
    def __init__(self,bank):
        from roborag.graph_bank import make_graph
        from roborag.graph_retrieval import GraphRetriever,phase_records
        self.task=bank.bank['task'];self.directory=Path('/')
        self.development=self;self.packets={};self.references={};self.graphs={}
        self.index=dict(method='Original GraphRetriever over immutable online episode components',graphs=[],phases=[],chunks=[])
        self.identity=dict(kind='online',task=self.task,sha256=digest(bank.path),episodes=len(bank.bank['episodes']))
        for ep in bank.bank['episodes']:
            source=ep['id'];is_expert=ep['origin']=='historical_expert'
            phases=[dict(start_frame=p['start_frame'],end_frame=p['end_frame'],title=p['title'],summary=p['operation'],objects=[],cue=p['cue'],action=p['operation'],feedback=p['feedback']) for p in ep['phases']]
            meta=dict(id=source,task=self.task,instruction=ep['instruction'],episode=source,path='historical-evidence',sha256=ep['manifest_sha256'],frames=ep['frame_count'],frequency=ep['frequency_hz'],cameras=['historical_video' if is_expert else 'head'])
            graph=make_graph(meta,dict(title=f'{self.task} historical successful expert' if is_expert else f'{self.task} recorded online episode',summary=ep['verification_label'],phases=phases),'api_observation_phase_lessons' if is_expert else 'recorded-plan-boundaries')
            records=phase_records(graph);self.graphs[graph['id']]=graph
            self.index['graphs'].append(dict(id=source,graph_id=source,task=self.task,task_name=ep['instruction'],title=graph['title'],instruction=ep['instruction'],initial_cue=records[0]['cue'],reported_outcome='Historical supported success; current benchmark unvalidated' if is_expert else ep['verification_label'],episode_trace=[dict(id=p['node_id'],recorded_step=p['title']) for p in records]))
            self.index['phases']+=records
            reference=NumericalReference(ep) if is_expert else None
            for record,phase in zip(records,ep['phases']):
                sid=record['id'];lessons=[f"[{x['kind']}; frames={x['evidence_frames']}] {x['statement']} 适用：{x['applies_when']} 下次检查：{x['check_next_time']}" for x in phase['lessons']] if is_expert else phase['lessons'];record['lessons']=lessons
                frames={f['frame']:f for f in ep['frames']};a,b=phase['start_frame'],phase['end_frame']
                images={k:str((bank.path.parent/frames[f]['image']).resolve()) for k,f in [('before',a),('after',b)]}
                verification=dict(success=ep.get('source_outcome',{}).get('success'),scope='source_recorded_native' if is_expert else 'autonomous_model_online_evaluation',current_benchmark_validated=not is_expert,source_outcome=ep.get('source_outcome'))
                evidence={k:dict(frame=f,time_seconds=f/ep['frequency_hz'],measured_joints_by_name=frames[f].get('robot_state',{}),historical_only=True) if is_expert else phase[k] for k,f in [('before',a),('after',b)]}
                self.packets[sid]=dict(role='HISTORICAL_DEVELOPMENT_EXPERIENCE',source=sid,origin='historical_expert_capture' if is_expert else 'autonomous_model_online_evaluation',source_run=ep.get('source_manifest',''),native_verification=verification,observed_feedback=phase.get('observed_feedback',phase['feedback']),cue=phase['cue'],recorded_operation=phase['operation'],lessons=lessons,images=images,**evidence,action_intents=phase.get('action_intents',[]),model_interpretation=phase.get('model_interpretation',dict(plan={},causal_status='offline model annotation, not verified cause')),control_row_interval=[a,b],executable_commands_available=False,current_scene_coordinates=False,visual_evidence=ep.get('visual_evidence',{}),use='Historical expert evidence. Generate new actions using current observation; no trajectory playback.')
                self.index['chunks'].append(dict(id=sid+':evidence',graph_id=source,node_id=record['node_id'],start=record['start'],end=record['end'],frequency=ep['frequency_hz'],action_space='historical-evidence/no-command-playback'))
                if reference:
                    reference.phases[sid]=record;self.references[sid]=reference
        self.expert_reference=SimpleNamespace(phases=self.references)
        self.retriever=GraphRetriever(self.index,None,None)
    def read(self,source):
        if source not in self.packets:raise ValueError('Choose a retrieved development phase source')
        return deepcopy(self.packets[source])
    def metadata(self,source):
        if source in self.packets:
            p=self.packets[source];return dict(origin=p['origin'],native_verification=p['native_verification'],lessons=p['lessons'],read_tool='read_development_experience')
        matches=[s for s in self.packets if s.startswith(source+':')]
        if not matches:return None
        p=self.packets[matches[0]];return dict(origin=p['origin'],native_verification=p['native_verification'],read_tool='read_development_experience',phase_sources=matches)
    def reference(self,source,*args,**kwargs):
        if source not in self.references:raise ValueError('No numerical expert reference; use read_development_experience')
        self.selected=self.references[source];return self.selected.reference(source,*args,**kwargs)
    def image(self,frame):return self.selected.image(frame)

class NumericalReference:
    def __init__(self,episode):
        import pyarrow.parquet as pq
        from ..experience import load_demo
        manifest=Path(episode['source_manifest']);demo=load_demo(manifest)
        if demo['manifest_sha256']!=episode['manifest_sha256']:raise ValueError('Source expert changed')
        info=read(manifest.parent/'info.json');self.names=list(JOINTS[:28]);self.original_names=info['features']['action.wbc']['names']
        state_names=info['features']['observation.state']['names']
        table=pq.read_table(manifest.parent/'trajectory.parquet')
        measured=np.array(table['observation.state'].to_pylist());original=np.array(table['action.wbc'].to_pylist())
        self.data=dict(measured_upper=measured[:,[state_names.index(n) for n in self.names]],target_upper=original[:,[self.original_names.index(n) for n in self.names]],original_wbc43=original,timestamp=np.arange(len(original))/demo['frequency_hz'])
        self.frames=demo['frames'];ids=np.array([f['frame'] for f in self.frames]);self.data['video_frame']=np.abs(np.arange(len(original))[:,None]-ids).argmin(axis=1)
        self.phases={};self.descriptor=dict(frames=len(original),source_kind='source_recorded_expert',image_alignment='Nearest available historical Isaac sample; exact numerical source frame preserved')
    def image(self,frame):
        selected=self.frames[int(self.data['video_frame'][frame])]
        stream=io.BytesIO()
        with Image.open(selected['image']) as im:im.convert('RGB').save(stream,format='JPEG')
        return stream.getvalue()

    def reference(self, source, section='start', start_frame=None, count=24, include_actions=False):
            phase = self.phases.get(source)
            if phase is None:
                raise ValueError('Only the selected expert exposes numerical windows; construction records remain evidence-only')
            if section not in ('start','end') or type(count) is not int or not 1 <= count <= 24:
                raise ValueError('Choose a retrieved phase, section start/end, and count 1..24')
            if type(include_actions) is not bool:
                raise ValueError('include_actions must be boolean')
            stop = min(phase['end'], self.descriptor['frames'] - 1)
            start = (phase['start'] if section == 'start' else max(phase['start'], stop-count)) if start_frame is None else start_frame
            if type(start) is not int or not phase['start'] <= start < stop:
                raise ValueError('Frame must belong to the cited historical phase with an available next state')
            end = min(start + count, stop)
            def state(frame):
                return dict(frame=frame, timestamp_s=float(self.data['timestamp'][frame]),
                    measured_upper=self.data['measured_upper'][frame].tolist(),
                    historical_target_upper=self.data['target_upper'][frame].tolist(),
                    image_video_frame=int(self.data['video_frame'][frame]))
            packet = dict(role='HISTORICAL_REFERENCE', source=source,
                action_space='g1-dex3/historical-upper28-by-name',
                phase_interval=[phase['start'],phase['end']], interval=[start,end],
                before=state(start), after=state(end), upper_joint_names=self.names,
                operation=phase['action'], historical_feedback=phase['feedback'],
                missing_live_columns='28:36 NOT AVAILABLE: do not fill waist/height/velocity/yaw with invented zeros',
                current_success_evidence=False, executable_commands_available=False,
                current_scene_coordinates=False, reference_schema='roboexperience.expert-reference.h02-window.v1',
                source_kind=self.descriptor['source_kind'],
                image_alignment=self.descriptor['image_alignment'])
            if include_actions:
                packet['target_upper_rows'] = self.data['target_upper'][start:end].tolist()
                packet['original_wbc43_rows'] = self.data['original_wbc43'][start:end].tolist()
                packet['original_wbc43_joint_names'] = self.original_names
                packet['original_wbc43_semantics'] = 'Historical source order only; never executable as live command36'
            return packet
