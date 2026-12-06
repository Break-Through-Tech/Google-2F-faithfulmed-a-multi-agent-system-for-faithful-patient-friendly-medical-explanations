"""Explicitly scripted walkthrough, limited to the existing chest-pain example."""

import json
import re

from .config import ROOT

EXAMPLE = json.loads((ROOT / 'baseline/examples/synthetic_chest_pain.json').read_text(encoding='utf-8'))
SOURCE = EXAMPLE['clinical_text']
QUOTES = [
    sentence
    for line in SOURCE.splitlines()
    if line and not line.endswith(':')
    for sentence in re.split(r'(?<=\.) +', line)
]
ATOMS = [
    {'text': quote, 'type': kind, 'assertion': assertion, 'source_quote': quote}
    for quote, kind, assertion in zip(QUOTES,
        ['symptom', 'lab_value', 'procedure', 'lab_value', 'diagnosis', 'instruction', 'medication'],
        ['affirmed', 'negated', 'pending', 'uncertain', 'affirmed', 'affirmed', 'conditional'])
]
CONTEXT = [{
    'id': '69992f9cf5637668868cfecc553327eeaba51f5e5b6baddaf97d764bf2b81880',
    'text': 'Having a pain in your chest can be scary. It does not always mean that you are having a heart attack . There can be many other causes, including: Other heart problems, such as angina Panic attacks Digestive problems, such as heartburn or esophagus disorders Sore muscles Lung diseases, such as pneumonia , pleurisy , or pulmonary embolism Costochondritis - an inflammation of joints in your chest Some of these problems can be serious. Get immediate medical care if you have chest pain that does not go away, crushing pain or pressure in the chest, or chest pain along with nausea, sweating, dizziness or shortness of breath. Treatment depends on the cause of the pain.',
    'metadata': {'source_url': 'https://medlineplus.gov/chestpain.html', 'title': 'Chest Pain'},
    'distance': None,
}]
DRAFT = """### Your visit summary

#### Why you came in
- You went to the hospital for an evaluation of your chest pain.

#### What your tests showed
- **Troponin blood tests:** Your care team checked your troponin levels with repeated blood tests, which did not show signs of a heart attack.
- **Nuclear stress test:** Your test is complete, and its result is still pending.
- **Liver tests:** Your liver enzyme levels were higher than normal, and the cause of this increase remains uncertain.

#### Other findings
- The report also notes that you have acid reflux.

#### Medicines and follow-up
- **Discharge medicines:** The medicines prescribed when you leave the hospital will depend on the result of your nuclear stress test.
- **Follow-up visits:** You will see a cardiologist, or heart specialist, in two weeks and your primary care doctor in two to four weeks.
"""
BAD_CLAIM = 'You have pneumonia.'
REPAIR_DRAFT = (
    'The patient presented to the hospital with chest pain, and serial troponin testing '
    'did not show evidence of a heart attack. A nuclear stress test was performed and '
    'the result remains pending. Liver enzyme levels were elevated for an uncertain reason. '
    'The patient also has acid reflux. Follow-up is planned with a cardiologist in two weeks '
    'and with a primary care physician in two to four weeks. Medication decisions at '
    'discharge will depend on the nuclear stress test result.'
)


def scripted_readability_rewrite():
    """Return the prepared plain-language version of the repaired chest-pain draft."""
    return DRAFT


def fixture_verdict(draft):
    # This checks ONLY the deliberate demonstration claim, not arbitrary medicine.
    issues = []
    if BAD_CLAIM in draft:
        issues.append({'category': 'unsupported', 'claim': BAD_CLAIM,
                       'reason': 'Pneumonia is listed as a possible general cause in MedlinePlus, but is not diagnosed in this note.',
                       'source_quote': QUOTES[0], 'replacement': ''})
    return {'issues': issues, 'supported_examples': [QUOTES[1]],
            'scope': 'Scripted fixture check only; not a clinical verifier.'}
