"""Carlin's ordered ADK scaffold with live roles and explicit offline modes."""

import asyncio
import json
import os

from google.adk.agents import BaseAgent, SequentialAgent
from google.adk.events import Event, EventActions
from google.genai import types

from .config import MODEL, token_counts
from . import execution_trace as execution
from . import fixtures
from .roles.extractor import ClinicalAtoms, create_extractor, validate_source_quotes
from .roles.simplifier import run_simplifier
from .roles.verifier import verify
from .refiner_adapter import apply_verified_edits
from .roles.readability import run_readability, rewrite_for_readability, MAX_REWRITES


def emit(ctx, author, message, **updates):
    return Event(invocation_id=ctx.invocation_id, author=author,
                 content=types.Content(role='model', parts=[types.Part(text=message)]),
                 actions=EventActions(state_delta=updates))


# Pipeline variants for the ablation comparison (issue #34). Each one drops one stage.
VARIANTS = ('full', 'no_readability', 'no_extractor', 'no_retrieval', 'no_verifier_refiner')

# What the skipped Verifier and Refiner report under no_verifier_refiner. No findings means
# nothing can hold the draft for review, which is the point of this ablation.
NOT_RUN_VERDICT = {'issues': [], 'supported_examples': [], 'scope': 'not run (no_verifier_refiner variant)'}


def check_variant(variant):
    if variant not in VARIANTS:
        raise ValueError(f'Unknown pipeline variant {variant!r}. Use one of: {", ".join(VARIANTS)}.')
    return variant


def prepare_for(variant):
    """ADK passes only callback_context, so this wrapper supplies the variant."""
    check_variant(variant)

    def callback(callback_context):
        return prepare(callback_context, variant)
    return callback


def prepare(callback_context, variant='full'):
    message =''.join(part.text or '' for part in callback_context.user_content.parts).strip()
    offline = message in ('/offline', '/offline-error')
    known = offline or message == '/demo'
    if message.startswith('/') and not known:
        return types.Content(parts=[types.Part(text='Use /demo, /offline, /offline-error, or paste a synthetic note.')])
    # The UI and comparison runner supply each report in the current message.
    # Session state may describe a previous report and must never supply new input.
    if not message:
        return types.Content(parts=[types.Part(text='Enter /demo or paste a synthetic note.')])
    source_text = fixtures.SOURCE if known else message
    # Reset all per-note state on EVERY turn; populate source_report reliably.
    for key, value in dict(source_report=source_text,
            atoms=[], retrieved_context=[], draft='', verdict={}, revised_draft='',
            final_answer='', final_verdict={}, readability_score={},
            readability_status='', suggestion=None, refinement_history=[],
            readability_history=[], faithfulness_recheck_required=False,
            repair_blocker='', error='', run_status='running',
            mode='offline-scripted' if offline else 'live', model=MODEL,
            inject_demo_error=message == '/offline-error',
            retrieval_query=fixtures.EXAMPLE['retrieval_query'] if known else source_text,
            stage_modes={}, execution_trace=[], variant=variant).items():
        callback_context.state[key] = value


class DemoStage(BaseAgent):
    async def _run_async_impl(self, ctx):
        if ctx.session.state.get('run_status') == 'failed':
            yield execution.skip(ctx,self.name,self.name,'stage','An earlier stage failed')
            return
        token=execution.start(ctx,self.name,self.name,'stage')
        yield execution.event(ctx)
        try:
            async for event in self.run_stage(ctx):
                yield event
        except Exception as exc:
            execution.fail_open_calls(ctx,self.name,exc)
            yield execution.finish(ctx,token,'failed',error=exc)
            # Never send raw service exceptions (which can contain request details/keys) to the UI.
            code = getattr(exc, 'code', None)
            suffix = f' (service code {code})' if isinstance(code, int) else ''
            message = (f'{self.name} stopped: {type(exc).__name__}{suffix}. '
                       'Check the API key/quota, model access, and Gemini index setup. '
                       'No final answer was produced. Use /offline for the scripted walkthrough.')
            yield emit(ctx, self.name, message, run_status='failed', error=message, final_answer='')
        else:
            yield execution.finish(ctx,token)


class IntakeStage(DemoStage):
    """Carlin's intake step, with the prepared demo command resolved first."""

    async def run_stage(self, ctx):
        source = ctx.session.state['source_report']
        if not source.strip():
            raise ValueError('The source report is empty.')
        yield emit(ctx, self.name, f'Intake saved the source note ({len(source)} characters).')


class ExtractorStage(DemoStage):
    async def run_stage(self, ctx):
        state = ctx.session.state
        offline = state['mode'] == 'offline-scripted'
        mode = 'scripted atoms for fixed example' if offline else 'live Gemini / Vaibhavi Extractor'
        yield emit(ctx, self.name, f'Extractor — {mode}\n\nSource note:\n{state["source_report"]}',
                   stage_modes={'Extractor': mode})
        inputs = {'report': state['source_report'], 'model': state['model']}
        if offline:
            atoms = ClinicalAtoms.model_validate(fixtures.ATOMS)
            async for event in execution.replay(ctx, self.name, 'ClinicalExtractor / Gemini',
                                                inputs=inputs, output=atoms.model_dump()):
                yield event
        else:
            token=execution.start(ctx,self.name,'ClinicalExtractor / Gemini','model',inputs)
            yield execution.event(ctx)
            usage = []
            try:
                async for event in self.sub_agents[0].run_async(ctx):
                    if not event.partial and event.usage_metadata is not None:
                        usage.append(token_counts(event.usage_metadata))
                    if event.error_code:
                        raise ValueError('Extractor model error.')
                    yield event
                raw = state['atoms']
                atoms = ClinicalAtoms.model_validate_json(raw) if isinstance(raw, str) else ClinicalAtoms.model_validate(raw)
            except Exception as exc:
                yield execution.finish(ctx,token,'failed',error=exc,usage=usage)
                raise
            yield execution.finish(ctx,token,output=atoms.model_dump(),usage=usage)
        if not atoms.root:
            raise ValueError('No clinical facts extracted.')
        yield emit(ctx, self.name, 'Source-linked atoms:\n' + atoms.model_dump_json(indent=2),
                   atoms=atoms.model_dump())


class QuoteCheckStage(DemoStage):
    """Carlin's quote check; a failed quote now stops later stages."""

    async def run_stage(self, ctx):
        state = ctx.session.state
        atoms = ClinicalAtoms.model_validate(state['atoms'])
        box={}
        async for e in execution.call(ctx,self.name,'validate_source_quotes','local',validate_source_quotes,box,
                state['source_report'],atoms.root,inputs={'fact_count':len(atoms.root)}):yield e
        yield emit(ctx, self.name, f'All {len(atoms.root)} source quotes found in the note.')


class SkippedExtractorStage(DemoStage):
    """no_extractor variant: no facts are extracted, so later stages get atoms=[]."""

    async def run_stage(self, ctx):
        state = ctx.session.state
        yield execution.skip(ctx, self.name, 'ClinicalExtractor / Gemini', 'model', 'no_extractor variant; extractor not run')
        yield emit(ctx, self.name, 'Extractor: not run (no_extractor variant). Later stages get no facts.',
                   atoms=[], stage_modes={**state['stage_modes'], 'Extractor': 'not run (no_extractor variant)'})


class SkippedQuoteCheckStage(DemoStage):
    """no_extractor variant: there are no atoms whose quotes could be checked."""

    async def run_stage(self, ctx):
        state = ctx.session.state
        yield execution.skip(ctx, self.name, 'validate_source_quotes', 'local', 'no_extractor variant; no atoms to check')
        yield emit(ctx, self.name, 'QuoteCheck: not run (no_extractor variant).',
                   stage_modes={**state['stage_modes'], 'QuoteCheck': 'not run (no_extractor variant)'})


class SimplifierStage(DemoStage):
    async def run_stage(self, ctx):
        state = ctx.session.state
        # no_retrieval keeps retrieval_query in state (the runner checks it) but never searches.
        no_retrieval = state.get('variant') == 'no_retrieval'
        if no_retrieval:
            yield execution.skip(ctx, self.name, 'gemini_chroma.search', 'retrieval',
                                 'no_retrieval variant; no background passages')
        if state['mode'] == 'offline-scripted':
            context = [] if no_retrieval else fixtures.CONTEXT
            draft = fixtures.DRAFT
            if state['inject_demo_error']:
                # Without a Verifier, keep the original ablation example so the
                # unsupported claim can pass through the otherwise readable draft.
                if state.get('variant') != 'no_verifier_refiner':
                    draft = fixtures.REPAIR_DRAFT
                draft = f'{draft} {fixtures.BAD_CLAIM}'
            mode = ('scripted draft; no model call; retrieval not run (no_retrieval variant)' if no_retrieval else
                    'scripted draft and cited fixture; no model call or vector search')
            if not no_retrieval:
                async for event in execution.replay(ctx, self.name, 'gemini_chroma.search',
                        inputs={'query': state['retrieval_query']}, output=context):
                    yield event
            async for event in execution.replay(ctx, self.name, 'run_simplifier / Gemini',
                    inputs={'fact_count': len(state['atoms']), 'passage_count': len(context), 'model': state['model']},
                    output=draft):
                yield event
        else:
            box={}
            if no_retrieval:
                context = []
                mode = 'live Gemini draft; retrieval not run (no_retrieval variant)'
            else:
                from retrieval.gemini_chroma import search
                async for e in execution.call(ctx,self.name,'gemini_chroma.search','retrieval',search,box,
                        state['retrieval_query'],inputs={'query':state['retrieval_query']}):yield e
                context=box['result']
                if not context or not any(row['text'].strip() for row in context):
                    raise ValueError('No usable retrieval context.')
                mode = 'live Gemini draft with Gemini/Chroma retrieval'
                yield emit(ctx, self.name, 'Retrieved MedlinePlus passages:\n' + json.dumps(context, indent=2),
                           retrieved_context=context)
            async for e in execution.call(ctx,self.name,'run_simplifier / Gemini','model',run_simplifier,box,
                    state['atoms'],json.dumps(context),model=state['model'],source_report=state['source_report'],
                    inputs={'fact_count':len(state['atoms']),'passage_count':len(context),'model':state['model']}):yield e
            draft=box['result']
        yield emit(ctx, self.name, f'Simplifier — {mode}\n\n{draft}\n\nContext:\n' + json.dumps(context, indent=2),
                   draft=draft, retrieved_context=context,
                   stage_modes={**state['stage_modes'], 'Simplifier': mode})


async def judge(state, text):
    if state['mode'] == 'offline-scripted':
        return fixtures.fixture_verdict(text)
    return await asyncio.to_thread(verify, state['source_report'], state['atoms'], text,
                                   state['retrieved_context'], model=state['model'])


class VerifierStage(DemoStage):
    async def run_stage(self, ctx):
        state = ctx.session.state
        box={}
        async for e in execution.call(ctx,self.name,'Verifier judgment','scripted' if state['mode']=='offline-scripted' else 'model',
                judge,box,state,state['draft'],inputs={'draft':state['draft']}):yield e
        verdict=box['result']
        mode = 'scripted fixture check' if state['mode'] == 'offline-scripted' else 'live Gemini report check'
        yield emit(ctx, self.name, f'Verifier — {mode}\n\n' + json.dumps(verdict, indent=2),
                   verdict=verdict, stage_modes={**state['stage_modes'], 'Verifier': mode})


class RefinerStage(DemoStage):
    async def run_stage(self, ctx):
        state = ctx.session.state
        text, verdict, history, blocker = state['draft'], state['verdict'], [], ''
        # At most two targeted repair rounds. Every changed draft is rechecked.
        for round_number in range(1, 3):
            if not verdict['issues']:
                if not history:yield execution.skip(ctx,self.name,'apply_verified_edits','local','No verifier findings; no edits needed')
                break
            try:
                box={}
                async for e in execution.call(ctx,self.name,f'apply_verified_edits / round {round_number}','local',
                        apply_verified_edits,box,text,verdict,state['source_report'],inputs={'draft':text,'findings':verdict['issues']}):yield e
                text=box['result']
            except ValueError as exc:
                blocker = str(exc)
                break
            async for e in execution.call(ctx,self.name,f'Verifier recheck / repair {round_number}',
                    'scripted' if state['mode']=='offline-scripted' else 'model',judge,box,state,text,inputs={'draft':text}):yield e
            verdict=box['result']
            history.append({'round': round_number, 'revised_draft': text, 'verdict': verdict})
            yield emit(ctx, self.name, f'Repair {round_number}; recheck:\n' + json.dumps(verdict, indent=2),
                       refinement_history=history)
        mode = 'Zurabi exact-source edits; max two rounds; recheck after edits'
        label = ('Repair needs review: ' + blocker if blocker else
                 'No edits needed.' if not history else 'Targeted repairs completed.')
        yield emit(ctx, self.name, label + '\n\n' + text,
                   revised_draft=text, final_verdict=verdict, repair_blocker=blocker,
                   stage_modes={**state['stage_modes'], 'Refiner': mode})


class SkippedVerifierStage(DemoStage):
    """no_verifier_refiner variant: the draft is not checked against the report."""

    async def run_stage(self, ctx):
        state = ctx.session.state
        yield execution.skip(ctx, self.name, 'Verifier judgment', 'model', 'no_verifier_refiner variant; verifier not run')
        yield emit(ctx, self.name, 'Verifier: not run (no_verifier_refiner variant).', verdict=NOT_RUN_VERDICT,
                   stage_modes={**state['stage_modes'], 'Verifier': 'not run (no_verifier_refiner variant)'})


class SkippedRefinerStage(DemoStage):
    """no_verifier_refiner variant: pass the Simplifier draft on unchanged."""

    async def run_stage(self, ctx):
        state = ctx.session.state
        yield execution.skip(ctx, self.name, 'apply_verified_edits', 'local', 'no_verifier_refiner variant; refiner not run')
        yield emit(ctx, self.name, 'Refiner: not run (no_verifier_refiner variant).\n\n' + state['draft'],
                   revised_draft=state['draft'], final_verdict=NOT_RUN_VERDICT, refinement_history=[],
                   repair_blocker='',
                   stage_modes={**state['stage_modes'], 'Refiner': 'not run (no_verifier_refiner variant)'})


class ReadabilityStage(DemoStage):
    async def run_stage(self, ctx):
        state = ctx.session.state
        text, verdict = state['revised_draft'], state['final_verdict']
        box={}
        async for e in execution.call(ctx,self.name,'run_readability','local',run_readability,box,text,inputs={'text':text}):yield e
        result=box['result']
        unresolved = bool(state['final_verdict']['issues']) or bool(state['repair_blocker'])
        history, blocker = [], state['repair_blocker']
        no_verifier = state.get('variant') == 'no_verifier_refiner'
        scripted = state['mode'] == 'offline-scripted'
        scripted_rewrite = scripted and state.get('inject_demo_error', False) and not no_verifier
        rewrite_kind = 'scripted' if scripted else 'model'
        # Readability rewrites are separate from Zurabi's exact clinical repairs.
        # Never use wording changes to bypass unresolved clinical findings.
        if (not scripted or scripted_rewrite) and not unresolved:
            max_rewrites = 1 if scripted_rewrite else MAX_REWRITES
            for round_number in range(1, max_rewrites + 1):
                if result['readability_status'] != 'needs_simplification':
                    break
                rewrite_name = f'Readability rewrite / round {round_number}'
                rewrite_inputs = {'draft': text, 'score': result['readability_score']}
                if scripted_rewrite:
                    async for e in execution.call(ctx, self.name, rewrite_name, rewrite_kind,
                            fixtures.scripted_readability_rewrite, box, inputs=rewrite_inputs):
                        yield e
                else:
                    async for e in execution.call(ctx, self.name, rewrite_name, rewrite_kind,
                            rewrite_for_readability, box, text, state['source_report'], state['atoms'],
                            state['retrieved_context'], model=state['model'],
                            current_score=result['readability_score'], inputs=rewrite_inputs):
                        yield e
                candidate=box['result']
                if not isinstance(candidate, str) or not candidate.strip():
                    raise ValueError('Readability rewrite returned empty text.')
                entry = {'round': round_number, 'input_draft': text,
                         'before_score': result['readability_score'], 'candidate': candidate,
                         'verdict': None, 'after_score': None, 'accepted': False}
                history.append(entry)
                yield emit(ctx, self.name,
                    f'Readability rewrite {round_number}: checking faithfulness before release.',
                    readability_history=history, faithfulness_recheck_required=True, final_answer='')
                if no_verifier:
                    yield execution.skip(ctx, self.name, f'Verifier recheck / wording {round_number}', rewrite_kind,
                                         'no_verifier_refiner variant')
                    candidate_verdict = NOT_RUN_VERDICT
                else:
                    async for e in execution.call(ctx,self.name,f'Verifier recheck / wording {round_number}',rewrite_kind,judge,box,state,candidate,
                            inputs={'candidate':candidate}):yield e
                    candidate_verdict=box['result']
                async for e in execution.call(ctx,self.name,f'run_readability / round {round_number}','local',run_readability,box,candidate,
                        inputs={'text':candidate}):yield e
                candidate_result=box['result']
                entry.update(verdict=candidate_verdict, after_score=candidate_result['readability_score'])
                if candidate_verdict['issues']:
                    blocker = 'Readability rewrite introduced or exposed Verifier findings; review required.'
                    unresolved = True
                    yield emit(ctx, self.name, blocker + '\n' + json.dumps(candidate_verdict, indent=2),
                               readability_history=history, faithfulness_recheck_required=False)
                    break
                if (candidate_result['readability_status'] in ('invalid', 'needs_review')
                        or candidate_result['readability_score'].get('flesch_kincaid_grade', float('inf'))
                        >= result['readability_score']['flesch_kincaid_grade']):
                    entry['stop_reason'] = 'Rewrite did not improve readability; retained the verified draft.'
                    yield emit(ctx, self.name, entry['stop_reason'], readability_history=history,
                               faithfulness_recheck_required=False)
                    break
                entry['accepted'] = True
                text, verdict, result = candidate, candidate_verdict, candidate_result
                yield emit(ctx, self.name, f'Readability rewrite {round_number} passed the Verifier recheck.',
                           revised_draft=text, final_verdict=verdict, readability_history=history,
                           faithfulness_recheck_required=False)
        if not history:
            reason=('Scripted walkthrough; no rewrite' if scripted and not scripted_rewrite else
                    'Unresolved clinical findings' if unresolved else 'No rewrite required by readability check')
            yield execution.skip(ctx,self.name,'Readability rewrite',
                                 rewrite_kind if scripted_rewrite else 'model',reason)
        status = 'needs_review' if unresolved else ('complete' if result['readability_pass'] else result['readability_status'])
        banner = 'OFFLINE SCRIPTED WALKTHROUGH' if state['mode'] == 'offline-scripted' else 'LIVE DEMO'
        grade = result['readability_score'].get('flesch_kincaid_grade')
        passed = result['readability_pass']
        answer = result['final_answer'] if not unresolved else None
        display_answer = answer or 'Draft for review:\n' + text
        message = (f'{banner}\n\n{display_answer}\n\n'
                   f'Readability: grade {grade}; grade-8 check passed: {passed}. '
                   'Scorer status "ok" means it measured the text; '
                   f'readability status "{result["readability_status"]}" is Alicia’s pass decision.\n'
                   f'{result["suggestion"] or ""}\n'
                   + ('Unresolved Verifier findings: needs review.' if unresolved else
                      'Verifier not run (no_verifier_refiner variant); this text was not checked against the report.'
                      if no_verifier else
                      'No unresolved findings in this demo check. This is not a clinical validation.'))
        updates = {'final_answer': answer or '',
                   'revised_draft': text, 'final_verdict': verdict,
                   'repair_blocker': blocker, 'readability_history': history,
                   'faithfulness_recheck_required': False,
                   'readability_status': result['readability_status'],
                   'readability_score': result['readability_score'],
                   'suggestion': result['suggestion'],
                   'run_status': status,
                   'stage_modes': {**state['stage_modes'], 'Readability':
                       'Alicia scorer; scripted wording rewrite and recheck' if history and scripted_rewrite else
                       'Alicia scorer; scripted walkthrough; no rewrite' if scripted else
                       'Alicia scorer; at most two live wording rewrites, each reverified'}}
        yield emit(ctx, self.name, message, **updates)


class SkippedReadabilityStage(DemoStage):
    """no_readability variant: release the Verifier-cleared draft unchanged.

    Keeps ReadabilityStage's release gate, so unresolved findings still need review.
    """

    async def run_stage(self, ctx):
        state = ctx.session.state
        text = state['revised_draft']
        reason = 'no_readability variant; readability stage not run'
        yield execution.skip(ctx, self.name, 'run_readability', 'local', reason)
        yield execution.skip(ctx, self.name, 'Readability rewrite', 'model', reason)
        unresolved = bool(state['final_verdict']['issues']) or bool(state['repair_blocker'])
        banner = 'OFFLINE SCRIPTED WALKTHROUGH' if state['mode'] == 'offline-scripted' else 'LIVE DEMO — uncalibrated'
        message = (f'{banner}\n\n' + ('Draft for review:\n' + text if unresolved else text) + '\n\n'
                   'Readability: not run (no_readability variant).\n'
                   + ('Unresolved Verifier findings: needs review.' if unresolved else
                      'No unresolved findings in this demo check. This is not a clinical validation.'))
        yield emit(ctx, self.name, message,
                   final_answer='' if unresolved else text,
                   run_status='needs_review' if unresolved else 'complete',
                   readability_status='not_run', readability_score={'status': 'not_run'},
                   suggestion=None, readability_history=[], faithfulness_recheck_required=False,
                   stage_modes={**state['stage_modes'], 'Readability': 'not run (no_readability variant)'})


def stages_for(variant):
    """The seven stages for a variant. A dropped stage is swapped for a Skipped* class with the
    same name, so the stage order and trace layout stay the same across variants."""
    if variant == 'no_extractor':
        extractor, quote_check = SkippedExtractorStage(name='Extractor'), SkippedQuoteCheckStage(name='QuoteCheck')
    else:
        model_agent = create_extractor(MODEL)
        model_agent.name = 'ClinicalExtractor'
        model_agent.include_contents = 'none'
        extractor = ExtractorStage(name='Extractor', sub_agents=[model_agent])
        quote_check = QuoteCheckStage(name='QuoteCheck')
    # no_retrieval is handled inside SimplifierStage, which reads state['variant'].
    skip_checks = variant == 'no_verifier_refiner'
    verifier = (SkippedVerifierStage if skip_checks else VerifierStage)(name='Verifier')
    refiner = (SkippedRefinerStage if skip_checks else RefinerStage)(name='Refiner')
    readability = (SkippedReadabilityStage if variant == 'no_readability' else ReadabilityStage)(name='Readability')
    return [IntakeStage(name='Intake'), extractor, quote_check, SimplifierStage(name='Simplifier'),
            verifier, refiner, readability]


def build_agent(variant='full'):
    check_variant(variant)
    return SequentialAgent(name='FaithfulMed', description='Seven-stage clinical explanation demo. Start with /offline-error or /demo.',
        before_agent_callback=prepare_for(variant), sub_agents=stages_for(variant))


# Read here rather than in config.py: the frozen citation evaluator fingerprints config.py.
root_agent = build_agent(os.environ.get('FAITHFULMED_VARIANT', 'full'))
