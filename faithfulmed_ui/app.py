"""Gradio presentation layer; launch with python -m faithfulmed_ui.app."""

import argparse
import asyncio

from faithfulmed_demo.translation import LANGUAGES, translate_explanation, translation_blocker
from faithfulmed_demo.evidence_attribution import attribute_explanation
from pathlib import Path

import gradio as gr

from faithfulmed_demo.config import ROOT
from faithfulmed_demo.fixtures import SOURCE
from .examples import BUILTIN, load_examples
from .accessibility import READ_ALOUD_JS, STOP_SPEECH_JS
from .pipeline import LIVE, MODES, REPAIR, Snapshot, stream_run
from .presentation import (answer_markdown, checks_markdown, facts_rows, metrics_html,
                           progress_html, sources_html, status_html, trace_state, engineering_html, sentence_evidence_markdown)

CSS = Path(__file__).with_name("style.css").read_text(encoding="utf-8")

KEEP_TIMELINE_ENTRIES_OPEN = """
const openRows = new Set();
let runKey;
element.addEventListener('toggle', (event) => {
    const row = event.target;
    if (!row.matches('details[data-trace-row]') || !element.contains(row)) return;
    if (row.open) openRows.add(row.dataset.traceRow);
    else openRows.delete(row.dataset.traceRow);
}, true);
watch('value', () => {
    const timeline = element.querySelector('[data-trace-run]');
    const nextRun = timeline?.dataset.traceRun;
    if (nextRun !== runKey) {
        openRows.clear();
        runKey = nextRun;
    }
    timeline?.querySelectorAll('details[data-trace-row]').forEach((row) => {
        if (openRows.has(row.dataset.traceRow)) row.open = true;
    });
});
"""


def presentation_theme():
    """Keep this light presentation readable when Gradio detects dark mode."""
    theme = gr.themes.Soft(primary_hue="emerald", neutral_hue="slate",
                           font=["Segoe UI", "Arial", "sans-serif"])
    tokens = theme.to_dict()["theme"]
    # Match the whole component palette, including inputs, menus, tables and
    # JSON details, rather than fixing only the currently visible text.
    return theme.set(**{name: tokens[name[:-5]] for name in tokens
                        if name.endswith("_dark") and name[:-5] in tokens})


def build_ui():
    examples, availability = load_examples()
    idle = Snapshot(active="")
    with gr.Blocks(title="FaithfulMed · Medical reports, made clearer", analytics_enabled=False) as app:
        gr.HTML('''<header class="masthead"><a class="brand" href="#">FaithfulMed</a></header>
            <section class="intro"><p class="eyebrow">UNDERSTAND YOUR MEDICAL REPORT</p>
            <h1>Clearer words.<br><span>The same important facts.</span></h1>
            <p>Turn a medical report into a plain-language explanation, with source references and visible checks.</p></section>''')
        run_state = gr.State({})
        with gr.Column(elem_id="workspace"):
            with gr.Column(scale=5, min_width=320, elem_id="input-panel"):
                gr.Markdown("## 1. Choose a report\nPaste a sample report, or explore one of the examples below.")
                with gr.Accordion('Demo settings',open=False):
                    mode = gr.Radio(choices=list(MODES), value=LIVE, label="Run mode", elem_id="run-mode")
                    mode_note = gr.Markdown("Uses Gemini and your local MedlinePlus index. Use public or synthetic reports for this demo.", elem_classes="muted")
                example = gr.Dropdown(choices=list(examples), value=BUILTIN, label="Load an example", filterable=True)
                example_note = gr.Markdown(examples[BUILTIN]["note"], elem_classes="muted")
                report = gr.Textbox(value=SOURCE, label="Medical report", lines=13, max_lines=20,
                                    placeholder="Paste the report here…", elem_id="report-input")
                run_button = gr.Button("Simplify report →", variant="primary", size="lg", elem_id="run-button")
                gr.Markdown(availability, elem_classes="muted")
            with gr.Column(scale=7, min_width=320, elem_id="results-panel"):
                gr.Markdown("## 2. Read the explanation\nFollow the checks, then explore the result and its supporting evidence.")
                status = gr.HTML('<div class="result-status idle"><span class="status-dot"></span><div><strong>Ready when you are</strong><p>Choose a report and select Simplify report.</p></div></div>')
                with gr.Tabs():
                    with gr.Tab("User view"):
                        answer = gr.Markdown("Your explanation will appear here when the checks finish.",
                                             elem_id="explanation", buttons=["copy"], sanitize_html=True)
                        with gr.Row():
                            read_english = gr.Button('Read English aloud', size='sm')
                            stop_english = gr.Button('Stop audio', size='sm')
                        with gr.Accordion('Read this in another language', open=False):
                            gr.Markdown('Translate a completed explanation. The English text and its sources stay available.')
                            language = gr.Dropdown(choices=list(LANGUAGES), value='Spanish', label='Translation language')
                            translate_button = gr.Button('Translate explanation', interactive=False)
                            translation_note = gr.Markdown('Complete a report first.')
                            translated = gr.Markdown('', sanitize_html=True)
                            with gr.Row():
                                read_translated = gr.Button('Read translation aloud', size='sm')
                                stop_translated = gr.Button('Stop audio', size='sm')
                            gr.Markdown('Read aloud uses an available browser/device voice. Language support varies.')
                        with gr.Accordion('Sentence-by-sentence evidence', open=False):
                            link_button = gr.Button('Suggest evidence links', interactive=False)
                            sentence_evidence = gr.Markdown('Run a live report first.', sanitize_html=True)
                        with gr.Accordion('Medical background sources',open=False):
                            sources = gr.HTML(sources_html({}))
                        gr.Markdown('Check pending results and follow-up instructions in your explanation. If the result needs review, use the original report and ask your care team for clarification.',elem_classes='muted')
                    with gr.Tab("Engineering view"):
                        gr.Markdown('### Execution timeline\nExpand an entry to see its inputs and outputs. Scripted replays show prepared responses in the same format as live calls.')
                        progress = gr.HTML(progress_html(idle))
                        timeline = gr.HTML(engineering_html({}), js_on_load=KEEP_TIMELINE_ENTRIES_OPEN)
                        metrics = gr.HTML(metrics_html(idle))
                        gr.Markdown("### Facts from the original report")
                        facts = gr.Dataframe(headers=["Fact", "Assertion", "Exact source quote"],
                                             datatype=["str", "str", "str"], value=[], interactive=False, wrap=True)
                        gr.Markdown('### Checks and repairs')
                        checks = gr.Markdown(checks_markdown({}), sanitize_html=True)
                        with gr.Accordion("Inspect the saved workflow fields", open=False):
                            trace = gr.JSON(value={}, label="Current run")
                gr.Markdown("Research prototype. A completed check does not establish clinical accuracy.", elem_classes="result-footnote")
        gr.HTML('<footer class="page-footer"><span>FaithfulMed · Google 2F / Break Through Tech</span><span>From source report to a clearer explanation.</span></footer>')

        view_components = [status, progress, metrics, answer, sources, facts, checks, trace, timeline]

        def reset_outputs():
            return ('<div class="result-status idle"><span class="status-dot"></span><div><strong>Ready when you are</strong><p>Run the pipeline to check the selected report.</p></div></div>',
                    progress_html(idle), metrics_html(idle), "Your explanation will appear here when the checks finish.",
                    sources_html({}), [], checks_markdown({}), {}, engineering_html({}), {},
                    gr.Button(interactive=False), 'Complete a report first.', '',
                    gr.Button(interactive=False), 'Run a live report first.')

        def select_example(choice):
            item = examples.get(choice)
            if item is None:
                return (gr.skip(), "Paste your own sample report.", *reset_outputs())
            return (item["text"], item["note"], *reset_outputs())

        reset_components = [*view_components, run_state, translate_button, translation_note, translated, link_button, sentence_evidence]
        example.change(select_example, [example], [report, example_note, *reset_components], js="(x) => { if (window.speechSynthesis) window.speechSynthesis.cancel(); return x; }", queue=False, api_visibility="private")

        def select_mode(value):
            live = value == LIVE
            note = ("Uses Gemini and your local MedlinePlus index. Use public or synthetic reports for this demo." if live else
                    "Scripted example only: fixed chest-pain text, no Gemini calls or database search. The repair walkthrough shows one fact repair and one readability rewrite, each rechecked.")
            if value == REPAIR:
                note += " The timeline pauses briefly after each operation."
            return (gr.Dropdown(value=BUILTIN, interactive=live), gr.Textbox(value=SOURCE, interactive=live),
                    examples[BUILTIN]["note"], note, *reset_outputs())

        mode.change(select_mode, [mode], [example, report, example_note, mode_note, *reset_components], queue=False, api_visibility="private")

        def report_edited(text):
            for item in examples.values():
                if item["text"] == text:
                    return (item["note"], *reset_outputs())
            return ("Custom report. The pipeline will use the text currently in this box.", *reset_outputs())

        report.input(report_edited, [report], [example_note, *reset_components], js="(x) => { if (window.speechSynthesis) window.speechSynthesis.cancel(); return x; }", queue=False, api_visibility="private")

        async def run_report(text, selected_mode):
            async for view in stream_run(text, selected_mode, replay_step_delay=3):
                unlocked = view.finished
                live = selected_mode == LIVE
                blocker = translation_blocker(view.state)
                can_translate = unlocked and not blocker
                yield (status_html(view), progress_html(view), metrics_html(view), answer_markdown(view),
                       sources_html(view.state), facts_rows(view.state), checks_markdown(view.state), trace_state(view.state), engineering_html(view.state),
                       gr.Button(interactive=unlocked, value="Run again →" if unlocked else "Processing report…"),
                       gr.Radio(interactive=unlocked), gr.Dropdown(interactive=unlocked and live),
                       gr.Textbox(interactive=unlocked and live),
                       view.state if unlocked else {},
                       gr.Button(interactive=can_translate),
                       'Choose a language to translate the explanation.' if can_translate else
                       blocker if unlocked else 'Complete a report first.', '',
                       gr.Button(interactive=unlocked and live and view.state.get('run_status') == 'complete'), 'Run a live report first.' if not unlocked else 'Select Suggest evidence links to inspect each explanation block.')

        run_button.click(run_report, [report, mode],
                         [*view_components, run_button, mode, example, report, run_state, translate_button, translation_note, translated, link_button, sentence_evidence],
                         concurrency_limit=1, concurrency_id="faithfulmed", trigger_mode="once",
                         show_progress="minimal", api_name="simplify", api_visibility="private")
        async def translate_current(state, choice, current_report):
            # Lock the inputs during translation so an old translation cannot
            # be displayed under a different report. No source or error body is logged.
            yield ('Checking translation…', '', *[gr.update(interactive=False) for _ in range(6)])
            note, text = 'Translation needs review. The English explanation is unchanged.', ''
            try:
                if state.get('source_report', '').strip() != current_report.strip():
                    raise ValueError('Run the current report before translating.')
                result = await asyncio.wait_for(asyncio.to_thread(translate_explanation, state, choice), timeout=150)
                if result.status in ('automated_checks_passed', 'scripted'):
                    note, text = result.notice, result.text
                else:
                    note += ' Automated integrity or meaning checks did not clear the candidate.'
            except ValueError:
                note = translation_blocker(state) or 'Complete the current report before translating.'
            except TimeoutError:
                note = 'Translation timed out. Try again later.'
            except Exception:
                note = 'The translation service failed. Try again later. The English explanation is unchanged.'
            live = state.get('mode') == 'live'
            yield (note, text, gr.update(interactive=True), gr.update(interactive=live),
                   gr.update(interactive=live), gr.update(interactive=True), gr.update(interactive=True),
                   gr.update(interactive=not translation_blocker(state)))

        translate_button.click(translate_current, [run_state, language, report],
            [translation_note, translated, run_button, report, example, mode, language, translate_button],
            concurrency_limit=1, concurrency_id='faithfulmed', trigger_mode='once',
            api_name='translate', api_visibility='private', show_progress='minimal')
        async def link_current(state, current_report):
            yield ('Mapping source spans…', *[gr.update(interactive=False) for _ in range(6)])
            text='Evidence associations are unavailable. Existing source references remain available.'
            try:
                if state.get('source_report','').strip()!=current_report.strip():
                    raise ValueError('Changed report.')
                result=await asyncio.wait_for(asyncio.to_thread(attribute_explanation,state),timeout=75)
                text=sentence_evidence_markdown(result)
            except Exception:
                pass  # Provider responses can contain source text or credentials.
            yield (text, *[gr.update(interactive=True) for _ in range(6)])

        link_button.click(link_current, [run_state, report],
            [sentence_evidence, run_button, report, example, mode, translate_button, link_button],
            concurrency_limit=1, concurrency_id='faithfulmed', trigger_mode='once',
            api_name='evidence', api_visibility='private', show_progress='minimal')
        read_english.click(fn=None, inputs=[answer], js=READ_ALOUD_JS, queue=False)
        read_translated.click(fn=None, inputs=[translated, language], js=READ_ALOUD_JS, queue=False)
        stop_english.click(fn=None, js=STOP_SPEECH_JS, queue=False)
        stop_translated.click(fn=None, js=STOP_SPEECH_JS, queue=False)
        language.change(lambda: ('Select Translate explanation to use this language.', ''),
                        outputs=[translation_note, translated], queue=False, api_visibility='private')
    return app.queue(max_size=8, default_concurrency_limit=1)


def main():
    parser = argparse.ArgumentParser(description="Run the local FaithfulMed presentation UI.")
    parser.add_argument("--port", type=int, default=7860)
    args = parser.parse_args()
    build_ui().launch(server_name="127.0.0.1", server_port=args.port, share=False, show_error=False,
                      theme=presentation_theme(),
                      css=CSS, footer_links=[], run_history=False,
                      blocked_paths=[str(ROOT / ".env"), str(ROOT / ".git")])


if __name__ == "__main__":
    main()
