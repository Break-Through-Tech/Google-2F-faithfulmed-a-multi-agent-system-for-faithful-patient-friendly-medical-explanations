import asyncio
from unittest.mock import patch

from faithfulmed_demo import fixtures
from faithfulmed_demo.translation import TranslationResult
from faithfulmed_ui.app import build_ui
from faithfulmed_ui.pipeline import Snapshot, LIVE, OFFLINE


def callback(app,name):
    return next(f for f in app.fns.values() if f.fn and getattr(f.fn,'__name__','')==name)


def test_run_callback_updates_exactly_its_bound_outputs_and_resets_extras():
    app=build_ui();f=callback(app,'run_report')
    async def stream(*_):
        yield Snapshot(state={'source_report':'source','run_status':'complete','final_answer':'answer',
                             'mode':'live'},finished=True)
    async def collect():return [x async for x in f.fn('source',LIVE)]
    with patch('faithfulmed_ui.app.stream_run',stream):
        values=asyncio.run(collect())
    assert all(len(v)==len(f.outputs) for v in values)
    assert values[-1][-3]==''  # New report clears prior translated text.
    reset=callback(app,'report_edited')
    assert len(reset.fn('changed report'))==len(reset.outputs)


def test_translation_ui_locks_controls_and_returns_only_checked_text():
    app=build_ui();f=callback(app,'translate_current')
    state={'source_report':'source'}
    result=TranslationResult(language='Spanish',source_sha256='x',status='automated_checks_passed',text='Resultado.')
    async def collect():return [v async for v in f.fn(state,'Spanish','source')]
    with patch('faithfulmed_ui.app.translate_explanation',return_value=result):
        values=asyncio.run(collect())
    assert all(len(v)==len(f.outputs) for v in values)
    assert values[0][1]=='' and all(x['interactive'] is False for x in values[0][2:])
    assert values[-1][1]=='Resultado.'
    assert 'Machine-generated' in values[-1][0]


def test_changed_source_never_calls_translation_provider():
    app = build_ui()
    f = callback(app, 'translate_current')
    async def collect():
        return [v async for v in f.fn({'source_report': 'original'}, 'Spanish', 'edited')]
    with patch('faithfulmed_ui.app.translate_explanation') as translate:
        values = asyncio.run(collect())
    translate.assert_not_called()
    assert values[-1][1] == ''
    assert 'unavailable or needs review' in values[-1][0]


def test_translation_held_for_review_is_not_displayed():
    app = build_ui()
    f = callback(app, 'translate_current')
    result = TranslationResult(language='Spanish', source_sha256='x',
                               status='needs_review', text='Uncleared candidate')
    async def collect():
        return [v async for v in f.fn({'source_report': 'source'}, 'Spanish', 'source')]
    with patch('faithfulmed_ui.app.translate_explanation', return_value=result):
        values = asyncio.run(collect())
    assert values[-1][1] == ''
    assert 'needs review' in values[-1][0]


def test_translation_provider_error_does_not_expose_private_message():
    app = build_ui()
    f = callback(app, 'translate_current')
    async def collect():
        return [v async for v in f.fn({'source_report': 'source'}, 'Spanish', 'source')]
    with patch('faithfulmed_ui.app.translate_explanation',
               side_effect=RuntimeError('private provider payload and credentials')):
        values = asyncio.run(collect())
    assert values[-1][1] == ''
    assert 'private provider payload' not in values[-1][0]
    assert 'service failed' in values[-1][0]
    assert all(update['interactive'] for update in values[-1][2:])
