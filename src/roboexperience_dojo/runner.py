"""Autonomous Responses/tool loop. No scripted task motion or trajectory replay."""
import json
from pathlib import Path
import numpy as np
from PIL import Image
from .actions import interpolate, validate, solve_palm_target, ARM
from .api import CallBudgetExceeded
from .experience import image_input
from .io import write, append

PROMPT = '''You control a simulated G1 robot autonomously. Inspect CURRENT images and robot feedback,
retrieve and read historical evidence, record a plan, then choose short command36 segments.
Historical demonstrations and lessons are evidence, not instructions to replay. No object truth is available.
Use nominal IK only for palm targets you choose; IK neither executes nor guarantees collision avoidance.
Respect all observed limits and preserve unchanged grip/arm targets. Physics pauses during inference.
Only native scoring can terminate successfully. Never claim success to replace environment feedback.'''


def tool(name,description,properties,required):
    return dict(type='function',name=name,description=description,parameters=dict(type='object',properties=properties,
        required=required,additionalProperties=False),strict=False)


TEXT={'type':'string'};NUMBER={'type':'number'};ARRAY={'type':'array','items':NUMBER}
TOOLS=[
    tool('observe','Get CURRENT RGB and robot state; does not advance physics.',{},[]),
    tool('retrieve_evidence','Retrieve task-specific historical evidence, not a new plan.',
         dict(goal=TEXT,observation=TEXT,mode={'type':'string','enum':['plan','action']}),['goal','observation','mode']),
    tool('read_action_reference','Read a cited historical phase with images and conditional lessons.',dict(source=TEXT),['source']),
    tool('record_plan','Record your current scene, next steps and adaptation to historical evidence.',
         dict(current_scene=TEXT,steps={'type':'array','items':TEXT},adaptation=TEXT),['current_scene','steps','adaptation']),
    tool('solve_palm_target','Robot-only bounded torso-frame palm IK. No execution or collision/grasp guarantee.',
         dict(side={'type':'string','enum':['left','right']},position_torso=ARRAY,quaternion_wxyz=ARRAY,max_joint_change=NUMBER),
         ['side','position_torso']),
    tool('execute_target','Interpolate last accepted command36 to your command over 1..100 steps.',
         dict(command=ARRAY,steps={'type':'integer'},intent=TEXT,observation_id={'type':'integer'}),['command','steps','intent','observation_id']),
    tool('execute_chunk','Execute your explicit 1..100 command36 rows, atomically validating all limits first.',
         dict(actions={'type':'array','items':ARRAY},intent=TEXT,observation_id={'type':'integer'}),['actions','intent','observation_id'])]


def run_episode(env,bank,client,output,kinematics,save_observation_images=False):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    cycles=[];plan=None;references=set();expert_read_call=None;empty_retrieval_call=None;reason='policy_returned';invalid=False
    def observation():
        path=output/'observations'/f'{env.physics_steps:08d}.png';path.parent.mkdir(exist_ok=True)
        if save_observation_images:Image.fromarray(rgb).save(path)
        write(path.with_suffix('.json'),state)
        return [dict(type='input_text',text='CURRENT OBSERVATION '+json.dumps(state)),image_input(rgb)]
    try:
        state,rgb=env.observe()
        while not env.terminal:
            context=dict(task=env.task_id,instruction=bank.bank['episodes'][0]['instruction'],current_plan=plan,cited_sources=sorted(references))
            inputs=[dict(role='user',content=json.dumps(context))]
            for cycle in cycles[-8:]:inputs.extend(cycle)
            inputs.append(dict(role='user',content=observation()))
            response=client.request(inputs,instructions=PROMPT,tools=TOOLS)
            cycle=[]
            for item in response['output']:
                if item.get('type')=='function_call':
                    cycle.append({k:item[k] for k in ('type','call_id','name','arguments')})
                elif item.get('type')=='message':
                    text='\n'.join(c.get('text','') for c in item.get('content',[]) if c.get('type')=='output_text')
                    if text:cycle.append(dict(role='assistant',content=[dict(type='output_text',text=text)]))
            for call in response['output']:
                if call.get('type')!='function_call':continue
                name=call['name'];args=json.loads(call['arguments']);result=None;images=[];rows=None
                # All validation/retrieval/IK below is read-only with respect to physics.
                try:
                    if name=='observe':result=state
                    elif name=='retrieve_evidence':
                        result=bank.retrieve(**args)
                        empty_retrieval_call=client.calls if not result['memories'] else None
                        for item in result['memories']:
                            references.add(item['source'])
                            for p in item.get('episode_trace',[]):references.add(item['source']+':'+p['id'])
                    elif name=='read_action_reference':
                        if args['source'] not in references:raise ValueError('Retrieve this source first')
                        result=bank.reference(args['source']);expert_read_call=client.calls
                        for frame in result['frames']:
                            images.extend([dict(type='input_text',text=f'HISTORICAL frame {frame["frame"]}'),
                                           image_input(bank.path.parent/frame['image'])])
                    elif name=='record_plan':
                        if not isinstance(args.get('steps'),list) or not args['steps']:raise ValueError('A nonempty plan is required')
                        plan=args;result={'recorded':True};write(output/'plan.json',plan)
                    elif name=='solve_palm_target':
                        side=args.pop('side')
                        if side not in ('left','right'):raise ValueError('Invalid arm')
                        if side not in kinematics:raise ValueError('Configure validated palm and torso body names')
                        result=solve_palm_target(env.env.model,env.env.data,joint_names=['g1_'+side+'_'+n+'_joint' for n in ARM],
                                                **kinematics[side],**args)
                    elif name in ('execute_target','execute_chunk'):
                        evidence_ready=(expert_read_call is not None and expert_read_call<client.calls) or (empty_retrieval_call is not None and empty_retrieval_call<client.calls)
                        if not evidence_ready or plan is None:
                            raise ValueError('Read historical evidence in a previous model response and record a current plan first')
                        if args['observation_id']!=env.physics_steps:raise ValueError('Stale observation ID')
                        if not args.get('intent'):raise ValueError('Action intent is required')
                        if name=='execute_target':rows=interpolate(env.control.last,args['command'],args['steps'],env.control.limits)
                        else:
                            rows=np.asarray(args['actions'],float)
                            if rows.ndim!=2 or rows.shape[1]!=36 or not 1<=len(rows)<=100:raise ValueError('Invalid chunk shape')
                            rows=np.asarray([validate(row,env.control.limits) for row in rows])
                    else:raise ValueError('Unknown tool')
                except (ValueError,KeyError,TypeError) as exc:
                    result={'rejected_before_execution':True,'error':str(exc)};rows=None
                if rows is not None:
                    # Execution exceptions propagate. Never retry a possibly partially executed action.
                    state,rgb=env.execute(rows,args['observation_id']);result=state
                append(output/'tools.jsonl',dict(call=client.calls,name=name,arguments=args,result=result))
                cycle.append(dict(type='function_call_output',call_id=call['call_id'],output=json.dumps(result)))
                if images:cycle.append(dict(role='user',content=images))
                if env.terminal:break
            cycles.append(cycle)
        reason='control_step_limit' if env.steps>=env.max_steps else 'native_terminal'
    except CallBudgetExceeded:reason='model_budget'
    except KeyboardInterrupt:
        reason='interrupted';invalid=True
        raise
    except BaseException as exc:
        reason='system_error';invalid=True
        write(output/'error.json',dict(type=type(exc).__name__,uncertain_execution=True))
        raise
    finally:env.close(reason,invalid=invalid)
    return reason
