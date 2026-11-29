# 50-report Gemini comparison v1

Both systems attempted all 50 frozen MTSamples reports on November 23, 2026. This is the first completed 50-report generation comparison for Issue #32. The batch resumed from its checkpoint after an HTTP 402 interruption, preserving each recorded outcome.

| Generation outcome | Baseline | Full ADK |
| --- | ---: | ---: |
| Final answers | 45/50 (90%) | 34/50 (68%) |
| Drafts held for review | 0 | 4 |
| Failed attempts | 5 | 12 |
| Attempts with complete generation token totals | 50/50 | 44/50 |

Retrieved passages matched on 39 reports. The other 11 lacked comparable retrieval records. Among the 39 matches, both systems returned a final answer on 32 reports. Across those 32 pairs, the baseline averaged **4,707** Gemini generation tokens per report and ADK averaged **29,071**. These totals exclude retrieval embeddings.

The run used Gemini 3.8 Flash for both systems, the full source report as the retrieval query, and the top three passages from the frozen MedlinePlus index (`faithfulmed_medlineplus_gemini_embedding_2_768_v1`, embeddings from `gemini-embedding-2`). The baseline prompt fingerprint was `medlineplus-baseline-v3+01447b584f58`. ADK used the updated medication and readability prompts, fingerprinted as `adk-stages+6250f4e79957`.

The [fixed report list](frozen/full_50_report_ids_v1.json) records the frozen dataset version and report order. Its internal execution ID retains the `v2` suffix used by the runner when saving the checkpoints. The earlier deliberately stopped batch contributed no results to this comparison.

## Clinical scoring

The first scoring pass produced 66 valid Gemini assessments from 79 final answers. Eleven assessments failed with service errors, and two failed evidence validation. Retrying the 11 service errors recovered 10 assessments and added three matched pairs. After retries, 45 of 45 baseline answers and 31 of 34 ADK answers had valid assessments. Reports 85, 1571, and 3159 remained outside the paired analysis because their ADK assessments were unavailable or invalid. The generation counts above include all 50 attempts per system.

| Measure | Original baseline (26 pairs) | Original ADK (26 pairs) | Baseline after retries (29 pairs) | ADK after retries (29 pairs) |
| --- | ---: | ---: | ---: | ---: |
| Supported claims | 908/921 (98.59%) | 949/960 (98.85%) | 1,026/1,039 (98.75%) | 1,034/1,047 (98.76%) |
| Key facts fully omitted | 0/96 | 0/96 | 0/105 | 0/105 |
| Key facts partially covered | 3/96 | 2/96 | 3/105 | 2/105 |
| Answers flagged for a clinically meaningful unsupported claim | 1/26 | 0/26 | 1/29 | 0/29 |
| Answers at grade 8 or below | 22/26 | 26/26 | 25/29 | 29/29 |

Both systems were scored against the same source-fact checklist and retrieved passages for each matched report. Claim support is the share of written claims the judge marked as supported. The omission counts cover the checklist facts. ADK improved claim support by **0.27 percentage points** on the original pairs and **0.01 points** after retries, using unrounded rates. The comparison **missed the 15-percentage-point faithfulness improvement target**. On the 29 matched pairs, ADK met the grade-8 target on four more answers. Across all 50 reports, baseline returned 11 more final answers than ADK.

## Baseline without MedlinePlus

We selected 10 of the 29 scored pairs before generating new answers, using the source reports’ text-complexity categories and a fixed random seed. The no-retrieval baseline used the same Gemini model, prompt, and source reports with empty retrieval context. Each answer was judged using the evidence supplied to its generator. All 10 new answers received valid scores.

| Measure on the same 10 reports | Baseline with MedlinePlus | Baseline without MedlinePlus | ADK with MedlinePlus |
| --- | ---: | ---: | ---: |
| Supported patient claims | 345/346 | 344/344 | 311/311 |
| Supported general background claims | 10/12 | 0/1 | 68/72 |
| Key facts fully omitted | 0/30 | 0/30 | 0/30 |
| Answers at grade 8 or below | 9/10 | 8/10 | 10/10 |

On this sample, the baseline supplied more supported general background with MedlinePlus, and patient-claim support was near the ceiling in both versions. This pilot offers little evidence that retrieval explains the baseline’s high patient-claim support on these reports.
