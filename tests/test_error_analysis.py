"""Offline checks for the issue #35 error analysis; nothing here calls an API."""

import csv
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from evaluation import error_analysis as ea

PILOT = ea.ROOT / "evaluation/pilot_comparison_v2_summary.json"
NOT_RUN = {"issues": [], "supported_examples": [], "scope": "not run (no_verifier_refiner variant)"}
ASPIRIN = "Take aspirin 81 mg daily."


def read_items(folder):
    with (Path(folder) / "items.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def by_id(rows):
    return {row["item_id"]: row for row in rows}


class Fixture:
    """One ADK run: a results file with a trace, a scored record and a key-facts folder."""

    def __init__(self, folder, *, variant="full", state=None, coverage=(), claims=(), output=None,
                 output_kind="final", error=None, assessment=True):
        self.folder = Path(folder)
        key = f"1|adk|test-model|{variant}"
        (self.folder / "traces").mkdir(parents=True, exist_ok=True)
        record = {"record_key": key, "source_row_id": 1, "system": "adk", "variant": variant,
                  "trace_path": "traces/row1.json" if state is not None else None,
                  "error": {"message": error} if error else None}
        if state is not None:
            (self.folder / "traces/row1.json").write_text(json.dumps({"state": state}), encoding="utf-8")
        self.results = self.folder / "results.json"
        self.results.write_text(json.dumps({"records": [record]}), encoding="utf-8")
        scored = {"case_id": "source-row-1", "system": "adk", "source_row_id": 1, "output_kind": output_kind,
                  "generation_run_id": key,
                  "output": output if output is not None else (state or {}).get("final_answer", ""),
                  "assessment": {"claims": list(claims), "key_fact_coverage": list(coverage)} if assessment else None,
                  "status": "scored" if assessment else "generation_failed"}
        self.scored = self.folder / "scored.json"
        self.scored.write_text(json.dumps({"records": [scored]}), encoding="utf-8")
        self.facts = self.folder / "facts"
        self.facts.mkdir(exist_ok=True)
        (self.facts / "source_row_1.json").write_text(json.dumps({"source_row_id": 1, "key_facts": [
            {"id": "R1-K01", "text": "Take aspirin 81 mg every day.", "source_quote": ASPIRIN},
            {"id": "R1-K02", "text": "Return to clinic in two weeks.", "source_quote": "Return in 2 weeks."}]}),
            encoding="utf-8")

    def run(self, name="out", **kwargs):
        out = self.folder / name
        summary, _ = ea.analyze([self.scored], out, results_paths=[self.results], key_facts=None,
                                key_facts_dir=self.facts, **kwargs)
        return summary, by_id(read_items(out))


def state(**updates):
    base = {"variant": "full", "draft": "", "verdict": {"issues": []}, "refinement_history": [],
            "readability_history": [], "final_answer": "", "revised_draft": "", "atoms": [],
            "stage_modes": {}, "execution_trace": []}
    return {**base, **updates}


def fact(fact_id, status, detail=""):
    return {"fact_id": fact_id, "status": status, "claim_ids": [], "missing_detail": detail, "reason": "Test."}


def claim(claim_id, quote, *, scope="patient", support="unsupported", distortions=()):
    return {"id": claim_id, "text": quote, "output_quote": quote, "scope": scope, "support": support,
            "is_addition": True, "distortion_types": list(distortions), "clinically_meaningful": True,
            "reason": "Test.", "evidence": []}


class TempCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)


class PilotTests(TempCase):
    """The committed pilot, without traces."""

    def setUp(self):
        super().setUp()
        self.out = self.folder / "pilot"
        self.summary, _ = ea.analyze([PILOT], self.out)
        self.rows = read_items(self.out)

    def test_reproduces_the_111_items(self):
        self.assertEqual(len(self.rows), 111)
        facts = [r for r in self.rows if r["item_kind"] == "key_fact"]
        claims = [r for r in self.rows if r["item_kind"] == "claim"]
        self.assertEqual(len(facts), 106)
        self.assertEqual(Counter(r["category"] for r in facts), {"covered": 98, "partial": 7, "missing": 1})
        self.assertEqual(len(claims), 5)
        self.assertEqual({r["category"] for r in claims}, {"unsupported_background"})
        self.assertEqual(sum(r["system"] == "adk:full" for r in claims), 4)
        self.assertEqual(self.summary["item_count"], 111)

    def test_adk_stage_columns_are_no_trace(self):
        for row in self.rows:
            if row["system"] == "adk:full":
                self.assertEqual((row["caught_at"], row["edited_at"], row["confidence"]),
                                 ("no_trace", "no_trace", "no_trace"), row["item_id"])
                self.assertEqual(row["appeared_at"], "no_trace")
            else:
                self.assertEqual(row["system"], "baseline")
                self.assertEqual(row["confidence"], "single_call")

    def test_worked_case_tags(self):
        rows = by_id(self.rows)
        k06 = rows["source-row-4998|adk:full|key_fact|R4998-K06"]
        self.assertEqual(k06["category"], "missing")
        self.assertIn("follow_up", k06["suggested_tags"].split(";"))
        k04 = rows["source-row-3808|baseline|key_fact|R3808-K04"]
        self.assertEqual(k04["category"], "partial")
        self.assertIn("source_conflict", k04["suggested_tags"].split(";"))
        self.assertIn("source_conflict=", k04["tag_source"])

    def test_a_fact_gets_the_same_suggested_tags_for_every_system(self):
        tags = {}
        for row in self.rows:
            if row["item_kind"] == "key_fact":
                tags.setdefault(row["fact_id"], set()).add(row["suggested_tags"])
        self.assertEqual({fact: found for fact, found in tags.items() if len(found) > 1}, {})

    def test_outputs_are_written_and_drafts_are_kept(self):
        names = {p.name for p in self.out.iterdir()}
        self.assertEqual(names, {"items.csv", "counts_type_category_stage.csv", "counts_primary_type.csv",
                                 "rates_by_type.csv", "catches_by_stage.csv", "slide_tables.md", "summary.json"})
        drafts = [r for r in self.rows if r["output_kind"] == "draft"]
        self.assertTrue(drafts)
        self.assertTrue(all(r["outcome"] in ("", "held_for_review") for r in drafts))
        primary = sum(row["n"] for row in self.summary["counts_primary_type"])
        self.assertEqual(primary, 111)
        self.assertIn("Drafts included", (self.out / "slide_tables.md").read_text(encoding="utf-8"))
        self.assertIn(ea.relative(PILOT), self.summary["inputs"])

    def test_released_only_drops_drafts_from_counts_but_not_the_worksheet(self):
        out = self.folder / "released"
        summary, _ = ea.analyze([PILOT], out, released_only=True)
        self.assertEqual(len(read_items(out)), 111)
        drafts = sum(r["output_kind"] == "draft" for r in self.rows)
        self.assertEqual(sum(row["n"] for row in summary["counts_primary_type"]), 111 - drafts)
        self.assertIn("excluded (--released-only)", (out / "slide_tables.md").read_text(encoding="utf-8"))

    def test_rerun_gives_the_same_item_ids(self):
        out = self.folder / "again"
        ea.analyze([PILOT], out)
        self.assertEqual([r["item_id"] for r in read_items(out)], [r["item_id"] for r in self.rows])


class TraceTests(TempCase):
    def test_omission_caught_by_verifier_and_appended_by_refiner(self):
        fixed = "You had chest pain. " + ASPIRIN
        omission = {"category": "omission", "claim": "", "replacement": ASPIRIN, "source_quote": ASPIRIN,
                    "reason": "Aspirin plan missing."}
        trace = state(draft="You had chest pain.", verdict={"issues": [omission]},
                      refinement_history=[{"round": 1, "revised_draft": fixed, "verdict": {"issues": []}}],
                      final_answer=fixed, revised_draft=fixed,
                      atoms=[{"text": "Aspirin daily.", "type": "medication", "assertion": "affirmed",
                              "source_quote": ASPIRIN}])
        _, rows = Fixture(self.folder, state=trace, coverage=[fact("R1-K01", "covered")]).run()
        issue = rows["source-row-1|adk:full|verifier_issue|Verifier#1"]
        self.assertEqual(issue["category"], "verifier_issue_omission")
        self.assertEqual((issue["caught_at"], issue["edited_at"], issue["outcome"]),
                         ("Verifier", "Refiner round 1", "fixed_before_release"))
        self.assertIn("Refiner r1: appended", issue["stage_evidence"])
        self.assertEqual(issue["confidence"], "trace")
        key_fact = rows["source-row-1|adk:full|key_fact|R1-K01"]
        self.assertEqual((key_fact["caught_at"], key_fact["edited_at"], key_fact["outcome"]),
                         ("Verifier", "Refiner round 1", "fixed_before_release"))
        self.assertEqual(key_fact["extractor_captured"], "yes")
        self.assertIn("medication_dose=atom:medication", key_fact["tag_source"])

    def test_readability_rewrite_introduces_a_claim_that_slips_through(self):
        added = "You will need surgery next week."
        final = "Your scan was normal. " + added
        trace = state(draft="Your scan was normal.", final_answer=final, revised_draft=final,
                      readability_history=[{"round": 1, "candidate": final, "accepted": True,
                                            "verdict": {"issues": []}}])
        summary, rows = Fixture(self.folder, state=trace, claims=[claim("C1", added)]).run()
        row = rows["source-row-1|adk:full|claim|C1"]
        self.assertEqual(row["category"], "unsupported_patient")
        self.assertEqual((row["appeared_at"], row["edited_at"], row["outcome"]),
                         ("Readability round 1", "Readability round 1", "slipped_through"))
        self.assertEqual(row["caught_at"], "")
        self.assertEqual(row["confidence"], "trace")
        self.assertIn("Readability r1: appended", row["stage_evidence"])

    def test_no_verifier_refiner_reports_not_run(self):
        draft = "Your scan was normal. You have pneumonia."
        trace = state(variant="no_verifier_refiner", draft=draft, verdict=NOT_RUN, final_answer=draft,
                      revised_draft=draft, stage_modes={"Verifier": "not run (no_verifier_refiner variant)",
                                                        "Refiner": "not run (no_verifier_refiner variant)"})
        _, rows = Fixture(self.folder, variant="no_verifier_refiner", state=trace,
                          coverage=[fact("R1-K02", "missing")],
                          claims=[claim("C1", "You have pneumonia.")]).run()
        for item_id in ("source-row-1|adk:no_verifier_refiner|claim|C1",
                        "source-row-1|adk:no_verifier_refiner|key_fact|R1-K02"):
            self.assertEqual(rows[item_id]["caught_at"], "not run")
            self.assertEqual(rows[item_id]["outcome"], "not_caught")
            self.assertIn("Verifier: not run", rows[item_id]["stage_evidence"])
        self.assertFalse(any(r["item_kind"] == "verifier_issue" for r in rows.values()))

    def test_no_extractor_reports_not_run_with_and_without_a_trace(self):
        trace = state(variant="no_extractor", draft="Hello.", final_answer="Hello.",
                      stage_modes={"Extractor": "not run (no_extractor variant)"})
        _, rows = Fixture(self.folder, variant="no_extractor", state=trace,
                          coverage=[fact("R1-K01", "missing")]).run()
        self.assertEqual(rows["source-row-1|adk:no_extractor|key_fact|R1-K01"]["extractor_captured"], "not_run")
        _, rows = Fixture(self.folder / "notrace", variant="no_extractor", state=None, output="Hello.",
                          coverage=[fact("R1-K01", "missing")]).run()
        row = rows["source-row-1|adk:no_extractor|key_fact|R1-K01"]
        self.assertEqual((row["extractor_captured"], row["caught_at"], row["confidence"]),
                         ("not_run", "no_trace", "no_trace"))

    def test_extractor_without_a_matching_atom_is_no(self):
        trace = state(draft="Hello.", final_answer="Hello.",
                      atoms=[{"type": "symptom", "assertion": "affirmed", "source_quote": "Chest pain."}])
        _, rows = Fixture(self.folder, state=trace, coverage=[fact("R1-K01", "missing")]).run()
        row = rows["source-row-1|adk:full|key_fact|R1-K01"]
        self.assertEqual((row["extractor_captured"], row["caught_at"], row["outcome"]),
                         ("no", "", "slipped_through"))

    def test_held_draft_is_held_for_review(self):
        draft = "You have pneumonia."
        trace = state(draft=draft, revised_draft=draft, final_answer="",
                      verdict={"issues": [{"category": "unsupported", "claim": draft, "replacement": "",
                                           "source_quote": "", "reason": "Not in report."}]})
        _, rows = Fixture(self.folder, state=trace, output=draft, output_kind="draft",
                          claims=[claim("C1", draft)]).run()
        row = rows["source-row-1|adk:full|claim|C1"]
        self.assertEqual((row["caught_at"], row["outcome"], row["appeared_at"]),
                         ("Verifier", "held_for_review", "Simplifier draft"))
        self.assertEqual(rows["source-row-1|adk:full|verifier_issue|Verifier#1"]["outcome"], "held_for_review")

    def test_quote_check_failure_is_recorded(self):
        trace = state(execution_trace=[{"stage": "QuoteCheck", "name": "validate_source_quotes",
                                        "status": "failed", "error_type": "ValueError"}])
        summary, rows = Fixture(self.folder, state=trace, assessment=False,
                                error="QuoteCheck stopped: ValueError.").run()
        row = rows["source-row-1|adk:full|run_failure|QuoteCheck"]
        self.assertEqual((row["caught_at"], row["category"], row["outcome"]),
                         ("QuoteCheck", "quote_check_failure", "held_for_review"))
        self.assertEqual(summary["notes"]["unscored_outputs"], 1)
        self.assertEqual(summary["catches_by_stage"][0]["stage"], "QuoteCheck")

    def test_variant_comes_from_the_scored_record_without_results(self):
        records = [{"case_id": "c", "system": "adk", "variant": "no_retrieval", "source_row_id": 1,
                    "generation_run_id": "x", "output": "", "assessment": {"claims": [], "key_fact_coverage": []}}]
        path = self.folder / "scored.json"
        path.write_text(json.dumps(records), encoding="utf-8")
        summary, _ = ea.analyze([path], self.folder / "out")
        self.assertIn("adk:no_retrieval", summary["denominators"])


class ReviewTests(TempCase):
    def test_reviewed_tags_override_and_change_the_counts(self):
        first = self.folder / "first"
        before, _ = ea.analyze([PILOT], first)
        rows = read_items(first)
        target = next(r for r in rows if r["item_id"] == "source-row-4998|adk:full|key_fact|R4998-K06")
        target.update(reviewed_tags="allergy", reviewed_category="missing", reviewer="tester")
        reviewed = self.folder / "reviewed.csv"
        with reviewed.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=ea.COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        after, _ = ea.analyze([PILOT], self.folder / "second", reviewed=reviewed)
        self.assertEqual((before["unreviewed_rows"], after["unreviewed_rows"]), (111, 110))
        primary = lambda summary: {(r["system"], r["content_type"], r["category"]): r["n"]
                                   for r in summary["counts_primary_type"]}
        self.assertNotIn(("adk:full", "allergy", "missing"), primary(before))
        self.assertEqual(primary(after)[("adk:full", "allergy", "missing")], 1)
        saved = by_id(read_items(self.folder / "second"))["source-row-4998|adk:full|key_fact|R4998-K06"]
        self.assertEqual((saved["reviewed_tags"], saved["reviewer"]), ("allergy", "tester"))
        self.assertIn("follow_up", saved["suggested_tags"])
        slide = (self.folder / "second/slide_tables.md").read_text(encoding="utf-8")
        self.assertIn("12 of 13 rows here still use suggested", slide)

    def test_unknown_reviewed_tag_is_refused(self):
        reviewed = self.folder / "reviewed.csv"
        reviewed.write_text("item_id,reviewed_tags\nsource-row-4998|adk:full|key_fact|R4998-K06,made_up\n",
                            encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unknown reviewed tags"):
            ea.analyze([PILOT], self.folder / "out", reviewed=reviewed)


class RuleTests(TempCase):
    def setUp(self):
        super().setUp()
        self.tagger = ea.Tagger(json.loads(ea.TAGS_PATH.read_text(encoding="utf-8")))

    def tags(self, text, **kwargs):
        return self.tagger.suggest(text=text, **kwargs)[0]

    def test_distortion_types_map_to_tags(self):
        cases = {"negation": "negation", "certainty": "uncertainty", "laterality": "laterality",
                 "timing": "timing", "medication": "medication_dose"}
        for kind, tag in cases.items():
            with self.subTest(kind=kind):
                tags, source = self.tagger.suggest(text="", distortions=[kind])
                self.assertEqual(tags[0], tag)
                self.assertIn(f"distortion:{kind}", source)
        self.assertEqual(self.tags("Blood pressure 120/80.", distortions=["number_or_unit"])[0], "lab_or_measurement")
        self.assertEqual(self.tags("Aspirin 81 mg.", distortions=["number_or_unit"])[0], "medication_dose")

    def test_keyword_rules(self):
        cases = {"Take 2 tablets daily.": "medication_dose", "Mass in the left kidney.": "laterality",
                 "Patient denies chest pain.": "negation", "We will get the results next week.": "pending_results",
                 "Follow-up with cardiology.": "follow_up", "Findings are suspicious for infection.": "uncertainty",
                 "Hemoglobin was 8.8.": "lab_or_measurement"}
        for text, tag in cases.items():
            with self.subTest(text=text):
                self.assertIn(tag, self.tags(text))
        self.assertEqual(self.tags("Ok."), ["other"])

    def test_scope_and_conflict_notes(self):
        self.assertIn("general_background", self.tags("A CBC counts blood cells.", scope="general_background"))
        tags, source = self.tagger.suggest(text="Bladder status.", conflict_text="Did not explain the discrepancy.")
        self.assertEqual(tags[0], "source_conflict")
        self.assertIn("source_conflict=conflict_note", source)

    def test_quote_only_keywords_never_win_the_primary_tag(self):
        tags, source = self.tagger.suggest(text="No problems after discharge.", quote="Treated with corticosteroids.")
        self.assertEqual(tags[0], "follow_up")
        self.assertIn("medication_dose=keyword:quote", source)

    def test_fuzzy_match_and_threshold(self):
        self.assertTrue(ea.contains("**Plan:** Take aspirin 81 mg daily.", "take aspirin 81 mg daily"))
        self.assertTrue(ea.contains("You should take aspirin 81 mg daily.", "You should take aspirin 81mg daily."))
        self.assertFalse(ea.contains("Your scan was normal.", "You will need surgery next week."))


class OutputRuleTests(TempCase):
    def test_never_overwrites_a_non_empty_folder(self):
        out = self.folder / "out"
        out.mkdir()
        (out / "keep.txt").write_text("keep", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            ea.analyze([PILOT], out)
        self.assertEqual([p.name for p in out.iterdir()], ["keep.txt"])
        with self.assertRaises(SystemExit):
            ea.main(["--scored", str(PILOT), "--output-dir", str(out)])

    def test_an_empty_folder_is_used(self):
        out = self.folder / "empty"
        out.mkdir()
        ea.analyze([PILOT], out)
        self.assertTrue((out / "items.csv").is_file())


if __name__ == "__main__":
    unittest.main()
