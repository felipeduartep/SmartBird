import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from reconcile_semantics import CONFIRMED, reconcile, reconcile_evidence, resolve_endpoint
from semantic_store import GitSources, anchor_at, bootstrap, sha
from validate_graphify import EXPORTS


TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parents[1]
REVISION = "35c79b25dd514e4021dc6b251412083e6128841f"
DOC = "docs/claim.md"
CODE = "firmware/control.cpp"


class FixtureSources:
    def __init__(self, before, after, renames=None):
        self.revisions = {"old": before, "new": after}
        self.moves = renames or {}
        self.content = {sha(text.encode()): text.splitlines()
                        for sources in self.revisions.values() for text in sources.values()}

    def tree(self, revision):
        return {path: sha(text.encode()) for path, text in self.revisions[revision].items()}

    def lines(self, blob):
        return self.content[blob]

    def renames(self, old, new):
        return self.moves if (old, new) == ("old", "new") else {}

    def is_ancestor(self, older, newer):
        order = list(self.revisions)
        return order.index(older) <= order.index(newer)


def record(kind="node", refs=(), support=(("main",),)):
    data = {"kind": kind, "validation": "imported", "endpoints": list(refs),
            "support": [list(group) for group in support]}
    if kind == "hyperedge":
        data["approved_endpoints"] = list(refs)
    return data


def symbol(key, label, pos, path=CODE):
    return {"id": key, "label": label, "source_file": path, "source_location": f"L{pos}"}


class EvidenceTests(unittest.TestCase):
    def check(self, before, after, status, reason, span=None, path=DOC, moves=None):
        sources = FixtureSources({DOC: before}, {path: after} if after is not None else {}, moves)
        proof = anchor_at(sources, "old", DOC, [2, 2])
        result = reconcile_evidence(sources, proof, "new")
        self.assertEqual((result["status"], result["reason"]), (status, reason))
        if span is not None:
            self.assertEqual(result["after"]["lines"], span)
            self.assertEqual(result["after"]["path"], path)
        self.assertEqual(proof["origin"]["lines"], [2, 2])

    def test_unchanged_and_irrelevant_edits(self):
        original = "title\nStable assertion.\nother line"
        for after in (original, "title\nStable assertion.\nunrelated edit"):
            with self.subTest(after=after):
                self.check(original, after, "preserved", "unchanged_evidence", [2, 2])

    def test_shift_or_move_with_unique_anchor(self):
        original = "title\nStable assertion.\nother line"
        self.check(original, "extra\ntitle\nStable assertion.\nother line",
                   "reference_updated", "anchor_relocated", [3, 3])
        self.check(original, "title\nextra\nother line\nStable assertion.",
                   "reference_updated", "anchor_relocated", [4, 4])

    def test_rename_with_identical_blob_and_git_rename_with_edit(self):
        original = "title\nStable assertion.\nother line"
        new_path = "docs/new.md"
        self.check(original, original, "reference_updated", "same_blob_rename", [2, 2], new_path)
        self.check(original, "extra\ntitle\nStable assertion.\nother line",
                   "reference_updated", "git_rename", [3, 3], new_path, {DOC: new_path})

    def test_renames_from_actual_git_history(self):
        sources = GitSources(ROOT)
        moves = sources.renames("aef9682", "9c597b4")
        self.assertEqual(moves["Sistema_SmartBird_Arduino/Alimentacao.cpp"],
                         "firmware/arduino-mega/Alimentacao.cpp")

    def test_replaced_removed_and_duplicated_evidence(self):
        original = "title\nStable assertion.\nother line"
        self.check(original, "title\nChanged assertion.\nother line",
                   "review_required", "evidence_content_changed", [2, 2])
        self.check(original, "title\nother line", "invalidated", "evidence_lines_deleted")
        self.check(original, None, "invalidated", "source_removed")
        self.check(original, "new\nStable assertion.\nStable assertion.\nnew",
                   "review_required", "ambiguous_evidence_anchor")

    def test_identical_rename_candidates_remain_pending(self):
        text = "title\nStable assertion."
        sources = FixtureSources({DOC: text}, {"docs/one.md": text, "docs/two.md": text},
                                 {DOC: "docs/one.md"})
        result = reconcile_evidence(sources, anchor_at(sources, "old", DOC, [2, 2]), "new")
        self.assertEqual(result["status"], "review_required")
        self.assertEqual(result["reason"], "multiple_identical_destinations")

    def test_fragment_in_new_document_requires_review_even_when_original_path_stays(self):
        sources = FixtureSources({DOC: "title\nStable assertion.\nend"},
                                 {DOC: "title\nend", "docs/extract.md": "new\nStable assertion."})
        result = reconcile_evidence(sources, anchor_at(sources, "old", DOC, [2, 2]), "new")
        self.assertEqual(result["status"], "review_required")
        self.assertEqual(result["candidate_paths"], ["docs/extract.md"])

    def test_stored_evidence_blob_must_belong_to_its_revision_and_path(self):
        sources = FixtureSources({DOC: "title\nStable assertion.", "docs/other.md": "other"},
                                 {DOC: "title\nStable assertion."})
        proof = anchor_at(sources, "old", DOC, [2, 2])
        proof["last_verified"]["blob"] = sources.tree("old")["docs/other.md"]
        result = reconcile_evidence(sources, proof, "new")
        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(result["reason"], "stored_evidence_blob_mismatch")

    def test_corrupt_origin_and_out_of_range_stored_reference_are_detected(self):
        sources = FixtureSources({DOC: "title\nStable assertion."}, {DOC: "title\nStable assertion."})
        for ref, change, reason in (
                ("origin", {"blob": "wrong"}, "stored_evidence_blob_mismatch"),
                ("last_verified", {"lines": [2, 5]}, "stored_evidence_hash_mismatch")):
            with self.subTest(ref=ref):
                proof = anchor_at(sources, "old", DOC, [2, 2])
                proof[ref].update(change)
                self.assertEqual(reconcile_evidence(sources, proof, "new")["reason"], reason)


class RecordsTests(unittest.TestCase):
    def fixture(self, sources, records, endpoints=None):
        store = {"revision": "old", "records": records, "structural_endpoints": endpoints or {},
                 "evidence": {"main": anchor_at(sources, "old", DOC, [2, 2])}}
        return store, {"revision": "new", "nodes": []}, {"operations": []}

    def test_alternative_evidence_can_survive_removal_but_required_evidence_cannot(self):
        original = {DOC: "title\nclaim", "docs/other.md": "backup"}
        sources = FixtureSources(original, {"docs/other.md": "backup"})
        records = {"alternative": record(support=(("main", "backup"),)),
                   "complementary": record(support=(("main",), ("backup",)))}
        store, native, enrich = self.fixture(sources, records)
        store["evidence"]["backup"] = anchor_at(sources, "old", "docs/other.md", [1, 1])
        updated, report = reconcile(sources, store, native, enrich)
        self.assertEqual(report["records"]["alternative"]["status"], "preserved")
        self.assertEqual(report["records"]["complementary"]["status"], "invalidated")
        self.assertEqual(report["confirmed_ids"], ["alternative"])
        self.assertEqual(updated["evidence"]["main"], store["evidence"]["main"])

    def test_endpoint_reuse_uses_evidence_and_ambiguity_blocks_confirmation(self):
        original = {DOC: "title\nclaim", CODE: "void run() {\n  send(42);\n}"}
        sources = FixtureSources(original, original)
        ref = {"id": "old-run", "label": "run()", "source": anchor_at(sources, "old", CODE, [1, 1])}
        store, native, enrich = self.fixture(sources, {"edge": record("relation", ["old-run"])},
                                             {"old-run": ref})
        native["nodes"] = [symbol("old-run", "run()", 1)]
        self.assertEqual(reconcile(sources, store, native, enrich)[1]["confirmed_ids"], ["edge"])
        native["nodes"].append(symbol("other", "run()", 1))
        result = reconcile(sources, store, native, enrich)[1]
        self.assertEqual(result["structural_endpoints"]["old-run"]["reason"], "ambiguous_structural_endpoint")
        self.assertEqual(result["confirmed_ids"], [])
        native["nodes"] = []
        self.assertEqual(reconcile(sources, store, native, enrich)[1]["records"]["edge"]["status"], "unresolved")

    def test_source_changes_signal_possible_knowledge_without_adding_claims(self):
        original = {DOC: "title\nclaim", "README.md": "overview"}
        sources = FixtureSources(original, {**original, "README.md": "new overview"})
        store, native, enrichment = self.fixture(sources, {"fact": record()})
        updated, report = reconcile(sources, store, native, enrichment)
        self.assertEqual(list(updated["records"]), ["fact"])
        self.assertEqual([item["path"] for item in report["possible_new_knowledge"]], ["README.md"])

    def test_pending_evidence_keeps_history_and_recovers_when_reconfirmed(self):
        original = {DOC: "title\nclaim"}
        changed = {DOC: "title\nambiguous rewording"}
        sources = FixtureSources(original, changed)
        store, native, enrichment = self.fixture(sources, {"fact": record()})
        first, report = reconcile(sources, store, native, enrichment)
        second, repeated = reconcile(sources, first, native, enrichment)
        self.assertEqual(report["records"]["fact"]["status"], "review_required")
        self.assertEqual(repeated["records"]["fact"]["status"], "review_required")
        self.assertEqual(second, first)
        self.assertEqual(second["records"]["fact"]["last_confirmed_revision"], "old")
        self.assertEqual(second["records"]["fact"]["validation_reason"],
                         "relevant_evidence_or_endpoint_needs_review")
        self.assertEqual(second["evidence"], store["evidence"])
        self.assertEqual(repeated["integrity_errors"], [])
        restored = FixtureSources(original, changed)
        restored.revisions["restored"] = original
        recovered, report = reconcile(restored, second, {**native, "revision": "restored"}, enrichment)
        self.assertIn("fact", report["confirmed_ids"])
        self.assertEqual(recovered["records"]["fact"]["last_confirmed_revision"], "restored")

    def test_explicit_retirement_persists_even_if_historical_proof_still_matches(self):
        original = {DOC: "title\nclaim"}
        changed = {DOC: "title\nclaim\nupdated claim"}
        sources = FixtureSources(original, changed)
        retirement = {"revision": "new", "reason": "Replaced by confirmed current behavior.",
                      "evidence": ["replacement"], "successor": "successor"}
        records = {"fact": {**record(), "retirement": retirement},
                   "successor": {**record(support=(("replacement",),)), "validation": "imported"},
                   "dependent": record("relation", ["fact", "successor"])}
        store, native, enrichment = self.fixture(sources, records)
        store["evidence"]["replacement"] = anchor_at(sources, "new", DOC, [3, 3])
        first, report = reconcile(sources, store, native, enrichment)
        second, repeated = reconcile(sources, first, native, enrichment)
        self.assertEqual(report["records"]["fact"]["reason"], "explicit_semantic_retirement")
        self.assertEqual(report["records"]["fact"]["retirement"], retirement)
        self.assertEqual(repeated["records"]["fact"]["status"], "invalidated")
        self.assertEqual(repeated["records"]["dependent"]["status"], "invalidated")
        self.assertEqual(repeated["confirmed_ids"], ["successor"])
        self.assertEqual(second["records"]["fact"]["last_confirmed_revision"], "old")
        self.assertEqual(second["evidence"]["main"], first["evidence"]["main"])
        self.assertEqual(repeated["integrity_errors"], [])

    def test_invalid_decisions_and_missing_support_are_integrity_errors(self):
        original = {DOC: "title\nclaim"}
        sources = FixtureSources(original, original)
        records = {"fact": {**record(), "retirement": {
            "revision": "new", "reason": "No witnessed replacement.",
            "evidence": ["missing"], "successor": "missing"}},
            "other": record("relation", ["missing"], support=(("missing",),))}
        store, native, enrichment = self.fixture(sources, records)
        store["evidence"]["main"]["content_sha256"] = "bad"
        _, report = reconcile(sources, store, native, enrichment)
        self.assertEqual({item["code"] for item in report["integrity_errors"]},
                         {"stored_evidence_hash_mismatch", "invalid_semantic_retirement",
                          "missing_semantic_evidence", "unknown_semantic_endpoint"})
        self.assertEqual(report["confirmed_ids"], [])

    def test_symbol_rename_needs_unchanged_body_and_unique_candidate(self):
        original = "void run() {\n  send(42);\n}"
        updated = "\nvoid execute() {\n  send(42);\n}"
        sources = FixtureSources({CODE: original}, {CODE: updated})
        ref = {"id": "old-run", "label": "run()", "source": anchor_at(sources, "old", CODE, [1, 1])}
        dest = symbol("current", "execute()", 2)
        result = resolve_endpoint(sources, ref, {CODE: [dest]}, "new")
        self.assertEqual((result["status"], result["reason"]), ("reference_updated", "verified_symbol_rename"))
        changed = FixtureSources({CODE: original}, {CODE: updated.replace("42", "43")})
        self.assertEqual(resolve_endpoint(changed, ref, {CODE: [dest]}, "new")["status"], "unresolved")
        duplicate = FixtureSources({CODE: original}, {CODE: updated + updated})
        self.assertEqual(resolve_endpoint(duplicate, ref, {CODE: [dest, symbol("other", "execute()", 5)]},
                                          "new")["status"], "unresolved")

    def test_hyperedge_preserved_removed_endpoint_and_changed_composition(self):
        original = {DOC: "title\nclaim", CODE: "void run() {\n  send(42);\n}"}
        records = {"fact": record(), "group": record("hyperedge", ["fact", "member"])}
        sources = FixtureSources(original, original)
        ref = {"id": "member", "label": "run()", "source": anchor_at(sources, "old", CODE, [1, 1])}
        store, native, enrich = self.fixture(sources, records, {"member": ref})
        native["nodes"] = [symbol("member", "run()", 1)]
        self.assertIn("group", reconcile(sources, store, native, enrich)[1]["confirmed_ids"])
        removal = FixtureSources(original, {DOC: original[DOC]})
        native["nodes"] = []
        result = reconcile(removal, store, native, enrich)[1]
        self.assertEqual(result["records"]["group"]["status"], "invalidated")
        store["records"]["group"]["endpoints"] = ["fact"]
        result = reconcile(sources, store, native, enrich)[1]
        self.assertEqual(result["records"]["group"]["reason"], "hyperedge_membership_changed")

    def test_bootstrap_does_not_equate_semantic_marker_with_conceptual_meaning(self):
        pin = {"id": "pin", "entity_kind": "pin_definition", "_origin": "semantic"}
        claim = {"id": "fact", "file_type": "rationale", "_origin": "ast",
                 "source_file": DOC, "source_location": "L2"}
        nodes = [pin, claim]
        links = [{"source": "pin", "target": "fact", "relation": "defines", "_origin": "semantic"},
                 {"source": "pin", "target": "fact", "relation": "describes", "_origin": "ast"},
                 {"source": "pin", "target": "fact", "relation": "unknown", "_origin": "semantic"}]
        graph = dict(nodes=nodes, links=links, hyperedges=[], built_at_commit="old")
        sources = FixtureSources({DOC: "title\nclaim"}, {})
        store, inventory = bootstrap(graph, "publication", sources, "digest")
        self.assertEqual({item["kind"] for item in store["records"].values()}, {"node", "relation"})
        self.assertEqual(len(inventory["reclassified_structural"]), 2)
        self.assertEqual(len(inventory["ambiguous"]), 1)


class SemanticIntegrationTests(unittest.TestCase):
    def execute(self, script, *args):
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / script), *map(str, args)],
                              cwd=ROOT, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace"))

    def test_official_bootstrap_and_reconciliation_are_isolated_and_reproducible(self):
        official = {name: (ROOT / "graphify-out" / name).read_bytes() for name in EXPORTS}
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            self.execute("update_graphify.py", "--revision", REVISION, "--output", work / "native")
            native = work / "native" / "native.json"
            enrichment = work / "enrichment.json"
            self.execute("enrich_graphify.py", "--native", native, "--output", enrichment)
            self.execute("reconcile_semantics.py", "bootstrap", "--output", work / "bootstrap")
            baseline = work / "bootstrap" / "semantic.json"
            inputs = {p: p.read_bytes() for p in (native, enrichment, baseline)}
            inventory = json.loads((work / "bootstrap" / "inventory.json").read_bytes())
            self.assertEqual(inventory["historical_counts"], {"node": 623, "relation": 1501, "hyperedge": 3})
            for name in ("first", "second"):
                self.execute("reconcile_semantics.py", "reconcile", "--semantic", baseline, "--native",
                             native, "--enrichment", enrichment, "--output", work / name)
            for name in ("semantic.json", "review.json"):
                self.assertEqual((work / "first" / name).read_bytes(), (work / "second" / name).read_bytes())
            report = json.loads((work / "first" / "review.json").read_bytes())
            self.assertIn("smartbird_percurso_comando", report["confirmed_ids"])
            self.assertTrue(all(report["records"][key]["status"] in CONFIRMED for key in report["confirmed_ids"]))
            self.assertTrue(all(path.read_bytes() == data for path, data in inputs.items()))
            self.assertEqual({name: (ROOT / "graphify-out" / name).read_bytes() for name in EXPORTS}, official)


if __name__ == "__main__":
    unittest.main()
