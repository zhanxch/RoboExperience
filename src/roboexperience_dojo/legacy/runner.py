"""Original full40 MCP/model loop. All physical execution stays in its worker."""
import asyncio
from pathlib import Path
from .bank import LegacyBank
from .tools import Session,create_server
from .model_loop import run_model
from .task_advice import task_advice
from ..io import write


def run_remote_episode(backend,bank,output,max_calls=250):
    output=Path(output);task=backend.task.task_id
    if bank.bank['task']!=task:raise ValueError('Experience task mismatch')
    prompt=Path(__file__).with_name('prompt.txt').read_text().format(task=task,instruction=bank.bank['episodes'][0]['instruction'])
    if task=='H02':prompt+='\nUser constraint: grasp, lift and carry the bowl with one hand only; do not support or carry it with both hands.\n'
    advice=task_advice(task)
    if advice:prompt+='\n'+advice['prompt']+'\n'
    (output/'prompt.txt').write_text(prompt)
    session=Session(LegacyBank(bank),backend,output);server=create_server(session)
    async def run():
        write(output/'tools.json',[t.model_dump(mode='json') for t in await server.list_tools()])
        return await run_model(session,server,output,None,600,max_calls,prompt)
    reason='system_error';invalid=True
    try:
        state=asyncio.run(run())
        reason={'MODEL_CALL_BUDGET_EXHAUSTED':'model_budget','STOPPED':'interrupted','TERMINATED':'native_terminal','API_UNSCORED':'api_error'}.get(state,'system_error')
        if state=='TERMINATED' and backend.state()['remaining_native_steps']<=0:reason='control_step_limit'
        invalid=state not in ('TERMINATED','MODEL_CALL_BUDGET_EXHAUSTED')
    except KeyboardInterrupt:reason='interrupted';raise
    except BaseException as exc:
        import traceback
        write(output/'error.json',dict(type=type(exc).__name__,uncertain_execution=backend.uncertain,traceback=traceback.format_exc()))
        raise
    finally:backend.finish(reason,invalid=invalid)
    return reason
