# FaithfulMed

FaithfulMed turns medical reports into plain-language explanations while preserving details such as test results, uncertainty, medication instructions, and follow-up. The Gradio app lets readers see the explanation and its sources. An engineering view shows which steps ran, what they received, and how they handled issues.

Built for the Google 2F challenge in Break Through Tech AI Studio, Fall 2026. FaithfulMed is a research prototype evaluated with public and synthetic examples.

## Team and contributions

| Team member | GitHub | Contributions |
| --- | --- | --- |
| Ruhma Arshad | [@ruhma-a](https://github.com/ruhma-a) | Explored and cleaned MedlinePlus data, developed the Simplifier and its prompts, summarized five-report clinical scoring, and contributed to the UI’s evidence links. |
| Vaibhavi Srivastava | [@vai67](https://github.com/vai67) | Built the clinical Extractor, improved how it captured facts and source quotes, and helped deliver translation, read-aloud, and sentence-level evidence in the UI. |
| Sajib “Rafi” Hossain | [@rafihoss](https://github.com/rafihoss) | Curated and froze the 50-report evaluation set, built the Gemini/Chroma retrieval index, integrated the Verifier, and added verified readability rewrites. Reviewed the MedAESQA and BioACE papers to refine the citation-support rules and calibrated the judge against human labels. Ran and scored the 50-report baseline-versus-ADK comparison and a 10-report pilot to test the effect of MedlinePlus retrieval on the baseline. |
| Alicia Garcia | [@ag45566](https://github.com/ag45566) | Built the readability scorer and workflow integration, compared readability in the five-report pilot, and contributed evaluation tooling and the no-readability variant. |
| Zurabi Kochiashvili | [@Zurab1K](https://github.com/Zurab1K) | Built the single-Gemini baseline with retrieval, documented the task specification, and implemented and tested the Refiner’s source-backed edits. |
| Carlin Verano | [@carlinnv](https://github.com/carlinnv) | Built the initial ADK workflow, including Intake and QuoteCheck, and drafted the success rubric. Developed the resumable paired comparison runner and ablation variants and added tooling to analyze errors by report type and stage. |
| Jenna Hunte | [@jehunte](https://github.com/jehunte) | Break Through Tech Coach |

## Run the demo

Clone the repository and run these commands from its root with Python 3.11 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r faithfulmed_ui/requirements.txt
.\.venv\Scripts\python.exe -m nltk.downloader cmudict
.\.venv\Scripts\python.exe -m faithfulmed_ui.app
```

On macOS or Linux, use `.venv/bin/python` for the last three commands. Open [the local app](http://127.0.0.1:7860).

- **Scripted repair walkthrough.** Under **Demo settings**, select this mode and click **Simplify report**. The synthetic chest-pain example shows one factual repair and one readability rewrite, with a Verifier recheck after each. It runs without a Gemini key or retrieval index. Open **Engineering view** to inspect the scripted inputs and outputs.
- **Live Gemini.** Set `GEMINI_API_KEY` in a local `.env` file at the repository root and install the shared MedlinePlus index. Then select **Live Gemini** and use a public or synthetic report. [Index setup](data_pipeline/GEMINI_MEDLINEPLUS.md)

The [Gradio guide](faithfulmed_ui/README.md) covers the User view, evidence links, and translation and read-aloud options. The [ADK Web guide](faithfulmed_demo/README.md) covers the developer demo, and the [evaluation guide](evaluation/RUNNING_COMPARISONS.md) explains how to reproduce paired runs.

## Data and exploratory analysis

| Dataset | How we used it |
| --- | --- |
| MTSamples | We explored 4,999 sample transcriptions and retained 2,218 after cleaning. We looked at report length, specialty, structure, and whether there was enough meaningful content to test preservation of details such as medications, findings, and follow-up. We froze 50 reports, including 48 medium-length reports of 295–528 words and two documented Allergy/Immunology exceptions. Fixing the report IDs and text gave both systems the same inputs. [EDA notebook](EDAs/mtsamples_eda.ipynb) · [Selection and freeze record](data/curated_baseline/README.md) |
| MedlinePlus | The EDA documented topic structure and how to clean and parse it for search. We split 1,979 topics into 6,883 passages, retained their source URLs, and indexed Gemini embeddings in Chroma for retrieval of general health background. [EDA](data_pipeline/MedLineEDA.md) · [Index setup](data_pipeline/GEMINI_MEDLINEPLUS.md) |
| MedAESQA | We reviewed existing human evidence-support labels and how the dataset defines citation support. Those labels gave us a reference for comparing Gemini’s citation judgments with human judgments. [EDA](EDAs/MedAESQA/README.md) · [Calibration report](evaluation/CALIBRATION.md) |

## Architecture

Google’s Agent Development Kit (ADK) runs the workflow. Gemini handles extraction, drafting, and verification. Local Python handles source-quote checks, targeted edits, and readability scoring.

1. **Intake, Extractor, and QuoteCheck** receive the report, extract facts with source quotes, and check that those quotes appear in the report.
2. **Simplifier** drafts the explanation. It uses the report for patient-specific details and retrieved MedlinePlus passages for general background.
3. **Verifier and Refiner** check for unsupported claims, changed facts, and important omissions. When the report supports a targeted edit, the Refiner applies it and sends the revised draft back to the Verifier.
4. **Readability** measures the Flesch–Kincaid grade level, an estimate of reading difficulty. When a draft exceeds grade 8, the workflow can simplify the wording, verify the revised facts, and score it again. A draft with problems that remain after the allowed attempts is held for review.

For comparison, the **baseline** uses one Gemini call to write the explanation. Both systems used Gemini 3.8 Flash and the same retrieval configuration in the main comparison. [Baseline design](baseline/README.md) · [Architecture decisions](docs/adr/README.md)

## Results

### Report simplification

Both systems attempted the same 50 reports. The baseline released 45 answers and the ADK workflow released 34. ADK held 4 drafts for review. The paired quality comparison uses 29 reports for which both systems released answers, retrieval matched, and scoring succeeded.

| Measure on those 29 reports | Single-Gemini baseline | Full ADK workflow |
| --- | ---: | ---: |
| Answers at grade 8 or below | 25/29 | 29/29 |
| Claims marked supported by the evaluator | 1,026/1,039 (98.75%) | 1,034/1,047 (98.76%) |
| Answers flagged for a clinically meaningful unsupported claim | 1/29 | 0/29 |

The full workflow reached the reading target on four more paired answers. The **0.01 percentage-point gain** in supported claims fell short of the **15-point target**. In a separate 10-report pilot, the baseline’s patient-claim support stayed near 100% both with and without MedlinePlus. With retrieval, the baseline included more supported general background. [50-report comparison and retrieval pilot](evaluation/FULL_50_GENERATION.md)

### Citation-support calibration

Our final **retrospective** comparison on 31 previously reviewed MedAESQA cases reached **80.65% agreement (25/31)** and **Cohen’s κ = 0.609**. Cohen’s κ measures agreement after accounting for how much agreement would be expected by chance. This run met the project’s numeric targets of at least 80% agreement and κ of 0.60. The original judge scored 74.2% agreement and κ of 0.498 on the same cases. These scores measure agreement with human labels on citation support. [Calibration report](evaluation/CALIBRATION.md)

### Ablation pilot

We ran and scored five reports with the baseline, the full workflow, and four variants. Each variant removed one part: readability rewriting, extraction, retrieval, or the Verifier–Refiner pair. The pilot was designed to show what each part contributes to quality, readability, and runtime. [Comparison runner guide](evaluation/RUNNING_COMPARISONS.md) · [Ablation table script](ablation_table.py)

## Next steps

- Investigate why generation failed or drafts were held, and report the release rate alongside quality scores in future comparisons.
- Expand the ablation pilot across more report types and compare model backends using the same inputs and scoring rules.
- Have bilingual reviewers assess whether translated explanations preserve clinical meaning.

---

## License

Licensing information for FaithfulMed will be posted here once finalized. Third-party datasets and source materials remain subject to their respective terms.

---

## References

- [Challenge overview and success criteria](Challenge-Project-Overview.md)
- [MedAESQA and BioACE references and how they informed the citation policy](evaluation/CALIBRATION.md)
- [Data and retrieval documentation](data/README.md)

## Acknowledgments

Thank you to our challenge advisor, **Samaneh Kazemi Nafchi**, for volunteering her time and sharing scoring examples that helped us distinguish unsupported claims from missing facts. Her advice also helped us focus our ablation pilot and put accuracy first when weighing readability and speed. Thank you to **Jenna Hunte** for coaching us through the project and helping us present the workflow clearly, and to **Google** and **Break Through Tech AI Studio** for the opportunity.
