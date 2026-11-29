# Translation and browser read-aloud

This optional UI layer is based on main commit
`33159d061c674b9436d327772fb83bb513a8a98b` (PR #52), checked on November 29.
The uploaded ZIP was six commits behind that revision; the intervening files
were fetched from GitHub and verified against their Git blob hashes.
The addition preserves the team's current agent stages, medication prompts,
comparison runner, error analysis, and evaluation results.

## Run locally

From the real project checkout and its virtual environment:

```bash
.venv/bin/python -m pip install -r requirements.txt pytest
.venv/bin/python -m evaluation.prepare_readability
.venv/bin/python -m pytest tests/test_translation.py tests/test_translation_ui.py tests/test_evidence_attribution.py -q
.venv/bin/python -m faithfulmed_ui.app
```

The live full workflow also needs the local MedlinePlus index. Its code is in
Git; its saved database is downloaded separately from the team Drive. Follow
`data_pipeline/GEMINI_MEDLINEPLUS.md`. Do not rebuild document embeddings just
to run the demo. New retrieval queries and text generation still use Gemini.

Open http://127.0.0.1:7860. Run the synthetic chest-pain report in live mode.
After a complete English explanation is released, expand **Read this in another
language**, select a language, and choose **Translate explanation**.

## Behavior and limits

- Configured languages: Spanish, Hindi, French, Arabic, and Mandarin Chinese.
- Translation is available only for a completed live `full` workflow with no
  unresolved findings or pending faithfulness check. Scripted and ablation
  results cannot be used to bypass this gate.
- The English explanation stays unchanged. Translation is bound to its hash.
- Exact checks compare numbers, units, links, and extractable medication names.
  A second model call checks meaning. Candidates that do not clear these checks
  are hidden and marked for review. Automated checks are not clinical validation.
- Native Gemini uses raw JSON Schema; strict Pydantic validation is retained.
- Translation uses Gemini generation, not the Google Cloud Translation API.
- Browser speech uses installed device/browser voices; voice availability varies.
- Optional evidence associations restore exact source spans from supplied IDs;
  model-suggested associations still require semantic review.
- Provider error bodies and credentials are not displayed by the UI.

## Validation record

On November 29, Vaibhavi's Mac passed the earlier 25 translation/UI checks and
one real Spanish component test using `gemini-3.8-flash`. That test preserved a
pending result and a two-week follow-up. It did not test the full workflow.

The first full browser run reached successful extraction and quote validation,
then stopped at `gemini_chroma.search` with `NotFoundError`. A local check
confirmed the expected Chroma folder had no collections. Restore the team's
verified 6,883-chunk snapshot, then repeat the live full-workflow translation
check. Other languages, device audio, and bilingual review remain pending.

On the current `33159d0` base, 118 offline tests and 10 subtests passed across
translation, translation callbacks, evidence associations, the existing UI,
ADK stages, readability rewrites and comparison-runner logic. The installer
runs the focused 45 translation/UI/evidence tests. Python compilation and
whitespace checks passed. The saved index was independently checksum-verified
and opened for a 6,883-record count and a local vector lookup without API calls.
