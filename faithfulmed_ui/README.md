# FaithfulMed presentation UI

A local Gradio page for the existing ADK pipeline. Paste a report or select a
frozen MTSamples example, then choose **Simplify report**. The page shows stage
progress, an explanation or clearly labeled review draft, source passages,
extracted facts, readability, and verification/repair details.

## Run on Rafi's computer

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m faithfulmed_ui.app
```

Open **http://127.0.0.1:7860** and leave the terminal running. Stop with Ctrl+C.
If the port is busy, use `--port 7861` and open that port instead.

## Setup on another computer

Use the existing Python 3.11+ virtual environment, or create one with
`python -m venv .venv`. From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install -r faithfulmed_ui/requirements.txt
.\.venv\Scripts\python.exe -m nltk.downloader cmudict
.\.venv\Scripts\python.exe -m faithfulmed_ui.app
```

Live mode uses the same root `.env`, generation-model setting, and Gemini Chroma
index as [ADK Web](../faithfulmed_demo/README.md). See the
[index download instructions](../data_pipeline/GEMINI_MEDLINEPLUS.md). The key
stays in the local Python process and is never an input field in the page.
Restart the server after changing `.env`.

The example selector reads `data/curated_baseline/mtsamples_curated_50.csv`.
It verifies the source IDs against the freeze manifest and text hashes against
the review annotations. The CSV is local data; Git does not distribute it.
Without it, the synthetic example and pasted reports still work. The UI never
changes the frozen reports. Source caveats appear below the example selector.

## Presenting the demo

1. Open **Demo settings** and select **Scripted repair walkthrough** for a repeatable, no-API example. It
   uses the fixed chest-pain report and demonstrates removal of an intentionally
   unsupported claim, then one readability rewrite. In **Engineering view**, expand the entries
   for both Verifier rechecks and the final readability score.
2. Select **Live Gemini**, choose a report, and click **Simplify report** to run
   the real pipeline. Each click makes a fresh, isolated ADK session.
3. Start in **User view** to show the explanation and medical background sources.
   Exact report wording can have a separate **Report quote (exact wording)**
   shortcut to its source card. A shortcut requires a complete wording match
   to a quote actually present in the current report; it is navigation, not
   independent clinical validation. Paraphrases and unmatched text stay unlinked.
   MedlinePlus pages remain background sources, rather than being assigned to
   sentences through word overlap or a first-source fallback. Open the sources
   panel to inspect report-quote cards and retrieved background passages.
   Switch to **Engineering view** to show the seven workflow steps, execution
   timeline, extracted facts, readability, and **Checks & repairs**.
4. Explain the outcome: **Explanation ready** means this run's checks finished
   without unresolved findings. **Draft needs review** or **Draft needs simpler
   wording** preserves the draft and the reason. A stopped run has no final answer.

Both tabs display the same run. Switching tabs does not call Gemini again.
The scripted repair walkthrough pauses briefly after each operation for narration.
In Engineering view, the Extractor, MedlinePlus search, and Simplifier show
expandable inputs and outputs labeled **Scripted replay**. The highlighted
stage follows the run, and expanded entries stay open as the timeline updates.
In **Engineering view**, expand a timeline entry to inspect its recorded inputs,
outputs, elapsed time, and status. The labels distinguish Gemini model calls,
retrieval functions, local Python checks/edits, and scripted fixtures. A skipped
operation includes its reason; repair and readability rechecks appear separately.
The timeline records actual execution rather than treating every workflow step
as a separate model call. The saved-state panel contains the underlying trace.

The scripted modes always use the fixed synthetic note and disable custom input.
Once either walkthrough finishes, **Read this in another language** offers
prepared translations of the chest-pain explanation in the same five languages
as live mode. These translations load locally, without a Gemini call.
They do not silently replace failed live calls. Live mode uses the focused demo
query only for the unchanged synthetic note; other reports use the full report
as the retrieval query after Carlin's runner alignment was merged in PR #28.
Both baseline and ADK now default to top-k 3, and the Simplifier uses temperature 0.
The UI inherits those shared settings rather than defining a separate pipeline.

Reading grade uses the existing grade-8 check. A completed run or a readable
answer does not establish clinical accuracy. The overview's MedAESQA
evidence-support comparison reached 25/31 agreement (80.65%) and Cohen's kappa
0.609 in a retrospective run; see [the evaluation record](../evaluation/CALIBRATION.md).
Those numbers measure citation-support judgments, not the accuracy of this
live report check. Testing the live report Verifier against new human report
labels is an optional validation study, not another overview requirement.
Trying a frozen report in this UI is exploratory, not a saved benchmark run.

In live mode, the final stage can try at most two readability rewrites after clinical
checks are clear. Each candidate goes through the Verifier again before acceptance.
**Checks & repairs** shows before/after grades and whether each rewrite was accepted;
the raw trace retains the candidate and recheck findings. Unresolved clinical findings
block rewriting, and failed or still-difficult drafts are not released as final answers.
Restart the UI server to load this updated workflow.

## Implementation and verification

- `app.py`: Gradio inputs, streaming output updates, and local launcher.
- `pipeline.py`: calls `faithfulmed_demo.agent.build_agent()` through ADK Runner;
  each request has a fresh agent and memory-only session that is removed afterward.
- `presentation.py`: displays existing state fields without changing scoring.
- `examples.py`: loads optional frozen examples and source caveats.
- `style.css`: local styles; no externally hosted fonts or assets.
- `../faithfulmed_demo/execution_trace.py`: records workflow and operation events
  for both the ADK run and the Gradio engineering timeline.

The page queues one run at a time to limit overlapping Gemini requests. It
disables report controls during execution, clears prior results on each run,
and has a ten-minute timeout. A timed-out request may still finish an already
dispatched service call; its output is not released as a new final answer.
The server binds to localhost, does not create a public Gradio share link, and
does not save reports/results to disk. Credentials and Git files are blocked
from Gradio's file-serving routes. Public hosting/authentication is future work.

Run the offline checks:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_ui.py -v
```

For the execution timeline and related pipeline checks:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_engineering_view.py tests/test_ui.py tests/test_adk_demo.py tests/test_readability_rewrite.py -q
```

These cover actual offline ADK execution, bounded repair/recheck, isolated
requests, failure/review display, and missing-data behavior. They do not make
Gemini calls. Gradio's [streaming outputs](https://www.gradio.app/guides/streaming-outputs)
and [Blocks API](https://www.gradio.app/docs/gradio/blocks) describe the interface
mechanisms used here.
