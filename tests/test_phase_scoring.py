from itertools import product
from pathlib import Path
import json
import pytest
from roboexperience_dojo.vendor.phase_completion.g1_task_scoring import TaskScorer,load_rubric
from roboexperience_dojo.vendor.phase_completion.g1_phase_completion import VERSION
from roboexperience_dojo.io import digest

@pytest.mark.parametrize('task',[f'{f}{i:02}' for f in 'HORI' for i in range(1,11)])
def test_every_phase_pattern_uses_full_budgets(task):
    task_spec=next(t for t in load_rubric()['tasks'] if t['id']==task)
    for flags in product([False,True],repeat=len(task_spec['phases'])):
        sc=TaskScorer(task,mode='autonomous');sc.start(0.)
        sc.update(dict(sim_time=1.,phases={p['id']:{'complete':v,'evidence':{'synthetic':True}} for p,v in zip(sc.task['phases'],flags)},
                       terminal=all(flags),constraints_ok=True))
        snap=sc.finish()
        expected=sum(p['max'] for p,v in zip(sc.task['phases'],flags) if v)
        assert snap['official_score']==pytest.approx(expected)
        assert snap['scoring_version']==VERSION
        assert snap['scoring_policy']['quality_affects_score'] is False
        assert snap['scoring_policy']['event_deductions'] is False


def test_quality_and_regrasp_cannot_change_phase_points():
    sc=TaskScorer('H01',mode='autonomous');sc.start(0.)
    sc.update(dict(sim_time=1.,phases={p['id']:{'complete':True} for p in sc.task['phases']},terminal=True,constraints_ok=True,
        recoverable_events=[dict(event_id='test:regrasp:1',code='regrasp',message='synthetic')]))
    for p in sc.task['phases']:sc.set_quality(p['id'],0.,0.,reviewer='synthetic')
    snap=sc.finish()
    assert snap['official_score']==pytest.approx(100.)
    assert snap['recoverable_penalty']['total_deduction']==0


def test_unknown_and_invalid_are_not_zero():
    for invalid in [False,True]:
        sc=TaskScorer('H01',mode='autonomous');sc.start(0.)
        sc.update({'sim_time':1.,'terminal':False,'constraints_ok':True})
        assert sc.finish(invalid=invalid)['official_score'] is None


def test_packaged_phase_source_identity():
    from roboexperience_dojo.vendor import phase_completion
    root=Path(phase_completion.__file__).parent
    lock=json.loads((root/'source-lock.json').read_text())
    for row in lock['files']:assert digest(root/row['path'])==row['installed_sha256']
    rubric=next(r for r in lock['files'] if 'rubric_' in r['path'])
    assert rubric['source_sha256']=='75663c503332795a8f341b0c9b6d155e417487d51aa34a8094dfe81b551def84'
    assert lock['source_commit']=='4d7db803300a363a7b41a896f8059eabc217635f'
