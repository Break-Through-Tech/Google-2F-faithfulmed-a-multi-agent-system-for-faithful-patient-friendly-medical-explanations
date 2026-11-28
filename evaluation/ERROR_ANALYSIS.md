# Error analysis by clinical content type (issue #35)

This analysis asks two questions about a scored run:

1. Which kinds of clinical content (doses, laterality, follow-up plans, conflicting statements, and so on) are most often left out, only partly kept, changed, or added without support?
2. For the ADK pipeline, at which stage did each error appear, get caught, or get edited, and which errors reached a released answer?

`evaluation/error_analysis.py` works only from saved files. It never calls Gemini or any other model. Its tags are **suggestions** until a person reviews them.

## How to run it

Mac / zsh:

```zsh
# The committed five-report pilot (no traces were saved for it):
.venv/bin/python -m evaluation.error_analysis --scored evaluation/pilot_comparison_v2_summary.json --output-dir evaluation/results/error_analysis_pilot_v1

# A run with saved traces, so the stage columns can be filled in:
.venv/bin/python -m evaluation.error_analysis --scored data/scoring_results/comparison_v1.json --results data/comparison_results/paired-pilot-v1.json --key-facts-dir data/scoring_results/key_facts --output-dir data/error_analysis/comparison_v1

# After someone fills in the review columns of items.csv:
.venv/bin/python -m evaluation.error_analysis --scored evaluation/pilot_comparison_v2_summary.json --reviewed reviewed_items.csv --output-dir evaluation/results/error_analysis_pilot_v1_reviewed
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m evaluation.error_analysis --scored evaluation/pilot_comparison_v2_summary.json --output-dir evaluation/results/error_analysis_pilot_v1
.\.venv\Scripts\python.exe -m evaluation.error_analysis --scored data/scoring_results/comparison_v1.json --results data/comparison_results/paired-pilot-v1.json --key-facts-dir data/scoring_results/key_facts --output-dir data/error_analysis/comparison_v1
.\.venv\Scripts\python.exe -m evaluation.error_analysis --scored evaluation/pilot_comparison_v2_summary.json --reviewed reviewed_items.csv --output-dir evaluation/results/error_analysis_pilot_v1_reviewed
```

| Option | What it does |
|---|---|
| `--scored PATH` | Scored results from `clinical_scoring_v2` or `score_outputs.py`. Repeat it for several files. Required. |
| `--results PATH` | `run_comparison` results. Each scored record is joined to its results record by `generation_run_id` = `record_key`. This supplies the ADK variant and the trace. Repeatable. |
| `--key-facts PATH` | Key-fact text and source quotes. Default `evaluation/pilot_key_facts_v1.json`. Ids follow `R{row}-K{index:02d}`, the same rule as `prepare_pilot_checklists.py`. |
| `--key-facts-dir PATH` | A folder of `source_row_*.json` key-fact files instead of, or as well as, `--key-facts`. |
| `--reviewed PATH` | A filled-in `items.csv`. Its reviewed tags and categories replace the suggestions, matched by `item_id`. |
| `--output-dir PATH` | Where to write. It must be new or empty. Results are never overwritten. Required. |
| `--released-only` | Leave needs-review drafts out of the count tables. `items.csv` always keeps them. |

The ADK variant comes from the results record, or from the scored record's own `variant` field (added by `run_comparison --add-variants`). Without either it is `full`. Every table labels a system `baseline` or `adk:<variant>`, for example `adk:full` or `adk:no_retrieval`.

## Method

### Items

The worksheet has one row per item:

1. **Every key fact** the scorer assessed, whatever its status. Covered facts are included because they are the denominator for rates.
2. **Every flagged claim**: claims the scorer marked unsupported, or that have a distortion type.
3. **Every Verifier finding raised during an ADK run** (needs a saved trace): the first Verifier check, each recheck after a Refiner round, and each readability recheck. A finding counts even if it was fixed before the final answer. These rows feed the "caught by stage" table.
4. **A QuoteCheck stop** (needs a trace or results record): one row when a run stopped because an Extractor quote was not in the report. Such a run has no scored claims to attach the stop to.

`item_id` is `case_id|system|kind|id`, for example `source-row-4998|adk:full|key_fact|R4998-K06`. It stays the same when the analysis is rerun, which is what lets `--reviewed` find each row again.

### Error categories

The categories are kept separate and never merged.

| Category | Meaning |
|---|---|
| `missing` | The key fact is absent. |
| `partial` | The key fact is present but incomplete. `missing_detail` says what is missing. `score_outputs.py` has no partial status, so for its records partial is shown as `n/a`, never as 0. |
| `distorted` | A key fact the scorer marked distorted, or a claim with distortion types (each type is listed). |
| `unsupported_patient` | An unsupported claim about this patient. `clinically_meaningful` is kept. |
| `unsupported_background` | An unsupported general explanation (scope `general_background`). |
| `covered` | The key fact is fully present. Used only as a denominator. |
| `verifier_issue_<category>` | A finding the in-pipeline Verifier raised: `unsupported`, `contradiction` or `omission`. |
| `quote_check_failure` | The run stopped at QuoteCheck. |

### Content type tags

An item can have several tags. The tag set and every rule live in `evaluation/error_analysis_tags.json`, so tags can change without code changes. Its digest is saved in `summary.json`.

| Tag | Meaning |
|---|---|
| `source_conflict` | The report contradicts itself, for example a denial and a later diagnosis, or two locations for one finding. |
| `medication_dose` | A drug: its name, dose, unit, route, frequency, or the reason it is given or kept. |
| `pending_results` | A test ordered or done whose results are still awaited. |
| `allergy` | An allergy, allergic reaction, or allergy testing and treatment. |
| `laterality` | Left, right or bilateral. |
| `lab_or_measurement` | A lab value, vital sign, imaging measurement, or any number with a unit. |
| `follow_up` | Plans, referrals, return visits, discharge status and instructions. |
| `uncertainty` | Suspected, possible, likely, cannot exclude, uncertain cause. |
| `negation` | Something stated as absent, denied or negative. |
| `timing` | Dates, durations, or the order of events. |
| `procedure` | A test, scan, operation or other procedure. |
| `diagnosis` | A diagnosis, assessment or impression. |
| `symptom_history` | Symptoms, presenting complaint, or past history. |
| `general_background` | A general (MedlinePlus-style) explanation, not about this patient. |
| `other` | No rule fired. The reviewer must assign a tag. |

Suggested tags come from four sources, in this order. The `tag_source` column records which source fired for each tag, for example `follow_up=keyword; medication_dose=keyword:quote`.

1. **The scorer's distortion types:**
   - `negation` → negation
   - `certainty` → uncertainty
   - `number_or_unit` → medication_dose when the text is about a drug, otherwise lab_or_measurement
   - `laterality` → laterality
   - `timing` → timing
   - `medication` → medication_dose
2. **A matching Extractor atom** from the trace: an atom whose source quote shares at least half its content words with the fact's source quote (or the claim's report evidence).
   - Atom type: medication, lab_value, diagnosis, procedure and symptom map to the tags of the same meaning; instruction → follow_up.
   - Atom assertion: negated → negation, uncertain or conditional → uncertainty, pending → pending_results.
3. **Keyword rules** over the fact text or claim text (`keyword`) and over the source quote (`keyword:quote`).
4. **Scope and conflict notes:** scope `general_background` → general_background. If the scorer's `missing_detail` or `reason` for a fact mentions a discrepancy, conflict or incompatible statements, that fact gets source_conflict. These notes are pooled across systems, so a fact gets the same tags whichever system answered.

**Primary tag.** The slide tables count each item once, under its primary (first) tag, so their totals add up (`counts_primary_type.csv`). The primary tag is chosen by the strength of its evidence first:
1. distortion type
2. conflict note
3. Extractor atom
4. keyword in the fact or claim text
5. scope
6. keyword found only in the source quote

Ties go to the order of the tag table above. A word that appears only in the source quote, such as "corticosteroid" in the 4998 discharge fact, can still be a tag but never the primary one. `counts_type_category_stage.csv` counts an item once under *each* of its tags, so its totals are larger than the number of items.

### Stage attribution (ADK only)

The baseline makes one generation call, so its stage is `baseline_single_call`. For an ADK run with a saved trace, the pipeline texts in order are:
1. the Simplifier draft
2. each Refiner round's revised draft
3. each accepted readability rewrite
4. the final scored output

A quote "appears" in a text when it matches after both are lowercased, stripped of Markdown and bullets, and have their spacing collapsed. It must be an exact substring, or every one of its sentences must match some sentence of the text with a difflib ratio of at least `FUZZY_THRESHOLD` (0.85). A Verifier finding matches an item when:
- for a claim: the finding's claim shares at least half its content words with the claim's output quote (`OVERLAP_THRESHOLD`, 0.5) for unsupported or contradiction findings
- for a key fact: the finding's source quote or replacement overlaps the fact's source quote, for omission findings

| Column | Meaning |
|---|---|
| `appeared_at` | For a claim: the first pipeline text containing it. `Readability round N` means a readability rewrite introduced it. |
| `extractor_captured` | For a key fact: `yes` if an Extractor atom overlaps its source quote, `no` if none does. `not_run` under `no_extractor`, `no_trace` without a trace, `n/a` for the baseline. |
| `caught_at` | The Verifier check(s) that flagged it: `Verifier` (first check), `Verifier round N` (recheck after Refiner round N), `Readability recheck N`, or `QuoteCheck` when QuoteCheck stopped the run. When the Verifier was turned off for an ablation variant this is `not run`, never "not caught". Empty means the Verifier ran and did not flag it. |
| `edited_at` | The Refiner or Readability round where the item's text was added or removed. |
| `outcome` | See below. Empty for covered facts the Verifier never flagged. |
| `stage_evidence` | A short trail, for example `draft: absent; Verifier: omission flagged; Refiner r1: appended; final: present`. |
| `confidence` | `trace` when backed by an exact or fuzzy text match in the trace. `heuristic` when only the word-overlap rules fired. `no_trace` when the trace is missing. `single_call` for the baseline. Without a trace no stage is ever guessed. |

Outcomes:

| Outcome | Meaning |
|---|---|
| `fixed_before_release` | A Verifier finding that was dealt with before the final text: the flagged claim is gone, or the omitted fact was added. Also used for a covered fact whose omission the Verifier had flagged. |
| `held_for_review` | The run ended as a needs-review draft, so nothing was released. |
| `slipped_through` | The error is in a released answer even though the ADK Verifier ran on the pipeline. That includes errors a readability rewrite introduced after the Verifier's first check. |
| `not_caught` | The error is in a released answer and no Verifier check existed: the baseline, or the `no_verifier_refiner` variant. |

In the tables, the **stage** of an item is where it was caught. If it was never caught, the stage is `not caught` (Verifier ran), `Verifier not run`, `no_trace`, or `baseline_single_call`.

### Outputs

| File | Contents |
|---|---|
| `items.csv` | The review worksheet, one row per item, sorted by report, system and item id. The last four columns (`reviewed_tags`, `reviewed_category`, `reviewer`, `review_notes`) are for the reviewer. Separate multiple tags with `;`. |
| `counts_type_category_stage.csv` | system × content type × category × stage, counting an item under each of its tags. |
| `counts_primary_type.csv` | The same, counting each item once under its primary tag. **The slide tables use this one.** |
| `rates_by_type.csv` | Per system and content type: key facts, missing, partial, distorted, missing-or-partial rate, unsupported patient and background claims. |
| `catches_by_stage.csv` | Verifier findings raised in the run (and QuoteCheck stops) by system, stage, category and outcome. |
| `slide_tables.md` | Three small tables for the slide, each with a line giving its denominators, whether drafts are included, and how many rows still use suggested tags. |
| `summary.json` | All of the above, plus input file SHA-256s, the tags version and digest, and the thresholds. |

### Limits

- **The clinical scorer is an LLM judge.** Its coverage statuses, `missing_detail` and claim support are model judgements, not clinical gold labels (see [CLINICAL_SCORING_V2_RUN.md](CLINICAL_SCORING_V2_RUN.md)).
- **Tags are suggestions until reviewed.** The keyword rules are deliberately broad and an item usually gets several tags. Every table says how many of its rows are still unreviewed.
- **Five reports is a pilot.** One fact changes a rate by about 2 points (1 of 53), and some content types have only 2 to 6 key facts. Use the counts to choose what to look at, not as estimates.
- **Stage attribution needs traces.** The committed pilot has none, so its ADK stage columns all read `no_trace`.
- **Word-overlap matching can miss or wrongly link** a paraphrased Verifier finding. Those rows are marked `heuristic`.

## Results: committed five-report pilot

Input: `evaluation/pilot_comparison_v2_summary.json` (5 reports × baseline and ADK, scored with `clinical-source-ids-2026-11-11-v4`), added in #38. Output: [`evaluation/results/error_analysis_pilot_v1/`](results/error_analysis_pilot_v1/). No traces were committed for this run.

The output has **111 items**:
- 106 key-fact rows: 98 covered, 7 partial, 1 missing
- 5 unsupported claims: all general background, 4 from ADK

None is reviewed yet.

### 1. Errors by content type and category (primary tag; baseline / adk:full)

| content type | missing | partial | distorted | unsupported_patient | unsupported_background |
|---|---|---|---|---|---|
| source_conflict | 0 / 0 | 1 / 4 | 0 / 0 | 0 / 0 | 0 / 0 |
| laterality | 0 / 0 | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 0 |
| lab_or_measurement | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 2 |
| follow_up | 0 / 1 | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 0 |
| procedure | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 1 / 1 |
| diagnosis | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 1 |
| **total** | 0 / 1 | 1 / 6 | 0 / 0 | 0 / 0 | 1 / 4 |

Denominators:
- baseline: 5 outputs, 53 key facts, 177 claims
- adk:full: 5 outputs (1 needs-review draft), 53 key facts, 168 claims

Drafts are included. All 13 rows use suggested tags.

Overall, 7 of 53 ADK key facts are missing or partial (13%), against 1 of 53 for the baseline (2%). Three of the seven ADK rows come from the 3606 needs-review draft. With `--released-only` they drop out of the counts.

### 2. Where adk:full errors were caught or slipped through

| stage | row source | fixed_before_release | held_for_review | slipped_through | not_caught | total |
|---|---|---|---|---|---|---|
| no_trace | error in scored output | 0 | 3 | 8 | 0 | 11 |

No ADK traces were committed for this pilot, so no stage is claimed. 8 errors reached a released ADK answer and 3 stayed in the 3606 draft. To fill this table by stage, rerun with `--results` pointing at a results file whose traces are saved.

### 3. Ablation variants

None are in this scored file. When a scored ablation run is passed in, the slide tables add one table per variant, compared with adk:full.

### Rates by content type (multi-label; key facts only)

These rows are from `rates_by_type.csv`. Partial coverage is available for every record here.

| content type | baseline key facts | baseline missing+partial | adk:full missing+partial |
|---|---|---|---|
| source_conflict | 4 | 1 (25%) | 4 (100%) |
| timing | 6 | 1 (17%) | 3 (50%) |
| symptom_history | 5 | 0 | 2 (40%) |
| uncertainty | 10 | 0 | 3 (30%) |
| procedure | 7 | 0 | 2 (29%) |
| laterality | 11 | 0 | 3 (27%) |
| negation | 15 | 1 (7%) | 4 (27%) |
| diagnosis | 26 | 1 (4%) | 6 (23%) |
| medication_dose | 15 | 0 | 3 (20%) |
| follow_up | 16 | 0 | 2 (13%) |
| lab_or_measurement | 10 | 0 | 1 (10%) |
| allergy | 9 | 0 | 0 |
| pending_results | 2 | 0 | 0 |

Because one fact can have several tags, the rows overlap. For example, every source-conflict fact also carries the diagnosis tag.

## Worked cases from #35

The #35 notes came from earlier drafts of the same five reports: the November 7 five-report pilot in [FIVE_REPORT_PILOT.md](FIVE_REPORT_PILOT.md) and the November 8 scorer check in [CLINICAL_SCORING_V2_RUN.md](CLINICAL_SCORING_V2_RUN.md). The committed scored file is a later generation, so not every note reproduces in it. Each case below gives the rows from `items.csv` first, then the earlier observation. No traces exist for these runs, so for ADK the only stage information is whether the answer was released.

### 3606: renal/adrenal wording conflict (abdominal/pelvic CT)

The report's findings call a 1.9 cm indeterminate nodule **left renal**. The impression calls it **left adrenal** and suggests a dedicated adrenal CT or MRI.

| item | output | category | primary tag | outcome |
|---|---|---|---|---|
| adk:full R3606-K05 (body says renal) | draft | partial | source_conflict | held_for_review |
| adk:full R3606-K06 (impression says adrenal) | draft | partial | source_conflict | held_for_review |
| adk:full R3606-K12 (adnexal lesion: ovary or dermoid) | draft | partial | laterality | held_for_review |
| baseline R3606-K05, K06, K12 | final | covered | — | — |

What happened: the ADK answer is a needs-review **draft**, so nothing was released. It folds the two locations into "near the left kidney/adrenal gland" without saying the report disagrees with itself (scorer: "blends the locations rather than explicitly reporting the impression's attribution and source discrepancy"). It also drops the dermoid-cyst alternative for the adnexal lesion, which loses an uncertainty qualifier even though K12's primary tag is laterality. The baseline covers all three.

The scored file doesn't record why ADK held this draft, and there is no trace to show whether the Verifier flagged the conflict. In the November 7 run, the internal Verifier described the adrenal recommendation while accepting the kidney wording (FIVE_REPORT_PILOT.md). That suggests the Verifier does not treat an unexplained source conflict as an omission.

### 3808: bladder denial vs cystitis, and the added dose unit (cystitis visit)

The review of systems says the patient "does not have Bladder disorder", but the assessment is acute cystitis, a bladder infection.

| item | output | category | primary tag | outcome |
|---|---|---|---|---|
| baseline R3808-K04 (bladder denial vs cystitis) | final | partial | source_conflict | not_caught |
| adk:full R3808-K04 | final | partial | source_conflict | slipped_through |
| adk:full R3808-K03 (long-standing diabetes vs "no significant history") | final | partial | source_conflict | slipped_through |
| adk:full claim-003, claim-028, claim-030 (definitions of uncontrolled diabetes, CBC, endocrinologist) | final | unsupported_background | lab_or_measurement / lab_or_measurement / diagnosis | slipped_through |

What happened: both systems repeat the denial and the diagnosis side by side as plain facts. Neither says they conflict, so both are partial on K04. Only the baseline's notes call the statements "incompatible". ADK also loses that the diabetes is long-standing, which conflicts with the report's "no significant past medical history" line. It adds three accurate but unsupported definitions, none clinically meaningful. All of these reached a released ADK answer even though the Verifier ran, so they slipped through.

**The added dose unit is not in this run.** In the November 7 drafts, ADK wrote `400/80 mg` for Bactrim where the report gives `400/80` with no unit (FIVE_REPORT_PILOT.md, CLINICAL_SCORING_V2_RUN.md). In the committed output both systems write "Bactrim (400/80 tablet)", and the scorer marks the prescription supported (adk `claim-026`, baseline `claim-0041`). So there is no item for it here. It remains a worked example of a `medication_dose` / `number_or_unit` distortion to look for in the next run.

### 4998: missing atenolol rationale and post-discharge update (allergy visit)

| item | output | category | primary tag | outcome |
|---|---|---|---|---|
| adk:full R4998-K06 (no further problems after discharge and treatment) | final | missing | follow_up | slipped_through |
| baseline R4998-K06 | final | covered | follow_up | — |
| adk:full and baseline R4998-K10 (atenolol complicates anaphylaxis treatment but is medically necessary) | final | covered | medication_dose | — |

What happened: the released ADK answer leaves out that there were no further problems after discharge and treatment. It is the only missing key fact in the pilot. The fact text gives it the follow_up tag. Its source quote also names corticosteroid and antihistamine therapy, which adds a medication_dose tag but doesn't make it primary.

**The atenolol rationale is kept in this run.** ADK says atenolol "can make it harder to treat a severe allergic reaction" and that it is "medically necessary for you right now" (claims C36 and C37, both supported). The missing atenolol explanation in #35 comes from the November 7 ADK draft (FIVE_REPORT_PILOT.md). [EXTRACTOR_CHECK.md](EXTRACTOR_CHECK.md) traces that miss to the Extractor: no atom stated the atenolol risk. Without a trace for this run, `extractor_captured` reads `no_trace`.

## Top error types and what to fix next

- **Conflicting statements in the report are the largest ADK gap.** All 4 source-conflict facts are only partly covered by ADK (4 of 4), against 1 of 4 for the baseline. The Simplifier blends or repeats both sides without saying they disagree. Fix next: tell the Simplifier to name a conflict when it sees one ("the report says X in one place and Y in another"). Have the Verifier raise an omission when an answer keeps both sides of a known conflict without explaining it.
- **Accurate but unsupported background definitions are every unsupported claim** (5 of 5; 4 ADK, 1 baseline), and none is clinically meaningful. Fix next: either add the definitions to retrieval, or decide as a team that a short neutral definition is allowed. Until then they inflate the unsupported counts.
- **Status and plan details drop out** (follow-up, discharge, timing): ADK's missing 4998 discharge update, the partial 3938 cardiology reasoning, and the missing "long-standing". Fix next: make sure the Extractor creates an atom for discharge status and for the reason behind a plan, then rerun with traces to check `extractor_captured`.
- **Uncertainty qualifiers get trimmed** (3606: the dermoid alternative). 3 of the 10 uncertainty-tagged facts are partial in ADK, none in the baseline. Fix next: have the Verifier check that every "possible / may represent" alternative survives.
- **Save traces for the next scored run.** Without them, the "caught by stage" table can't say whether the Verifier missed these errors or the Refiner failed to repair them. Rerun this analysis with `--results`, and have someone review the 13 error rows' tags in `items.csv` before the counts go on a slide.
