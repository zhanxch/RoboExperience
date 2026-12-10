"""G1 MCP tool surface, with unmodified upstream record_plan implementation."""
import asyncio
import base64
import json
import time
from pathlib import Path
from typing import Literal

import numpy as np
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from . import planning
from .backend import ActionRejected


def text(value):
    return TextContent(type='text', text=json.dumps(value, ensure_ascii=False, allow_nan=False))


def picture(raw, label, mime='image/png'):
    return [TextContent(type='text',text=label), ImageContent(type='image', mimeType=mime, data=base64.b64encode(raw).decode())]


def interpolate(start, target, steps):
    if type(steps) is not int or not 1 <= steps <= 100:
        raise ValueError('steps must be 1..100 (0.02..2 seconds)')
    a,b=np.asarray(start,dtype=float),np.asarray(target,dtype=float)
    if a.shape != (36,) or b.shape != (36,) or not np.isfinite([a,b]).all():
        raise ValueError('Require finite full command36, preserving unspecified accepted targets')
    rows=a+(b-a)*np.arange(1,steps+1)[:,None]/steps
    rows[:,34]=b[34]  # binary navigation flag, never fractionally interpolated
    return rows.tolist()


class Session:
    def __init__(self, bank, backend, output, no_rag=False):
        self.bank,self.backend,self.output,self.no_rag=bank,backend,Path(output),no_rag
        self.task=backend.task.task_id
        self.retrieved=False
        self.references=set()
        self.plan=None
        self.lock=asyncio.Lock()
        self.last_error=None
        self.evidence_notes={}
        self.expert_read_sources=set()
        self.expert_consumed=False

    def state(self):
        return self.backend.state()

    def audit(self, tool, request, result):
        with (self.output/'mcp-calls.jsonl').open('a') as f:
            f.write(json.dumps(dict(time=time.time(), tool=tool, request=request, result=result),ensure_ascii=False,allow_nan=False)+'\n')

    def observation(self, receipt=None):
        return CallToolResult(content=[text(dict(current_observation=self.state(), execution=receipt,
            interface=self.backend.interface, model_claim_is_not_success=True)),
            *picture(self.backend.image(),f"CURRENT head-left step {self.state()['step']}")])


def create_server(memory):
    server=MCPServer('RoboExperience-Benchmark', instructions='Observe current scene, retrieve historical examples, record your own plan, then execute short G1 chunks. Native scoring only.')
    readonly=ToolAnnotations(readOnlyHint=True,openWorldHint=False)
    planning.register_tools(server,memory,readonly)

    @server.tool(annotations=readonly)
    def observe() -> CallToolResult:
        """Current head-left RGB, state32, accepted command36 and live controller limits. Does not advance physics."""
        return memory.observation()

    @server.tool(annotations=readonly)
    def measure_pixels(pixels: list[list[int]], observation_id: int) -> dict:
        """With --rgbd only: measure 1..8 model-selected CURRENT RGB pixels [u,v] (640x360) as visible surface points in torso coordinates. No object recognition, center, grasp target or hidden pose. Re-observe after movement. Occluded pixels measure the occluder."""
        if observation_id!=memory.state()['step'] or not 1<=len(pixels)<=8:
            raise ToolError('Require current observation_id and 1..8 pixels')
        try:
            if any(len(p)!=2 for p in pixels):raise ValueError('Each pixel is [u,v]')
            result=dict(observation_id=observation_id,measurements=[memory.backend.measure_pixel(*p) for p in pixels])
        except ValueError as exc:raise ToolError(str(exc)) from exc
        memory.audit('measure_pixels',dict(pixels=pixels,observation_id=observation_id),result)
        return result

    @server.tool(annotations=readonly)
    def retrieve_evidence(goal: str, observation: str, mode: Literal['plan','action']='plan', arm: Literal['','left','right','both']='') -> str:
        """Original GraphRetriever over the frozen task-matched evidence plus enabled, explicitly labelled local success/failure experience. Describe the CURRENT scene and phase. Read local phase details with read_development_experience. References are not executable plans."""
        request=dict(task=memory.task,goal=goal,observation=observation,mode=mode,arm=arm,k=3,max_context_chars=11000)
        if memory.no_rag:
            result=dict(model_context=json.dumps(dict(purpose='no_rag_control',memories=[])),diagnostics={})
        else:
            result=memory.bank.retriever.retrieve(request)
        packet=json.loads(result['model_context'])
        for item in packet['memories']:
            if memory.bank.development is not None and not memory.no_rag:
                metadata=memory.bank.development.metadata(item['source'])
                if metadata:
                    item['evidence_status']='Audited local development recording; decision origin and native verification explicitly labelled'
                    item['development']=metadata
                    item.pop('initial_image',None)
                    item.pop('action_reference',None)
            expert_reference=getattr(memory.bank,'expert_reference',None)
            if expert_reference is not None:
                item['expert_numerical_reference']=dict(read_tool='read_action_reference',max_frames=24,
                    available_phase_sources=[p for p in expert_reference.phases
                        if p==item['source'] or p.startswith(item['source']+':')],
                    historical_only=True,not_live_command36=True)
            memory.references.add(item['source'])
            for phase in item.get('episode_trace',[]):
                memory.references.add(item['source']+':'+phase['id'])
        memory.retrieved=True
        result['model_context']=json.dumps(packet,ensure_ascii=False)
        memory.audit('retrieve_evidence',request,result)
        return result['model_context']

    @server.tool(annotations=readonly)
    def read_development_experience(source: str, images: bool=True) -> CallToolResult:
        """Read a retrieved LOCAL phase's real observations, historical images, action intents, lessons and outcome. Source labels distinguish autonomous success/failure, supervisor-assisted success and unscored engineering stops; autonomous success includes a command-origin audit. No full command sequence/playback is exposed. Generate all new targets from CURRENT observations."""
        if memory.no_rag or source not in memory.references or memory.bank.development is None:
            raise ToolError('Retrieve this enabled local development phase first')
        try:packet=memory.bank.development.read(source)
        except ValueError as exc:raise ToolError(str(exc)) from exc
        memory.evidence_notes[source]=dict(origin=packet['origin'],lessons=packet['lessons'],
            observed_feedback=packet['observed_feedback'],historical_only=True)
        memory.evidence_notes=dict(list(memory.evidence_notes.items())[-6:])
        content=[text(packet)]
        if images:
            for label,path in packet['images'].items():
                content+=picture((memory.bank.development.directory/path).read_bytes(),f'HISTORICAL DEVELOPMENT {source} {label}')
        if packet.get('origin','').startswith('historical_expert_') and images:
            memory.expert_read_sources.add(source)
        memory.audit('read_development_experience',dict(source=source,images=images),packet)
        return CallToolResult(content=content)

    @server.tool(annotations=readonly)
    def read_action_reference(source: str, section: Literal['start','end']='start', start_frame: int | None=None, count: int=24, include_actions: bool=False, images: bool=True) -> CallToolResult:
        """Expand a cited historical phase. Optional exact frame/window accesses the available source demo. Returns measured/commanded upper28 by NAME, never synthesized 36-column actions. No binary gripper thresholds on Dex3. Images are HISTORICAL, not live."""
        if memory.no_rag or source not in memory.references:
            raise ToolError('Retrieve and cite this phase first')
        try:
            packet=memory.bank.reference(source,section,start_frame,count,include_actions)
            content=[text(packet)]
            if images:
                for label in ('before','after'):
                    frame=packet[label]['frame']
                    content+=picture(memory.bank.image(frame),f'HISTORICAL {source} {label} frame {frame}','image/jpeg')
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        if images and getattr(memory.bank,'expert_reference',None) is not None:
            memory.expert_read_sources.add(source)
        memory.audit('read_action_reference',dict(source=source,section=section,start_frame=start_frame,count=count,include_actions=include_actions,images=images),packet)
        return CallToolResult(content=content)

    async def perform(rows, intent, observation_id):
        async with memory.lock:
            if getattr(memory.bank,'identity',{}).get('kind')=='expert' and not memory.expert_consumed:
                raise ToolError('Read the retrieved expert with images, then use the next model call to plan new actions from current observation')
            if memory.plan is None:
                raise ToolError('Retrieve evidence and record your current plan first')
            if observation_id != memory.state()['step']:
                raise ToolError('Stale observation_id; observe again before moving')
            if not 1 <= len(rows) <= 100:
                raise ToolError('Chunk must have 1..100 rows, at 50 Hz')
            request=dict(actions=rows,intent=intent,observation_id=observation_id)
            memory.audit('execute_chunk_request',request,{'status':'submitted'})
            try:
                receipt=await asyncio.to_thread(memory.backend.execute,rows)
            except ActionRejected as exc:
                # Backend preflight rejects before submitting any native row.
                # Transport/runtime errors propagate and end infrastructure run.
                memory.audit('execute_chunk_rejected',request,{'error':str(exc)})
                raise ToolError(str(exc)) from exc
            memory.audit('execute_chunk',request,receipt)
            return memory.observation(receipt)

    @server.tool()
    async def execute_chunk(actions: list[list[float]], intent: str, observation_id: int) -> CallToolResult:
        """Execute 1..100 explicit full command36 rows at 50Hz. Atomic limit validation; no clipping or task planner. All joint/waist/height/navigation values must match current interface. Returns current RGB and native termination feedback."""
        return await perform(actions,intent,observation_id)

    @server.tool()
    async def execute_target(command: list[float], steps: int, intent: str, observation_id: int) -> CallToolResult:
        """Explicitly request linear command interpolation from last ACCEPTED command36 to your chosen full command36 over 1..100 ticks. Native controller slew/tracking remains visible in feedback; this does not guarantee measured arrival. Binary flag takes target value immediately. No time stretching. Preserve grip targets when unchanged. This deterministic conversion chooses no task target."""
        try:
            rows=interpolate(memory.state()['control_feedback']['last_accepted_command'],command,steps)
        except (ValueError,KeyError) as exc:
            raise ToolError(str(exc)) from exc
        return await perform(rows,intent,observation_id)

    @server.tool(annotations=readonly)
    def nominal_kinematics(side: Literal['left','right']='right', delta_xyz: list[float] | None=None, rotation_vector: list[float] | None=None) -> dict:
        """Robot-only torso-relative palm FK, or bounded local IK for YOUR <=5cm translation/<=0.3rad rotation. Preserves all other accepted command columns. Does not execute or use hidden object poses; candidate is not collision/contact/dynamic proof."""
        robot=memory.backend.robot
        command=memory.state()['control_feedback']['last_accepted_command']
        result=dict(T_torso_from_palm_command=robot.pose(command,side).tolist(),
                    T_torso_from_palm_measured=robot.pose(memory.state()['state'],side).tolist(),
                    warning='Nominal torso-relative FK from accepted command versus measured upper joints; neither is a world object pose.')
        if delta_xyz is not None:
            try:
                candidate,report=robot.nudge(command,delta_xyz,side,rotation_vector)
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
            result['report']=report
            if report['candidate_allowed_by_local_checks']:result['candidate_command']=candidate.tolist()
        memory.audit('nominal_kinematics',dict(side=side,delta_xyz=delta_xyz,rotation_vector=rotation_vector),result)
        return result

    @server.tool(annotations=readonly)
    def solve_palm_target(side: Literal['left','right'], position_torso: list[float], quaternion_wxyz: list[float] | None=None, max_joint_change: float=.5, orientation: Literal['hold','free']='hold') -> dict:
        """Nominal IK for YOUR torso-frame palm target. Default orientation='hold' preserves the accepted palm attitude unless YOUR wxyz quaternion is supplied; failure does not prove the position unreachable at other attitudes. Explicit orientation='free' solves position only within YOUR joint-change bound and reports the resulting attitude; do not use it when grasp orientation must be preserved. A visible surface is not a palm target: choose offsets yourself. Only selected arm changes; no scene lookup, execution or collision/grasp guarantee."""
        from scipy.spatial.transform import Rotation
        robot=memory.backend.robot
        command=np.asarray(memory.state()['control_feedback']['last_accepted_command'],dtype=float)
        xyz=np.asarray(position_torso,dtype=float)
        if xyz.shape!=(3,) or not np.isfinite(xyz).all() or not 0<max_joint_change<=1.2:
            raise ToolError('Require finite xyz and max_joint_change in (0,1.2] rad')
        if orientation=='free':
            if quaternion_wxyz is not None:raise ToolError('Free orientation cannot also specify a quaternion')
            from .kinematics import bounded_position_ik
            candidate,report,change=bounded_position_ik(robot,command,side,xyz,max_joint_change)
            allowed=bool(report['success'] and change<=max_joint_change+1e-9)
            result=dict(report=report,max_arm_joint_change_rad=change,candidate_allowed_by_local_checks=allowed,
                target_position_torso=xyz.tolist(),warning='Model-requested free-attitude position IK. Inspect achieved attitude before choosing whether to execute. No collision or grasp guarantee.')
            if allowed:result['candidate_command']=candidate.tolist()
            memory.audit('solve_palm_target',dict(side=side,position_torso=position_torso,orientation=orientation,max_joint_change=max_joint_change),result)
            return result
        target=robot.pose(command,side);target[:3,3]=xyz
        if quaternion_wxyz is not None:
            quat=np.asarray(quaternion_wxyz,dtype=float)
            if quat.shape!=(4,) or not np.isfinite(quat).all() or abs(np.linalg.norm(quat)-1)>.01:
                raise ToolError('Require a unit wxyz quaternion')
            target[:3,:3]=Rotation.from_quat(quat[[1,2,3,0]]).as_matrix()
        q=robot.q_from(command);torso=robot.kin.fk(q)['torso_link'];start=21 if side=='right' else 14
        joints=robot.action_names[start:start+7]
        report=robot.kin.ik(q,f'{side}_hand_palm_link',torso@target,joints,max_nfev=200)
        candidate=command.copy();solved=np.asarray(report.pop('qpos'))
        candidate[start:start+7]=[solved[robot.kin.indices[n]] for n in joints]
        change=float(np.max(np.abs(candidate-command)))
        allowed=bool(report['success'] and change<=max_joint_change)
        result=dict(report=report,max_arm_joint_change_rad=change,candidate_allowed_by_local_checks=allowed,
                    target_torso=target.tolist(),warning='Nominal IK only; no collision or grasp guarantee')
        if allowed:result['candidate_command']=candidate.tolist()
        memory.audit('solve_palm_target',dict(side=side,position_torso=position_torso,quaternion_wxyz=quaternion_wxyz,max_joint_change=max_joint_change,orientation=orientation),result)
        return result

    return server
