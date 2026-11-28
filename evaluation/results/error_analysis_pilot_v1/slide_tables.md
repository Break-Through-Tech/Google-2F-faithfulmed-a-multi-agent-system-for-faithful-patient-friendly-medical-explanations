# Error analysis — slide tables

Counts use each row's primary (first) tag, so they add up (counts_primary_type.csv). Cells read baseline / adk:full where both are present.

## 1. Errors by content type and category

| content type (primary tag) — baseline / adk:full | missing | partial | distorted | unsupported_patient | unsupported_background |
|---|---|---|---|---|---|
| source_conflict | 0 / 0 | 1 / 4 | 0 / 0 | 0 / 0 | 0 / 0 |
| laterality | 0 / 0 | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 0 |
| lab_or_measurement | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 2 |
| follow_up | 0 / 1 | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 0 |
| procedure | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 1 / 1 |
| diagnosis | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 1 |
| **total** | 0 / 1 | 1 / 6 | 0 / 0 | 0 / 0 | 1 / 4 |

_Denominators — baseline: 5 outputs (0 needs-review drafts), 53 key facts, 177 claims; adk:full: 5 outputs (1 needs-review drafts), 53 key facts, 168 claims. Drafts included. 13 of 13 rows here still use suggested (unreviewed) tags._

## 2. Where adk:full errors were caught or slipped through

| stage | row source | fixed_before_release | held_for_review | slipped_through | not_caught | total |
|---|---|---|---|---|---|---|
| no_trace | error in scored output | 0 | 3 | 8 | 0 | 11 |

_Stage is where a Verifier finding was raised; `not caught` means the Verifier ran but never matched it; `no_trace` means no saved trace, so no stage is claimed._

_Denominators — adk:full: 5 outputs (1 needs-review drafts), 53 key facts, 168 claims. Drafts included. 11 of 11 rows here still use suggested (unreviewed) tags._

