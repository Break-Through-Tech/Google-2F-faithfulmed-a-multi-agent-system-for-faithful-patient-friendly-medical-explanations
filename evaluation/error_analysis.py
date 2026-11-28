"""Fine-grained error analysis for issue #35, from saved files only (no model calls).

Tags every key fact and flagged claim of a scored run by clinical content type and error
category, and, for ADK runs with a saved trace, by the pipeline stage where it appeared, was
caught or was edited. See evaluation/ERROR_ANALYSIS.md.
"""

import argparse
import csv
import difflib
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .scoring import digest

ROOT = Path(__file__).resolve().parents[1]
TAGS_PATH = Path(__file__).with_name("error_analysis_tags.json")
DEFAULT_KEY_FACTS = Path(__file__).with_name("pilot_key_facts_v1.json")
# A quote "appears" in a pipeline text when it is an exact substring after normalizing, or when
# every sentence of it matches some sentence of the text with at least this difflib ratio.
FUZZY_THRESHOLD = 0.85
# Token overlap (shared content words / words in the shorter text) needed to link an Extractor
# atom or a Verifier issue to an item.
OVERLAP_THRESHOLD = 0.5
SCORED_CATEGORIES = ("missing", "partial", "distorted", "unsupported_patient", "unsupported_background")
OUTCOMES = ("fixed_before_release", "held_for_review", "slipped_through", "not_caught")
BASELINE_STAGE = "baseline_single_call"
COLUMNS = ["item_id", "case_id", "source_row_id", "system", "output_kind", "item_kind", "fact_id", "claim_id",
           "text", "source_quote", "output_quote", "category", "distortion_types", "clinically_meaningful",
           "missing_detail", "suggested_tags", "tag_source", "appeared_at", "extractor_captured", "caught_at",
           "edited_at", "outcome", "stage_evidence", "confidence",
           "reviewed_tags", "reviewed_category", "reviewer", "review_notes"]
REVIEW_COLUMNS = COLUMNS[-4:]
# Strength of each tag source when choosing the primary tag (lower is stronger).
SOURCE_RANK = {"distortion": 0, "conflict_note": 1, "atom": 2, "keyword": 3, "scope": 4, "keyword:quote": 5, "none": 6}
STOPWORDS = set("a an and are as at be by for from has have he her his in is it its of on or she "
                "that the their there this to was were which with you your".split())


# ---------- text matching ----------

def normalize(text):
    text = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", text or "", flags=re.M)
    text = re.sub(r"[*_`#>]+", "", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def sentences(text):
    return [s for s in (normalize(part) for part in re.split(r"\n+|(?<=[.!?])\s+", text or "")) if s]


def contains(text, quote):
    """Exact normalized substring, or a sentence-level fuzzy match for every sentence of the quote."""
    needle = normalize(quote)
    if not needle or not text:
        return False
    if needle in normalize(text):
        return True
    targets = sentences(text)
    return bool(targets) and all(
        any(difflib.SequenceMatcher(None, piece, target).ratio() >= FUZZY_THRESHOLD for target in targets)
        for piece in sentences(quote))


def tokens(text):
    return {w for w in re.findall(r"[a-z0-9]+(?:[./][a-z0-9]+)*", (text or "").lower()) if w not in STOPWORDS}


def overlap(a, b):
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / min(len(ta), len(tb)) if ta and tb else 0.0


# ---------- tags ----------

class Tagger:
    def __init__(self, rules):
        self.rules = rules
        self.order = rules["primary_order"]
        self.keywords = [(r["tag"], re.compile(r["pattern"], re.I)) for r in rules["keyword_rules"]]
        self.conflict = re.compile(rules["conflict_pattern"], re.I)
        unknown = ({r["tag"] for r in rules["keyword_rules"]} | set(rules["atom_type_map"].values())
                   | set(rules["atom_assertion_map"].values())
                   | {t for tags in rules["distortion_map"].values() for t in tags}) - set(rules["tags"])
        if unknown or set(self.order) != set(rules["tags"]):
            raise ValueError(f"error_analysis_tags.json is inconsistent: {sorted(unknown) or 'primary_order'}")

    def sort(self, tags):
        return sorted(set(tags), key=self.order.index)

    def suggest(self, *, text, quote="", distortions=(), atoms=(), scope=None, conflict_text=""):
        """Sources in the documented order: distortion types, Extractor atoms, keyword rules, scope/conflict.

        Tags are listed strongest evidence first (SOURCE_RANK), then by primary_order, so the first
        tag (the primary one) never rests on a keyword that only appears in the source quote.
        """
        fired = []
        text_tags = [tag for tag, pattern in self.keywords if pattern.search(text or "")]
        quote_tags = [tag for tag, pattern in self.keywords if pattern.search(quote or "") and tag not in text_tags]
        keyword_tags = text_tags + quote_tags
        for kind in distortions:
            key = ("number_or_unit_with_medication" if kind == "number_or_unit" and "medication_dose" in keyword_tags
                   else kind)
            fired += [(tag, f"distortion:{kind}") for tag in self.rules["distortion_map"].get(key, [])]
        for atom in atoms:
            for mapping, field in (("atom_type_map", "type"), ("atom_assertion_map", "assertion")):
                tag = self.rules[mapping].get(atom.get(field))
                if tag:
                    fired.append((tag, f"atom:{atom.get(field)}"))
        fired += [(tag, "keyword") for tag in text_tags] + [(tag, "keyword:quote") for tag in quote_tags]
        if scope == "general_background":
            fired.append(("general_background", "scope"))
        if conflict_text and self.conflict.search(conflict_text):
            fired.append(("source_conflict", "conflict_note"))
        if not fired:
            fired = [("other", "none")]
        sources = defaultdict(list)
        for tag, source in fired:
            if source not in sources[tag]:
                sources[tag].append(source)
        rank = lambda tag: (min(SOURCE_RANK[s.split(":")[0] if s.startswith(("distortion", "atom")) else s]
                                for s in sources[tag]), self.order.index(tag))
        tags = sorted(sources, key=rank)
        return tags, "; ".join(f"{tag}={'+'.join(sources[tag])}" for tag in tags)


# ---------- inputs ----------

def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_key_facts(path=None, directory=None):
    """{(source_row_id, fact_id): {text, source_quote}}. Pilot ids follow prepare_pilot_checklists.py."""
    facts = {}
    if path:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        for row, entries in data["reports"].items():
            for index, (text, quote) in enumerate(entries, 1):
                facts[(int(row), f"R{row}-K{index:02d}")] = {"text": text, "source_quote": quote}
    if directory:
        for file in sorted(Path(directory).glob("source_row_*.json")):
            data = json.loads(file.read_text(encoding="utf-8"))
            row = int(data.get("source_row_id") or file.stem.rsplit("_", 1)[-1])
            for fact in data["key_facts"]:
                facts[(row, fact["id"])] = {"text": fact["text"], "source_quote": fact.get("source_quote", "")}
    return facts


def load_scored(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data["records"]


def load_results(paths):
    """{record_key: (record, folder)}; a later file or attempt replaces an earlier one."""
    joined = {}
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        for record in data["records"]:
            joined[record["record_key"]] = (record, Path(path).parent)
    return joined


def load_trace_state(result, folder):
    if not result or not result.get("trace_path"):
        return None
    path = folder / result["trace_path"]
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8")).get("state")


def load_reviewed(path):
    with Path(path).open(encoding="utf-8", newline="") as handle:
        return {row["item_id"]: row for row in csv.DictReader(handle)}


def system_label(scored, result):
    if scored.get("system") != "adk":
        return scored.get("system") or "unspecified"
    variant = (result or {}).get("variant") or scored.get("variant") or "full"
    return f"adk:{variant}"


# ---------- one scored record's pipeline context ----------

class Context:
    def __init__(self, scored, system, state, result):
        self.scored, self.system, self.state = scored, system, state
        self.output_kind = scored.get("output_kind") or "final"
        self.released = self.output_kind == "final"
        self.is_adk = system.startswith("adk:")
        self.variant = system.split(":", 1)[1] if self.is_adk else None
        modes = (state or {}).get("stage_modes") or {}
        self.verifier_ran = self.is_adk and self.variant != "no_verifier_refiner" and \
            not str(modes.get("Verifier", "")).startswith("not run")
        self.extractor_ran = self.is_adk and self.variant != "no_extractor" and \
            not str(modes.get("Extractor", "")).startswith("not run")
        atoms = (state or {}).get("atoms") or []
        self.atoms = json.loads(atoms) if isinstance(atoms, str) else atoms
        self.quote_check_error = quote_check_failure(state, result)
        self.texts, self.verdicts, self.readability = [], [], []
        self._atoms_for_item = []  # atoms linked to the item being attributed; shown in stage_evidence
        if state:
            self.texts.append(("Simplifier draft", state.get("draft") or ""))
            for entry in state.get("refinement_history") or []:
                self.texts.append((f"Refiner round {entry['round']}", entry.get("revised_draft") or ""))
            self.readability = state.get("readability_history") or []
            for entry in self.readability:
                if entry.get("accepted"):
                    self.texts.append((f"Readability round {entry['round']}", entry.get("candidate") or ""))
            self.texts.append(("final", scored.get("output") or state.get("final_answer") or
                               state.get("revised_draft") or ""))
            if self.verifier_ran:
                self.verdicts.append(("Verifier", state.get("verdict") or {}))
                for entry in state.get("refinement_history") or []:
                    self.verdicts.append((f"Verifier round {entry['round']}", entry.get("verdict") or {}))
                for entry in self.readability:
                    if entry.get("verdict"):
                        self.verdicts.append((f"Readability recheck {entry['round']}", entry["verdict"]))

    def matching_atoms(self, quotes):
        return [atom for atom in self.atoms
                if any(overlap(atom.get("source_quote"), quote) >= OVERLAP_THRESHOLD for quote in quotes if quote)]


def quote_check_failure(state, result):
    """The run's error message when QuoteCheck stopped it, read from the trace or the results record."""
    message = ((result or {}).get("error") or {}).get("message") or ""
    for row in (state or {}).get("execution_trace") or []:
        if row.get("name") == "validate_source_quotes" and row.get("status") == "failed":
            return message or f"validate_source_quotes failed ({row.get('error_type', 'error')})"
    if "validate_source_quotes" in message or message.startswith("QuoteCheck stopped"):
        return message
    return ""


# ---------- stage attribution ----------

def presence(context, probe):
    return [(name, contains(text, probe)) for name, text in context.texts] if probe else []


def first_present(trail):
    return next((name for name, present in trail if present and name != "final"),
                "final" if trail and trail[-1][1] else "")


def edit_stages(trail):
    changes = []
    for (_, before), (name, now) in zip(trail, trail[1:]):
        if now != before and name != "final":
            changes.append((name, "added" if now else "removed"))
    return changes


def stage_evidence(context, trail, flags, item_kind):
    states = dict(trail)
    changes = dict(edit_stages(trail))
    parts = []

    def describe(name, label):
        if name in changes:
            parts.append(f"{label}: {'appended' if changes[name] == 'added' else 'dropped'}")
        elif name in states:
            parts.append(f"{label}: {'present' if states[name] else 'absent'}")

    def flagged(stage):
        if stage in flags:
            parts.append(f"{stage}: {'/'.join(sorted(set(flags[stage])))} flagged")

    if item_kind == "key_fact" and context.is_adk:
        parts.append("Extractor: " + ("not run" if not context.extractor_ran else
                                      "atom found" if context._atoms_for_item else "no atom"))
    describe("Simplifier draft", "draft")
    if context.verifier_ran:
        flagged("Verifier")
    else:
        parts.append("Verifier: not run")
    for entry in context.state.get("refinement_history") or []:
        describe(f"Refiner round {entry['round']}", f"Refiner r{entry['round']}")
        flagged(f"Verifier round {entry['round']}")
    for entry in context.readability:
        name = f"Readability round {entry['round']}"
        if entry.get("accepted"):
            describe(name, f"Readability r{entry['round']}")
        else:
            parts.append(f"Readability r{entry['round']}: candidate rejected")
        flagged(f"Readability recheck {entry['round']}")
    describe("final", "final")
    return "; ".join(parts)


def issue_matches(item_kind, issue, item):
    category = issue.get("category")
    if item_kind == "claim" and category in ("unsupported", "contradiction"):
        claim = issue.get("claim") or ""
        return bool(claim) and (overlap(claim, item["output_quote"]) >= OVERLAP_THRESHOLD
                                or contains(item["output_quote"], claim))
    if item_kind == "key_fact" and category == "omission":
        return any(overlap(quote, item["source_quote"]) >= OVERLAP_THRESHOLD
                   for quote in (issue.get("source_quote"), issue.get("replacement")) if quote)
    return False


def attribute(item, context):
    """Fill appeared_at, extractor_captured, caught_at, edited_at, outcome, stage_evidence, confidence."""
    kind, error = item["item_kind"], item["category"] != "covered"
    if not context.is_adk:
        item.update(appeared_at=BASELINE_STAGE if kind == "claim" else "", extractor_captured="n/a",
                    caught_at="", edited_at="", confidence="single_call",
                    outcome="" if not error else "held_for_review" if not context.released else "not_caught",
                    stage_evidence="baseline: one generation call; no checking stages")
        item["_stage"] = BASELINE_STAGE
        return
    released_error = "" if not error else "held_for_review" if not context.released else \
        "slipped_through" if context.verifier_ran else "not_caught"
    if context.state is None:
        not_run = "not run" if not context.verifier_ran else "no_trace"
        item.update(appeared_at="no_trace", caught_at=not_run, edited_at="no_trace", confidence="no_trace",
                    extractor_captured=("" if kind != "key_fact" else
                                        "not_run" if not context.extractor_ran else "no_trace"),
                    outcome=released_error,
                    stage_evidence="no trace saved; stages not attributed" +
                                   ("; Verifier not run in this variant" if not context.verifier_ran else ""))
        item["_stage"] = "Verifier not run" if not context.verifier_ran else "no_trace"
        return
    flags = defaultdict(list)
    probe = item["output_quote"] if kind == "claim" else None
    for stage, verdict in context.verdicts:
        for issue in verdict.get("issues") or []:
            if issue_matches(kind, issue, item):
                flags[stage].append(issue.get("category"))
                if kind == "key_fact" and not probe:
                    probe = issue.get("replacement") or issue.get("source_quote")
    context._atoms_for_item = []
    if kind == "key_fact":
        context._atoms_for_item = context.matching_atoms([item["source_quote"]])
        item["extractor_captured"] = ("not_run" if not context.extractor_ran else
                                      "yes" if context._atoms_for_item else "no")
    else:
        item["extractor_captured"] = ""
    trail = presence(context, probe)
    caught = list(flags)
    item["caught_at"] = "; ".join(caught) if caught else ("not run" if not context.verifier_ran else "")
    item["appeared_at"] = first_present(trail) if kind == "claim" else ""
    if kind == "claim" and not item["appeared_at"]:
        item["appeared_at"] = "not found in trace"
    item["edited_at"] = "; ".join(name for name, _ in edit_stages(trail))
    item["outcome"] = "fixed_before_release" if (not error and caught) else released_error
    item["confidence"] = "trace" if any(present for _, present in trail) else "heuristic"
    item["stage_evidence"] = stage_evidence(context, trail, flags, kind)
    item["_stage"] = caught[0] if caught else ("Verifier not run" if not context.verifier_ran else "not caught")


def verifier_issue_items(context, base, tagger):
    items = []
    for stage, verdict in context.verdicts:
        for index, issue in enumerate(verdict.get("issues") or [], 1):
            category = issue.get("category") or "other"
            omission = category == "omission"
            probe = (issue.get("replacement") or issue.get("source_quote")) if omission else issue.get("claim")
            trail = presence(context, probe)
            in_final = bool(trail) and trail[-1][1]
            text = " ".join(filter(None, (issue.get("claim"), issue.get("replacement"))))
            tags, source = tagger.suggest(text=text, quote=issue.get("source_quote") or "",
                                          atoms=context.matching_atoms([issue.get("source_quote")]))
            outcome = ("held_for_review" if not context.released else
                       "fixed_before_release" if in_final == omission else "slipped_through")
            context._atoms_for_item = []
            item = dict(base, item_kind="verifier_issue", fact_id="", claim_id="", ref=f"{stage}#{index}",
                        text=text, source_quote=issue.get("source_quote") or "", output_quote=issue.get("claim") or "",
                        category=f"verifier_issue_{category}", distortion_types="", clinically_meaningful="",
                        missing_detail=issue.get("reason") or "", _tags=tags, tag_source=source,
                        appeared_at="" if omission else (first_present(trail) or "not found in trace"),
                        extractor_captured="", caught_at=stage,
                        edited_at="; ".join(name for name, _ in edit_stages(trail)), outcome=outcome,
                        stage_evidence=stage_evidence(context, trail, {stage: [category]}, "verifier_issue"),
                        confidence="trace" if any(p for _, p in trail) else "heuristic", _stage=stage)
            items.append(item)
    return items


# ---------- building items ----------

def build_items(scored_records, results, facts, tagger):
    items, totals, notes = [], defaultdict(Counter), Counter()
    # Content type belongs to the fact, not to one system's answer, so the conflict-note rule reads
    # every system's coverage notes for that fact and tags it the same way for all of them.
    fact_notes = defaultdict(list)
    for scored in scored_records:
        for fact in (scored.get("assessment") or {}).get("key_fact_coverage") or []:
            fact_notes[(int(scored["source_row_id"]), fact["fact_id"])] += [fact.get("missing_detail", ""),
                                                                           fact.get("reason", "")]
    for scored in scored_records:
        result, folder = results.get(scored.get("generation_run_id"), (None, None))
        system = system_label(scored, result)
        state = load_trace_state(result, folder) if system.startswith("adk:") else None
        context = Context(scored, system, state, result)
        row_id = int(scored["source_row_id"])
        base = dict(case_id=scored["case_id"], source_row_id=row_id, system=system,
                    output_kind=context.output_kind, reviewed_tags="", reviewed_category="", reviewer="",
                    review_notes="")
        total = totals[system]
        total["outputs"] += 1
        total["drafts"] += context.output_kind == "draft"
        assessment = scored.get("assessment")
        if context.quote_check_error:
            items.append(dict(base, item_kind="run_failure", fact_id="", claim_id="", ref="QuoteCheck",
                              text=context.quote_check_error, source_quote="", output_quote="",
                              category="quote_check_failure", distortion_types="", clinically_meaningful="",
                              missing_detail="", _tags=["other"], tag_source="other=none", appeared_at="",
                              extractor_captured="", caught_at="QuoteCheck", edited_at="",
                              outcome="held_for_review", stage_evidence="QuoteCheck: source quote not found; run stopped",
                              confidence="trace", _stage="QuoteCheck"))
        if not assessment:
            notes["unscored_outputs"] += 1
            continue
        claims = {claim["id"]: claim for claim in assessment.get("claims") or []}
        coverage = assessment.get("key_fact_coverage") or []
        partial_available = all("missing_detail" in fact for fact in coverage)
        total["claims"] += len(claims)
        total["key_facts"] += len(coverage)
        if context.released:
            total["released_claims"] += len(claims)
            total["released_key_facts"] += len(coverage)
        total["partial_unavailable"] += not partial_available
        for fact in coverage:
            known = facts.get((row_id, fact["fact_id"]))
            if not known:
                notes["facts_without_text"] += 1
                known = {"text": "", "source_quote": ""}
            linked = [claims[i] for i in fact.get("claim_ids") or [] if i in claims]
            distortions = sorted({d for claim in linked for d in claim.get("distortion_types") or []}) \
                if fact["status"] == "distorted" else []
            context._atoms_for_item = context.matching_atoms([known["source_quote"]])
            tags, source = tagger.suggest(text=known["text"], quote=known["source_quote"], distortions=distortions,
                                          atoms=context._atoms_for_item,
                                          conflict_text=" ".join(fact_notes[(row_id, fact["fact_id"])]))
            item = dict(base, item_kind="key_fact", fact_id=fact["fact_id"], claim_id="", ref=fact["fact_id"],
                        text=known["text"], source_quote=known["source_quote"], output_quote="",
                        category=fact["status"], distortion_types=";".join(distortions), clinically_meaningful="",
                        missing_detail=fact.get("missing_detail", ""), _tags=tags, tag_source=source,
                        _partial_available=partial_available)
            attribute(item, context)
            items.append(item)
        for claim in claims.values():
            distortions = claim.get("distortion_types") or []
            if claim.get("support") != "unsupported" and not distortions:
                continue
            category = "distorted" if distortions else \
                "unsupported_background" if claim.get("scope") == "general_background" else "unsupported_patient"
            evidence = [e.get("quote") for e in claim.get("evidence") or [] if e.get("origin") == "report"]
            tags, source = tagger.suggest(text=claim.get("text", ""), distortions=distortions,
                                          atoms=context.matching_atoms(evidence), scope=claim.get("scope"))
            item = dict(base, item_kind="claim", fact_id="", claim_id=claim["id"], ref=claim["id"],
                        text=claim.get("text", ""), source_quote=" | ".join(evidence),
                        output_quote=claim.get("output_quote", ""), category=category,
                        distortion_types=";".join(distortions),
                        clinically_meaningful=str(bool(claim.get("clinically_meaningful"))).lower(),
                        missing_detail="", _tags=tags, tag_source=source)
            attribute(item, context)
            items.append(item)
        if context.is_adk and state:
            items += verifier_issue_items(context, base, tagger)
    for item in items:
        item["item_id"] = f"{item['case_id']}|{item['system']}|{item['item_kind']}|{item['ref']}"
        item["suggested_tags"] = ";".join(item["_tags"])
    ids = Counter(item["item_id"] for item in items)
    if any(n > 1 for n in ids.values()):
        raise ValueError(f"Duplicate item ids: {[i for i, n in ids.items() if n > 1][:3]}. "
                         "Pass each scored output once.")
    items.sort(key=lambda i: (i["source_row_id"], i["system"], i["item_id"]))
    return items, totals, notes


def apply_reviews(items, reviewed, tagger):
    for item in items:
        row = reviewed.get(item["item_id"])
        if row:
            for column in REVIEW_COLUMNS:
                item[column] = row.get(column) or ""
        tags = [t.strip() for t in re.split(r"[;,]", item["reviewed_tags"]) if t.strip()]
        unknown = set(tags) - set(tagger.order)
        if unknown:
            raise ValueError(f"{item['item_id']}: unknown reviewed tags {sorted(unknown)}")
        item["_reviewed"] = bool(tags)
        item["_effective_tags"] = tagger.sort(tags) if tags else item["_tags"]
        item["_effective_category"] = item["reviewed_category"].strip() or item["category"]


# ---------- tables ----------

def counted(items, released_only):
    return [i for i in items if not (released_only and i["output_kind"] == "draft")]


def count_rows(items, primary):
    counts = Counter()
    for item in items:
        for tag in item["_effective_tags"][:1] if primary else item["_effective_tags"]:
            counts[(item["system"], tag, item["_effective_category"], item["_stage"])] += 1
    return [dict(system=s, content_type=t, category=c, stage=g, n=n) for (s, t, c, g), n in sorted(counts.items())]


def rate_rows(items, tagger):
    groups = defaultdict(list)
    for item in items:
        if item["item_kind"] in ("key_fact", "claim"):
            for tag in item["_effective_tags"]:
                groups[(item["system"], tag)].append(item)
    rows = []
    for (system, tag), group in sorted(groups.items(), key=lambda kv: (kv[0][0], tagger.order.index(kv[0][1]))):
        facts = [i for i in group if i["item_kind"] == "key_fact"]
        cats = Counter(i["_effective_category"] for i in group)
        partial_ok = all(i.get("_partial_available", True) for i in facts)
        missing, partial = cats["missing"], cats["partial"] if partial_ok else None
        rows.append(dict(system=system, content_type=tag, key_facts_total=len(facts), missing=missing,
                         partial="n/a" if partial is None else partial, distorted=cats["distorted"],
                         missing_or_partial_rate=("n/a" if partial is None or not facts
                                                  else round((missing + partial) / len(facts), 3)),
                         unsupported_patient=cats["unsupported_patient"],
                         unsupported_background=cats["unsupported_background"]))
    return rows


def catch_rows(items):
    counts = Counter((i["system"], i["caught_at"], i["_effective_category"].replace("verifier_issue_", ""),
                      i["outcome"]) for i in items if i["item_kind"] in ("verifier_issue", "run_failure"))
    return [dict(system=s, stage=g, verifier_category=c, outcome=o, n=n) for (s, g, c, o), n in sorted(counts.items())]


def markdown_table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def type_category_table(items, systems, tagger):
    errors = [i for i in items if i["item_kind"] in ("key_fact", "claim")
              and i["_effective_category"] in SCORED_CATEGORIES and i["system"] in systems]
    counts = Counter((i["_effective_tags"][0], i["_effective_category"], i["system"]) for i in errors)
    types = tagger.sort({t for t, _, _ in counts})
    cell = lambda t, c: " / ".join(str(counts[(t, c, s)]) for s in systems)
    rows = [[t] + [cell(t, c) for c in SCORED_CATEGORIES] for t in types]
    totals = Counter((c, i["system"]) for i in errors for c in [i["_effective_category"]])
    rows.append(["**total**"] + [" / ".join(str(totals[(c, s)]) for s in systems) for c in SCORED_CATEGORIES])
    header = [f"content type (primary tag) — {' / '.join(systems)}"] + list(SCORED_CATEGORIES)
    return markdown_table(header, rows), errors


def stage_table(items, system):
    rows = [i for i in items if i["system"] == system and
            (i["item_kind"] in ("verifier_issue", "run_failure") or
             (i["item_kind"] in ("key_fact", "claim") and i["outcome"]))]
    counts = Counter()
    for i in rows:
        source = "finding raised in the run" if i["item_kind"] in ("verifier_issue", "run_failure") else "error in scored output"
        counts[(i["_stage"], source, i["outcome"])] += 1
    keys = sorted({(stage, source) for stage, source, _ in counts})
    table = [[stage, source] + [counts[(stage, source, o)] for o in OUTCOMES] +
             [sum(counts[(stage, source, o)] for o in OUTCOMES)] for stage, source in keys]
    return markdown_table(["stage", "row source"] + list(OUTCOMES) + ["total"], table), rows


def denominator_line(systems, totals, rows, released_only):
    parts = []
    for system in systems:
        t = totals.get(system, Counter())
        prefix = "released_" if released_only else ""
        partial = "; partial not available from its scorer" if t["partial_unavailable"] else ""
        parts.append(f"{system}: {t['outputs'] - (t['drafts'] if released_only else 0)} outputs "
                     f"({0 if released_only else t['drafts']} needs-review drafts), {t[prefix + 'key_facts']} key facts, "
                     f"{t[prefix + 'claims']} claims{partial}")
    unreviewed = sum(not i["_reviewed"] for i in rows)
    return (f"_Denominators — {'; '.join(parts)}. Drafts {'excluded (--released-only)' if released_only else 'included'}. "
            f"{unreviewed} of {len(rows)} rows here still use suggested (unreviewed) tags._")


def slide_tables(items, totals, tagger, released_only):
    systems = sorted({i["system"] for i in items})
    sections = ["# Error analysis — slide tables", "",
                "Counts use each row's primary (first) tag, so they add up (counts_primary_type.csv). "
                "Cells read " + "baseline / adk:full" + " where both are present.", ""]
    main = [s for s in ("baseline", "adk:full") if s in systems]
    if main:
        table, rows = type_category_table(items, main, tagger)
        sections += ["## 1. Errors by content type and category", "", table, "",
                     denominator_line(main, totals, rows, released_only), ""]
    adk = "adk:full" if "adk:full" in systems else next((s for s in systems if s.startswith("adk:")), None)
    if adk:
        table, rows = stage_table(items, adk)
        sections += [f"## 2. Where {adk} errors were caught or slipped through", "", table, "",
                     "_Stage is where a Verifier finding was raised; `not caught` means the Verifier ran but never "
                     "matched it; `no_trace` means no saved trace, so no stage is claimed._", "",
                     denominator_line([adk], totals, rows, released_only), ""]
    for variant in [s for s in systems if s.startswith("adk:") and s != "adk:full"]:
        compare = [s for s in ("adk:full", variant) if s in systems]
        table, rows = type_category_table(items, compare, tagger)
        sections += [f"## 3. Ablation {variant} vs adk:full", "", table, "",
                     denominator_line(compare, totals, rows, released_only), ""]
    if len(sections) == 4:
        sections += ["No baseline or adk records were found.", ""]
    return "\n".join(sections)


def to_csv(rows, columns):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def relative(path):
    path = Path(path).resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()


def analyze(scored_paths, output_dir, *, results_paths=(), key_facts=DEFAULT_KEY_FACTS, key_facts_dir=None,
            reviewed=None, released_only=False, tags_path=TAGS_PATH):
    output_dir = Path(output_dir)
    if output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir())):
        raise ValueError(f"{output_dir} already exists and is not empty. Choose a new folder; "
                         "error analysis results are never overwritten.")
    rules = json.loads(Path(tags_path).read_text(encoding="utf-8"))
    tagger = Tagger(rules)
    records = [record for path in scored_paths for record in load_scored(path)]
    facts = load_key_facts(key_facts, key_facts_dir)
    items, totals, notes = build_items(records, load_results(results_paths), facts, tagger)
    apply_reviews(items, load_reviewed(reviewed) if reviewed else {}, tagger)
    kept = counted(items, released_only)
    tables = {
        "counts_type_category_stage": count_rows(kept, primary=False),
        "counts_primary_type": count_rows(kept, primary=True),
        "rates_by_type": rate_rows(kept, tagger),
        "catches_by_stage": catch_rows(kept),
    }
    inputs = {relative(p): sha256(p) for p in [*scored_paths, *results_paths, *(p for p in (key_facts, reviewed) if p)]}
    if key_facts_dir:
        inputs.update({relative(p): sha256(p) for p in sorted(Path(key_facts_dir).glob("source_row_*.json"))})
    summary = dict(
        tags_version=rules["version"], tags_digest=digest(rules), inputs=inputs, released_only=released_only,
        thresholds=dict(fuzzy_sentence_ratio=FUZZY_THRESHOLD, token_overlap=OVERLAP_THRESHOLD),
        item_count=len(items), items_by_kind=dict(Counter(i["item_kind"] for i in items)),
        items_by_category=dict(Counter(i["_effective_category"] for i in items)),
        unreviewed_rows=sum(not i["_reviewed"] for i in items), reviewed_rows=sum(i["_reviewed"] for i in items),
        denominators={s: dict(t) for s, t in sorted(totals.items())}, notes=dict(notes),
        slide_uses="counts_primary_type.csv (first tag only, so totals add up)", **tables)
    files = {
        "items.csv": to_csv(items, COLUMNS),
        "counts_type_category_stage.csv": to_csv(tables["counts_type_category_stage"],
                                                 ["system", "content_type", "category", "stage", "n"]),
        "counts_primary_type.csv": to_csv(tables["counts_primary_type"],
                                          ["system", "content_type", "category", "stage", "n"]),
        "rates_by_type.csv": to_csv(tables["rates_by_type"], list(tables["rates_by_type"][0]) if tables["rates_by_type"]
                                    else ["system", "content_type"]),
        "catches_by_stage.csv": to_csv(tables["catches_by_stage"],
                                       ["system", "stage", "verifier_category", "outcome", "n"]),
        "slide_tables.md": slide_tables(kept, totals, tagger, released_only) + "\n",
        "summary.json": json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (output_dir / name).write_text(content, encoding="utf-8", newline="\n")
    return summary, items


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scored", type=Path, action="append", required=True,
                        help="clinical_scoring_v2 or score_outputs.py results. Repeat for several files.")
    parser.add_argument("--results", type=Path, action="append", default=[],
                        help="run_comparison results file(s), joined by generation_run_id == record_key.")
    parser.add_argument("--key-facts", type=Path, default=DEFAULT_KEY_FACTS)
    parser.add_argument("--key-facts-dir", type=Path, help="Folder of source_row_*.json key-fact files.")
    parser.add_argument("--reviewed", type=Path, help="A filled-in items.csv; reviewed columns override suggestions.")
    parser.add_argument("--output-dir", type=Path, required=True, help="New or empty folder; never overwritten.")
    parser.add_argument("--released-only", action="store_true",
                        help="Drop needs-review drafts from the count tables (items.csv keeps them).")
    args = parser.parse_args(argv)
    try:
        summary, _ = analyze(args.scored, args.output_dir, results_paths=args.results, key_facts=args.key_facts,
                             key_facts_dir=args.key_facts_dir, reviewed=args.reviewed,
                             released_only=args.released_only)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"Error analysis stopped: {type(exc).__name__}: {exc}\n")
    print(f"{summary['item_count']} items ({summary['items_by_kind']}); "
          f"{summary['unreviewed_rows']} unreviewed. Saved to {args.output_dir}")


if __name__ == "__main__":
    main()
