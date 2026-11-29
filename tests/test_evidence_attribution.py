from unittest.mock import Mock

import pytest

from faithfulmed_demo.evidence_attribution import SentenceLink, SentenceLinks, attribute_explanation


def state():
    return {'run_status':'complete','mode':'live','source_report':'The result is pending.',
            'final_answer':'The result is pending.','retrieved_context':[]}


def test_exact_source_is_restored_from_supplied_id_and_original_is_untouched():
    original=state()
    fake=Mock(return_value=SentenceLinks(items=[SentenceLink(sentence_id='S001',status='linked',
        evidence_ids=['R001'],reason='Exact source.')]))
    result=attribute_explanation(original,generate=fake)
    assert result['items'][0]['evidence'][0]['text']=='The result is pending.'
    assert original==state()


@pytest.mark.parametrize('items',[
    [],[SentenceLink(sentence_id='S001',status='linked',evidence_ids=['invented'],reason='x')],
    [SentenceLink(sentence_id='S001',status='unlinked',evidence_ids=['R001'],reason='x')],
    [SentenceLink(sentence_id='S001',status='linked',evidence_ids=[],reason='x')],
])
def test_unknown_or_incomplete_associations_are_rejected(items):
    with pytest.raises(ValueError):
        attribute_explanation(state(),generate=Mock(return_value=SentenceLinks(items=items)))


def test_unmatched_sentence_stays_explicitly_unlinked():
    item=SentenceLink(sentence_id='S001',status='unlinked',evidence_ids=[],reason='No complete support.')
    assert attribute_explanation(state(),generate=Mock(return_value=SentenceLinks(items=[item])))['items'][0]['status']=='unlinked'


def test_draft_never_gets_source_associations_as_if_final():
    with pytest.raises(ValueError):attribute_explanation({**state(),'run_status':'needs_review'},generate=Mock())
