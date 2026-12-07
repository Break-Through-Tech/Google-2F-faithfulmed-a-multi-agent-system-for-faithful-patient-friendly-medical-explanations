from copy import deepcopy
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from pydantic import ValidationError

from faithfulmed_demo.fixtures import DRAFT, SOURCE
from faithfulmed_demo.translation import (LANGUAGES, TranslationPayload, TranslationReview, integrity_issues,
    generate_json, source_hash, translate_explanation)


def state():
    return {'mode':'live','variant':'full','run_status':'complete',
        'final_answer':'Take metformin 500 mg. The result is pending. https://medlineplus.gov/diabetes.html',
        'atoms':[{'type':'medication','text':'metformin 500 mg','source_quote':'metformin 500 mg'}]}


def generate(text, *, equivalent=True, code='es'):
    return Mock(side_effect=[TranslationPayload(language_code=code,text=text),
                            TranslationReview(equivalent=equivalent,issues=[] if equivalent else ['Uncertainty lost.'])])


SPANISH='Tome metformin 500 mg. El resultado está pendiente. https://medlineplus.gov/diabetes.html'


def test_checked_translation_keeps_original_and_bound_hash():
    original=state();before=deepcopy(original);fake=generate(SPANISH)
    result=translate_explanation(original,'Spanish',generate=fake)
    assert result.status=='automated_checks_passed'
    assert result.source_sha256==source_hash(original['final_answer'])
    assert original==before
    assert fake.call_count==2
    assert 'Machine-generated' in result.notice


@pytest.mark.parametrize('text',[
    SPANISH.replace('500','5000'), SPANISH.replace('500',''),
    SPANISH.replace('metformin','aspirin'), SPANISH.replace('mg','mcg'), SPANISH.replace('diabetes.html','other.html'),
    SPANISH+' 500', SPANISH+' https://example.org/new',
])
def test_integrity_failure_hides_candidate_without_semantic_call(text):
    fake=generate(text);result=translate_explanation(state(),'Spanish',generate=fake)
    assert result.status=='needs_review' and result.text==''
    assert fake.call_count==1


def test_meaning_failure_hides_even_number_preserving_candidate():
    fake=generate(SPANISH,equivalent=False)
    result=translate_explanation(state(),'Spanish',generate=fake)
    assert result.status=='needs_review' and result.text==''


@pytest.mark.parametrize('changes',[{'run_status':'needs_review'},{'final_answer':''},
    {'mode':'offline-scripted'},{'variant':'no_verifier_refiner'},{'faithfulness_recheck_required':True},
    {'final_verdict':{'issues':[{'category':'omission'}]}}])
def test_ineligible_outputs_cannot_translate(changes):
    fake=Mock()
    with pytest.raises(ValueError):translate_explanation({**state(),**changes},'Spanish',generate=fake)
    fake.assert_not_called()


@pytest.mark.parametrize('language', LANGUAGES)
def test_scripted_translation_uses_prepared_text_without_a_model(language):
    completed = {**state(), 'mode': 'offline-scripted', 'source_report': SOURCE,
                 'final_answer': DRAFT, 'atoms': []}
    fake = Mock()
    result = translate_explanation(completed, language, generate=fake)
    assert result.status == 'scripted'
    assert result.source_sha256 == source_hash(DRAFT)
    assert result.text.startswith('### ') and result.text != DRAFT
    assert 'Prepared translation' in result.notice
    fake.assert_not_called()


@pytest.mark.parametrize('changes', [
    {'final_answer': DRAFT + ' Extra text.'},
    {'source_report': 'A different report.'},
    {'run_status': 'needs_review'},
])
def test_scripted_translation_requires_the_released_fixture(changes):
    completed = {**state(), 'mode': 'offline-scripted', 'source_report': SOURCE,
                 'final_answer': DRAFT, **changes}
    fake = Mock()
    with pytest.raises(ValueError):
        translate_explanation(completed, 'Spanish', generate=fake)
    fake.assert_not_called()


def test_no_automatic_retry_or_fallback_on_provider_error():
    fake=Mock(side_effect=RuntimeError('provider error'))
    with pytest.raises(RuntimeError):translate_explanation(state(),'Spanish',generate=fake)
    assert fake.call_count==1


def test_wrong_language_is_held_and_bad_language_rejected():
    assert translate_explanation(state(),'Spanish',generate=generate(SPANISH,code='fr')).text==''
    with pytest.raises(ValueError):translate_explanation(state(),'unknown',generate=Mock())


def test_repeated_numbers_are_not_reduced_to_set():
    assert integrity_issues('500 mg then 500 mg','500 mg',[])


def test_signed_numbers_are_preserved():
    assert integrity_issues('The change was -5.', 'The change was 5.', [])


@pytest.mark.parametrize('schema,payload', [
    (TranslationPayload, '{"language_code":"es","text":"Resultado pendiente."}'),
    (TranslationReview, '{"equivalent":true,"issues":[]}'),
])
def test_gemini_uses_raw_json_schema_and_preserves_extra_field_rejection(schema, payload):
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text=payload, candidates=[SimpleNamespace(finish_reason='STOP')])
    with patch('faithfulmed_demo.translation.model_client', return_value=nullcontext(client)):
        result = generate_json({}, schema, 'Test schema handling.', 'gemini-test')
    assert isinstance(result, schema)
    config = client.models.generate_content.call_args.kwargs['config']
    assert config.response_schema is None
    assert config.response_json_schema == schema.model_json_schema()
    assert config.response_json_schema['additionalProperties'] is False

    # The wire-format fix must not turn off strict validation of returned JSON.
    client.models.generate_content.return_value.text = payload[:-1] + ',"unexpected":true}'
    with patch('faithfulmed_demo.translation.model_client', return_value=nullcontext(client)):
        with pytest.raises(ValidationError):
            generate_json({}, schema, 'Test schema handling.', 'gemini-test')


def test_litellm_keeps_its_existing_pydantic_schema_route():
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text='{"equivalent":true,"issues":[]}',
        candidates=[SimpleNamespace(finish_reason='STOP')])
    with patch('faithfulmed_demo.translation.model_client', return_value=nullcontext(client)):
        generate_json({}, TranslationReview, 'Test schema handling.', 'litellm:test/model')
    config = client.models.generate_content.call_args.kwargs['config']
    assert config.response_schema is TranslationReview
    assert config.response_json_schema is None
