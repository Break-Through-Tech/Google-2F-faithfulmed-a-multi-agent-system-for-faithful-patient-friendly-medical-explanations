"""Throwaway: print the ablation pilot table from saved files. Not committed. No API calls."""

import json
from pathlib import Path
from statistics import mean

RESULTS = Path("data/comparison_results")
SCORES = Path("data/scoring_results")
ROWS = [("baseline", "", "baseline"), ("full ADK", "", "adk"), ("no_readability", "-no_readability", "adk"),
        ("no_extractor", "-no_extractor", "adk"), ("no_retrieval", "-no_retrieval", "adk"),
        ("no_verifier_refiner", "-no_verifier_refiner", "adk")]


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def model_calls(record):
    trace = load(RESULTS / record["trace_path"])
    return sum(row.get("kind") == "model" and row.get("status") == "completed"
               for row in trace["state"]["execution_trace"])


lines = ["| Run | Released | Faithfulness | Hallucination | Missing facts | Partial facts | Mean FK | FK<=8 "
         "| Latency (s) | Model calls/report |", "|" + "---|" * 10]
for label, suffix, system in ROWS:
    results = [r for r in load(RESULTS / f"ablation-pilot-v1{suffix}.json")["records"] if r["system"] == system]
    scored = load(SCORES / f"clinical_ablation-pilot-v1{suffix}.json")
    summary = next(s for s in scored["summary_by_system"] if s["system"] == system)
    finals = [r for r in scored["records"] if r["system"] == system and r.get("output_kind", "final") == "final"
              and (r.get("readability") or {}).get("status") == "ok"]
    grades = [r["readability"]["flesch_kincaid_grade"] for r in finals]
    n = summary["scored_final_outputs"]
    micro = summary["faithfulness_micro"]
    if system == "baseline":
        calls = "1"
    else:
        counts = [model_calls(r) for r in results if r.get("trace_path")]
        calls = f"{mean(counts):.1f} (range {min(counts)}-{max(counts)})"
    lines.append(" | ".join([
        f"| {label}",
        f"{n}/{len(results)}",
        "n/a" if micro is None else f"{micro * 100:.1f}% ({summary['claims_supported']}/{summary['claims_total']})",
        f"{summary['hallucinated_outputs']}/{n}",
        f"{summary['missing_key_facts']}/{summary['key_facts_total']}",
        str(summary["partial_key_facts"]),
        f"{mean(grades):.2f}" if grades else "n/a",
        f"{summary['readability_passed_outputs']}/{summary['readability_scored_outputs']}",
        f"{mean(r['elapsed_seconds'] for r in results):.1f}",
        calls]) + " |")
print("\n".join(lines))
