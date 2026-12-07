import asyncio
import json
from unittest.mock import patch
import pytest
from faithfulmed_demo import fixtures
from faithfulmed_demo.execution_trace import interrupt
from faithfulmed_ui.pipeline import stream_run, OFFLINE, REPAIR
from faithfulmed_ui.presentation import answer_markdown, engineering_html

async def collect(mode=OFFLINE, report=fixtures.SOURCE):
    return [v async for v in stream_run(report, mode)]

def test_scripted_run_has_real_local_calls_but_no_claimed_model_calls():
    views=asyncio.run(collect());rows=views[-1].state['execution_trace']
    assert len([r for r in rows if r['kind']=='stage'])==7
    assert all(r['status']=='completed' for r in rows if r['kind']=='stage')
    assert not any(r['kind']=='model' and r['status']=='completed' for r in rows)
    assert any(r['name']=='validate_source_quotes' and r['status']=='completed' for r in rows)
    assert any(r['name']=='apply_verified_edits' and r['status']=='skipped' for r in rows)
    assert any(r['kind']=='local' and r['status']=='running' for v in views for r in v.state.get('execution_trace',[]))
    assert all(isinstance(r['duration_ms'],(int,float)) and r['duration_ms']>=0 for r in rows)

def test_scripted_repair_shows_one_edit_and_one_readability_rewrite():
    with patch('faithfulmed_demo.agent.apply_verified_edits',wraps=__import__('faithfulmed_demo.agent',fromlist=['apply_verified_edits']).apply_verified_edits) as edit:
        views = asyncio.run(collect(REPAIR, 'A different report.'))
    state = views[-1].state
    rows = state['execution_trace']
    assert edit.call_count==1
    assert state['source_report'] == fixtures.SOURCE
    assert state['run_status'] == 'complete'
    assert [issue['claim'] for issue in state['verdict']['issues']] == [fixtures.BAD_CLAIM]
    loop_calls = [(row['name'], row['kind']) for row in rows
                  if ' / round ' in row['name'] or row['name'].startswith('Verifier recheck')]
    assert loop_calls == [
        ('apply_verified_edits / round 1', 'local'),
        ('Verifier recheck / repair 1', 'scripted'),
        ('Readability rewrite / round 1', 'scripted'),
        ('Verifier recheck / wording 1', 'scripted'),
        ('run_readability / round 1', 'local'),
    ]
    assert not any(row['kind'] == 'model' and row['status'] == 'completed' for row in rows)
    calls = {row['name']: row for row in rows}
    expected_replays = {
        'ClinicalExtractor / Gemini': ({'report': fixtures.SOURCE, 'model': state['model']}, state['atoms']),
        'gemini_chroma.search': ({'query': state['retrieval_query']}, fixtures.CONTEXT),
        'run_simplifier / Gemini': ({
            'fact_count': len(state['atoms']), 'passage_count': len(fixtures.CONTEXT), 'model': state['model'],
        }, state['draft']),
    }
    for name, (inputs, output) in expected_replays.items():
        row = calls[name]
        assert (row['kind'], row['status']) == ('scripted', 'completed')
        assert (row['inputs'], row['output']) == (inputs, output)
    assert any('execution-active' in engineering_html(view.state) for view in views if not view.finished)
    assert 'Scripted replay' in engineering_html(state)
    assert len(state['refinement_history']) == len(state['readability_history']) == 1
    assert state['refinement_history'][0]['verdict']['issues'] == []
    rewrite = state['readability_history'][0]
    assert rewrite['accepted'] and rewrite['verdict']['issues'] == []
    assert rewrite['before_score']['flesch_kincaid_grade'] > 8
    assert 6 <= rewrite['after_score']['flesch_kincaid_grade'] <= 7
    assert state['final_answer'] == rewrite['candidate']
    assert fixtures.BAD_CLAIM not in state['final_answer']
    assert '### Your visit summary' in answer_markdown(views[-1])
    assert '#### Medicines and follow-up' in answer_markdown(views[-1])
    assert len(state['atoms']) == 7
    assert all(atom['source_quote'] in state['source_report'] for atom in state['atoms'])

def test_failure_is_sanitized_and_downstream_stages_are_skipped():
    with patch('faithfulmed_demo.agent.validate_source_quotes',side_effect=ValueError('API_KEY=do-not-display')):
        views=asyncio.run(collect())
    rows=views[-1].state['execution_trace']
    assert next(r for r in rows if r['name']=='validate_source_quotes')['status']=='failed'
    assert next(r for r in rows if r['kind']=='stage' and r['stage']=='Simplifier')['status']=='skipped'
    assert not any(r['status']=='running' for r in rows)
    assert 'do-not-display' not in json.dumps(rows)
    assert views[-1].state['final_answer']==''

def test_timeline_escapes_report_text_and_marks_truncation():
    html=engineering_html({'execution_trace':[dict(name='<script>x</script>',stage='X',kind='local',status='completed',
        duration_ms=12,inputs={'text':'<img onerror=oops>'},output='safe')]})
    assert '<script>' not in html and '<img ' not in html
    assert '&lt;script&gt;' in html and '&lt;img' in html

def test_interrupted_operations_do_not_remain_running():
    state={'execution_trace':[dict(status='running',started_utc='2026-01-01T00:00:00+00:00')]}
    interrupt(state)
    assert state['execution_trace'][0]['status']=='interrupted'

def test_trace_is_per_run_and_view_tabs_share_one_pipeline():
    async def run_both():return await asyncio.gather(collect(),collect(REPAIR))
    clean,repair=asyncio.run(run_both())
    assert not any('repair 1' in r['name'] for r in clean[-1].state['execution_trace'])
    assert any('repair 1' in r['name'] for r in repair[-1].state['execution_trace'])
    from faithfulmed_ui.app import build_ui
    app=build_ui()
    labels=[c['props'].get('label') for c in app.config['components'] if c['type']=='tabitem']
    assert labels==['User view','Engineering view']
    assert sum(d.get('api_name')=='simplify' for d in app.config['dependencies'])==1
