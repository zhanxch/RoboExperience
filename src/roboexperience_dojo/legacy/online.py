"""Sealed episode -> plan intervals -> cited API lessons -> immutable task revision."""
import base64,json,os,io,hashlib
from copy import deepcopy
from pathlib import Path
from ..io import read,write,digest
from .offline_lessons import request,validate
from .lessons_prompts import PROMPT


def learn(run,parent_bank,output):
    run,parent_bank,output=map(Path,(run,parent_bank,output))
    if output.exists():raise ValueError('Experience revisions are append-only')
    result=read(run/'result.json');seal=read(run/'SEALED.json')
    if seal['result_sha256']!=digest(run/'result.json'):raise ValueError('Result not sealed')
    if result['status'] not in ('PASS','FAIL','BUDGET_EXHAUSTED') or result['control_steps']<=0:
        raise ValueError('Only completed physical attempts can update experience')
    audit=read(run/'autonomy-audit.json')
    if not audit['all_motion_from_this_run_model_calls']:raise ValueError('Unaudited action origin')
    bank=read(parent_bank);task=bank['task']
    source=task.lower()+'-online-'+digest(run/'result.json')[:16]
    states={int(p.stem):read(p) for p in (run/'evidence').glob('*.json')}
    if 0 not in states or states[max(states)]['native_env_steps']!=result['control_steps']:raise ValueError('Missing endpoint evidence')
    events=[json.loads(line) for line in (run/'mcp-calls.jsonl').read_text().splitlines()]
    plans={e['request']['observed_at_step']:e['request'] for e in events if e['tool']=='record_plan'}
    endpoints=sorted({0,max(states),*plans});phases=[];records={};phase_map={};images={};frames={}
    status=result['status'];label={'PASS':'成功 / success','FAIL':'失败 / failure','BUDGET_EXHAUSTED':'未完成，预算耗尽 / incomplete, budget exhausted'}[status]
    feedback=dict(evaluation_status=status,native_success=result['native_success'],scope='Final historical episode outcome; not proof that this interval succeeded')
    def public(obs):return {k:obs[k] for k in ('step','native_env_steps','state','base_proprioception','hand_tactile') if k in obs}
    for a,b in zip(endpoints,endpoints[1:]):
        before,after=states[a],states[b]
        start,end=before['native_env_steps'],after['native_env_steps']
        if end<=start:continue
        i=len(phases)+1;pid=f'p{i:02d}';sid=source+':'+pid;plan=plans.get(a,{})
        intents=[dict(intent=e['request']['intent'],requested_rows=len(e['request']['actions'])) for e in events if e['tool']=='execute_chunk' and a<=e['request']['observation_id']<b]
        cue=plan.get('current_scene',bank['episodes'][0]['instruction'])+'\nRecorded episode outcome: '+label+'; this is not a verified cause or phase-local outcome.'
        action='; '.join(x['intent'] for x in intents)
        phase=dict(id=pid,start_frame=start,end_frame=end,title=f'{task} recorded plan {i}: {label}',cue=cue,operation=action,feedback=json.dumps(feedback,ensure_ascii=False),observed_feedback=feedback,before=public(before),after=public(after),action_intents=intents,model_interpretation=dict(plan=plan,causal_status='Model hypothesis, not independently verified cause'))
        phase_map[sid]=dict(control_row_interval=[start,end])
        for side,n,row in [('before',a,before),('after',b,after)]:
            ref=sid+':'+side;path=run/'evidence'/f'{n:06d}.png';sha=digest(path)
            records[ref]=dict(kind='public_observation',phase=sid,observation=public(row),image_sha256=sha)
            images.setdefault(sha,dict(path=path,refs=[]))['refs'].append(ref)
            frames[row['native_env_steps']]=dict(frame=row['native_env_steps'],time_s=row['native_env_steps']/50,image=os.path.relpath(path,output.parent),image_sha256=sha)
        records[sid+':intent']=dict(kind='model_interpretation_not_verified',phase=sid,cue=cue,action_intents=intents,plan=phase['model_interpretation'])
        phases.append(phase)
    if not phases:raise ValueError('No complete public action interval')
    records['episode_outcome']=dict(kind='coarse_final_outcome',value=feedback)
    if (run/'tool-errors.jsonl').exists():
        for i,line in enumerate((run/'tool-errors.jsonl').read_text().splitlines(),1):records[f'tool_error_{i}']=dict(kind='public_tool_rejection',**json.loads(line))
    content=[dict(type='input_text',text=json.dumps(dict(task=task,decision_origin='external_model',phases=phase_map,evidence=records),ensure_ascii=False))]
    from PIL import Image
    image_transport=[]
    for item in images.values():
        # Keep source PNGs immutable and every evidence frame; compress only the wire copy.
        buf=io.BytesIO()
        with Image.open(item['path']) as im:
            size=im.size;im.convert('RGB').save(buf,format='JPEG',quality=95,subsampling=0)
        encoded=buf.getvalue()
        image_transport.append(dict(source_sha256=digest(item['path']),transmitted_sha256=hashlib.sha256(encoded).hexdigest(),source_bytes=item['path'].stat().st_size,transmitted_bytes=len(encoded),width=size[0],height=size[1],mime='image/jpeg',quality=95,subsampling=0,evidence_refs=item['refs']))
        content.extend([dict(type='input_text',text='HISTORICAL IMAGE evidence_refs='+json.dumps(item['refs'])),dict(type='input_image',image_url='data:image/jpeg;base64,'+base64.b64encode(encoded).decode())])
    audit_dir=run/'reflection';audit_dir.mkdir(exist_ok=True)
    # Never overwrite the failed API attempt when recovering a sealed episode.
    if (audit_dir/'request.json').exists() and not (audit_dir/'parsed.json').exists():
        root=audit_dir;number=1
        while (root/f'recovery-{number:03d}').exists():
            candidate=root/f'recovery-{number:03d}'
            if (candidate/'parsed.json').exists():break
            number+=1
        audit_dir=root/f'recovery-{number:03d}';audit_dir.mkdir(exist_ok=True)
    write(audit_dir/'image-transport.json',dict(encoding='jpeg95_full_resolution',images=image_transport))
    write(audit_dir/'evidence.json',dict(records=records,phases=phase_map,parent_bank_sha256=digest(parent_bank)))
    if (audit_dir/'parsed.json').exists():value=read(audit_dir/'parsed.json')
    else:
        value=request(dict(model='gpt-6-astra',reasoning={'effort':'high'},instructions=PROMPT,input=[dict(role='user',content=content)],max_output_tokens=8000,stream=False),audit_dir)
        write(audit_dir/'parsed.json',value)
    lessons=validate(value,records,phase_map)
    for phase in phases:
        sid=source+':'+phase['id'];phase['lessons']=[l for l in lessons if not l['phase_sources'] or sid in l['phase_sources']]
        phase['feedback']=json.dumps(dict(recorded_feedback=feedback,model_generated_lessons=phase['lessons']),ensure_ascii=False)
    # No duplication of expert assets: revisions keep references to immutable evidence files.
    for ep in bank['episodes']:
        for f in ep['frames']:f['image']=os.path.relpath((parent_bank.parent/f['image']).resolve(),output.parent)
    episode=dict(id=source,task=task,instruction=bank['episodes'][0]['instruction'],origin='autonomous_model_online_evaluation',verification_label=label,source_outcome=dict(success=result['native_success'],status=status),current_benchmark_validated=True,source_hashes=[digest(run/'result.json')],manifest_sha256=digest(run/'mcp-calls.jsonl'),source_manifest=str(run/'run.json'),frequency_hz=50,frame_count=result['control_steps']+1,frames=[frames[i] for i in sorted(frames)],phases=phases,observations=[])
    bank['episodes'].append(episode);bank['parent_sha256']=digest(parent_bank)
    write(output,bank);write(output.with_suffix('.committed.json'),dict(bank_sha256=digest(output),parent_sha256=digest(parent_bank),added_run=str(run),success_update_policy='after_each_sealed_round'))
    write(run/'online-update.json',dict(state='COMMITTED',result_sha256=digest(run/'result.json'),parent_sha256=digest(parent_bank),next_memory=str(output),next_memory_sha256=digest(output),reflection_audit=str(audit_dir)))
    return output
