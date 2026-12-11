import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from candidate_graphify import verify_inventory_history
from compose_graphify import compose, projection
from enrich_graphify import enrich
from export_candidate import export, historical_comparison, validate_html
from semantic_store import sha
from update_graphify import select_sources
from validate_graphify import EXPORTS, SKETCHES


TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parents[1]
PYTHON_FILE = "tools/graphify/recursive.py"
DOC = "docs/behavior.md"


def fixture():
    sources = {p: b"void setup() {}\nvoid loop() {}\n" for p in SKETCHES}
    sources[PYTHON_FILE] = b"def walk():\n    walk()\n"
    sources[DOC] = b"Behavior from evidence.\n"
    blobs = {path: sha(data) for path, data in sources.items()}
    contents = {blobs[path]: data for path, data in sources.items()}
    nodes = [{"id": f"{i}-{label}", "label": label + "()", "source_file": p, "source_location": f"L{j}"}
             for i, p in enumerate(SKETCHES) for j, label in enumerate(("setup", "loop"), 1)]
    nodes.append({"id": "walk", "label": "walk()", "source_file": PYTHON_FILE, "source_location": "L1"})
    native = {"layer": "native", "schema_version": 1, "directed": True, "revision": "revision",
              "input_blobs": blobs, "nodes": nodes, "edges": [
                  {"source": "walk", "relation": "calls", "target": "walk", "source_file": PYTHON_FILE,
                   "source_location": "L2"},
                  {"source": "0-setup", "relation": "calls", "target": "0-loop", "source_file": SKETCHES[0],
                   "source_location": "L1"},
              ]}
    b = {"layer": "deterministic_enrichment", "schema_version": 1, "revision": "revision", "native_sha256": "digest",
         "operations": []}
    ref = {"path": DOC, "blob": blobs[DOC], "revision": "revision", "lines": [1, 1]}
    evidence = {"proof": {"content_sha256": sha(sources[DOC].rstrip(b"\n"))}}
    def record(kind, attrs, refs):
        return {"kind": kind, "attributes": attrs, "endpoints": refs, "validation": "preserved",
                "provenance": {}, "support": [["proof"]], "origin_revision": "source"}
    store = {"layer": "semantic", "schema_version": 1, "revision": "revision", "structural_endpoints": {},
             "evidence": evidence, "records": {
                 "fact": record("node", {"label": "Assertion", "file_type": "rationale"}, []),
                 "he": record("hyperedge", {"relation": "participate_in", "label": "Context"}, ["fact", "0-setup"])}}
    review = {"revision": "revision", "confirmed_ids": ["fact", "he"],
              "records": {k: {"status": "preserved", "support": [["proof"]], "endpoints": {}}
                          for k in store["records"]},
              "evidence": {"proof": {"after": ref, "status": "preserved"}}}
    return native, b, store, review, contents


def add_relation(kind, native, enrichment, row=2, source="0-setup", target="0-loop", refs=()):
    path = SKETCHES[0]
    raw = (b"void setup() {}", b"void loop() {}")[row - 1]
    proof = {"path": path, "blob": native["input_blobs"][path], "start": [row, 1],
             "end": [row, len(raw) + 1], "sha256": sha(raw)}
    op = {"operation": "add_edge", "rule": "test.syntax", "identity": [source, kind, target],
          "reason": "Evidence fixture", "evidence": [proof], "native_refs": list(refs),
          "value": {"source": source, "relation": kind, "target": target, "source_file": path,
                    "source_location": f"L{row}"}}
    enrichment["operations"].append(op)
    return op


class CompositionTests(unittest.TestCase):
    def test_inventory_edits_must_keep_historical_records_and_proofs(self):
        _, _, previous, _, _ = fixture()
        previous["records"]["fact"]["last_confirmed_revision"] = "checked"
        revised = copy.deepcopy(previous)
        revised["records"].pop("he")
        revised["records"]["fact"].pop("last_confirmed_revision")
        revised["evidence"]["proof"]["content_sha256"] = "replacement"
        validation = {"errors": []}
        verify_inventory_history(revised, previous, validation)
        self.assertCountEqual(
            [(row["code"], row["item"]["id"]) for row in validation["errors"]],
            [("missing_inventory_history", "he"), ("changed_inventory_history", "fact"),
             ("changed_inventory_history", "proof")],
        )

    def test_revised_proof_retains_exact_archived_evidence(self):
        _, _, previous, _, _ = fixture()
        obsolete = previous["evidence"]["proof"]
        revised = copy.deepcopy(previous)
        revised["evidence"] = {"successor": {"supersedes": {"proof": copy.deepcopy(obsolete)}}}
        validation = {"errors": []}
        verify_inventory_history(revised, previous, validation)
        self.assertFalse(validation["errors"])
        revised["evidence"]["successor"]["supersedes"]["proof"]["content_sha256"] = "changed"
        verify_inventory_history(revised, previous, validation)
        self.assertEqual(validation["errors"][0]["code"], "missing_inventory_history")

    def test_export_writes_utf8_html_with_lf(self):
        from graphify.exporters.html_large import to_large_html

        native, enrichment, store, review, contents = fixture()
        graph, validation = compose(native, "digest", enrichment, store, review, store, contents.__getitem__)
        self.assertFalse(validation["errors"])

        expected = b""

        def render_with_crlf(view, communities, output_path, **options):
            nonlocal expected
            to_large_html(view, communities, output_path, **options)
            html = Path(output_path)
            data = html.read_text(encoding="utf-8")
            expected = data.encode("utf-8")
            html.write_bytes(data.replace("\n", "\r\n").encode("utf-8"))

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "export"
            with patch("graphify.exporters.html_large.to_large_html", side_effect=render_with_crlf):
                export(destination, graph, {"historical_hyperedges": []})
            html = (destination / "graph.html").read_bytes()
        self.assertFalse(b"\r\n" in html, "HTML contains CRLF")
        self.assertIn("SmartBird — grafo candidato".encode("utf-8"), html)
        self.assertEqual(html, expected)

    def test_historical_mapping_preserves_the_id_of_a_revised_semantic_claim(self):
        source = {"id": "workflow", "label": "graphify-test.yml"}
        historical_fact = {"id": "fact", "label": "Validation is offline"}
        current_fact = {"id": "fact", "label": "Linux validation is offline",
                        "provenance": [{"layer": "C", "record": "fact"}]}
        link = {"source": "workflow", "target": "fact", "relation": "evidences"}
        historical = {"nodes": [source, historical_fact], "links": [link], "hyperedges": []}
        candidate = {"nodes": [source, current_fact], "links": [{**link, "evidence": []}], "hyperedges": []}
        validation = {"suppressed": [], "warnings": []}
        review = {"structural_endpoints": {}, "records": {}, "confirmed_ids": ["fact"]}

        report = historical_comparison(candidate, historical, review, validation)
        self.assertEqual(report["historical_nodes_mapped"], 2)
        self.assertFalse(report["historical_link_gaps"])

        review["confirmed_ids"] = []
        report = historical_comparison(candidate, historical, review, validation)
        self.assertEqual(report["historical_nodes_mapped"], 1)
        self.assertEqual(len(report["historical_link_gaps"]), 1)

    def test_historical_aliases_require_a_matching_occurrence_and_endpoint(self):
        nodes = [
            {"id": "src", "label": "code()", "source_file": "firmware/test.ino"},
            {"id": "lib", "label": "Bus.h", "scope": "external"},
        ]
        old_nodes = [nodes[0], {"id": "old", "label": "Bus.h", "entity_kind": "external_dependency"}]
        historical = {"nodes": old_nodes, "hyperedges": [], "links": [
            {"source": "src", "target": "old", "relation": "imports", "source_file": "firmware/test.ino",
             "source_location": "L2"},
            {"source": "src", "target": "old", "relation": "references", "source_file": "firmware/test.ino",
             "source_location": "L3"},
        ]}
        candidate = {"nodes": nodes, "hyperedges": [], "links": [
            {"source": "src", "target": "lib", "relation": "imports", "source_file": "firmware/test.ino",
             "evidence": [{"path": "firmware/test.ino", "start": [2, 1]}]},
            {"source": "src", "target": "lib", "relation": "references", "source_file": "firmware/test.ino",
             "evidence": [{"path": "firmware/test.ino", "start": [4, 1]}]},
        ]}
        report = historical_comparison(candidate, historical, {"structural_endpoints": {},
                                       "confirmed_ids": [], "records": {}}, {"suppressed": [], "warnings": []})
        self.assertEqual(len(report["identity_aliases"]), 1)
        self.assertEqual(report["historical_link_gaps"][0]["identity"][1], "references")

    def test_parallel_types_multiple_evidence_semantics_and_real_recursion(self):
        native, b, store, review, contents = fixture()
        add_relation("calls", native, b)
        add_relation("references", native, b)
        graph, validation = compose(native, "digest", b, store, review, store, contents.__getitem__)
        self.assertFalse(validation["errors"])
        edges = {(e["source"], e["relation"], e["target"]): e for e in graph["links"]}
        self.assertEqual(len(edges[("0-setup", "calls", "0-loop")]["evidence"]), 2)
        self.assertIn(("0-setup", "references", "0-loop"), edges)
        self.assertIn(("walk", "calls", "walk"), edges)
        self.assertEqual(graph["hyperedges"][0]["nodes"], ["fact", "0-setup"])
        self.assertNotIn("walk", {n["id"] for n in projection(graph)["nodes"]})
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "export"
            export(destination, graph, {"historical_hyperedges": []})
            validate_html(destination / "graph.html", graph)
            self.assertEqual(json.loads((destination / "graph.json").read_bytes())["links"], graph["links"])

    def test_suppression_requires_matching_site_and_replacement(self):
        native, b, store, review, contents = fixture()
        replacement = add_relation("calls", native, b, row=1, target="1-loop", refs=["edge:1"])
        b["operations"].append({"operation": "suppress_edge", "rule": replacement["rule"],
                                "identity": ["0-setup", "calls", "0-loop"], "reason": "Endpoint corrected",
                                "evidence": replacement["evidence"], "native_refs": ["edge:1"]})
        graph, report = compose(native, "digest", b, store, review, store, contents.__getitem__)
        self.assertFalse(report["errors"])
        self.assertNotIn(("0-setup", "0-loop"), {(e["source"], e["target"]) for e in graph["links"]})
        b["operations"].pop(0)
        _, failure = compose(native, "digest", b, store, review, store, contents.__getitem__)
        self.assertIn("suppression_without_replacement", {e["code"] for e in failure["errors"]})

    def test_revision_dangling_endpoint_and_bad_evidence_fail_individually(self):
        native, b, store, review, contents = fixture()
        b["revision"] = "stale"
        add_relation("references", native, b, target="missing")
        add_relation("documents", native, b)["evidence"][0]["sha256"] = "forged"
        _, report = compose(native, "digest", b, store, review, store, contents.__getitem__)
        self.assertTrue({"revision_mismatch", "dangling_relation", "evidence_hash_mismatch"} <=
                        {e["code"] for e in report["errors"]})

    def test_pending_approved_semantic_is_excluded_without_blocking_approval(self):
        native, b, store, review, contents = fixture()
        baseline = copy.deepcopy(store)
        for key, row in review["records"].items():
            row.update(status="review_required", reason="relevant_evidence_or_endpoint_needs_review")
            store["records"][key].update(validation=row["status"], last_confirmed_revision="revision")
        review["evidence"]["proof"].update(status="review_required", reason="evidence_content_changed")
        review["confirmed_ids"] = []
        graph, report = compose(native, "digest", b, store, review, baseline, contents.__getitem__)
        self.assertFalse(graph["hyperedges"])
        self.assertNotIn("fact", {n["id"] for n in graph["nodes"]})
        self.assertFalse(report["errors"])
        self.assertEqual(report["semantic_status"], "pending")
        self.assertEqual([row["id"] for row in report["semantic_pending"]], ["fact", "he"])

    def test_pending_record_cannot_clear_a_previous_confirmation(self):
        native, b, store, review, contents = fixture()
        store["records"]["fact"]["last_confirmed_revision"] = "previous"
        baseline = copy.deepcopy(store)
        review["confirmed_ids"] = []
        for key, row in review["records"].items():
            row.update(status="review_required", reason="relevant_evidence_or_endpoint_needs_review")
            store["records"][key]["validation"] = row["status"]
        del store["records"]["fact"]["last_confirmed_revision"]
        store["records"]["he"]["last_confirmed_revision"] = "revision"
        _, report = compose(native, "digest", b, store, review, baseline, contents.__getitem__)
        self.assertIn({"code": "semantic_confirmation_lost", "item": "fact"},
                      report["errors"])

    def test_pending_status_cannot_cover_bad_evidence_or_unreviewed_membership(self):
        native, b, store, review, contents = fixture()
        baseline = copy.deepcopy(store)
        review["integrity_errors"] = [{"code": "stored_evidence_hash_mismatch", "item": "proof"}]
        review["records"]["he"].update(status="review_required", reason="hyperedge_membership_changed")
        store["records"]["he"].update(validation="review_required", last_confirmed_revision="revision")
        review["confirmed_ids"].remove("he")
        _, report = compose(native, "digest", b, store, review, baseline, contents.__getitem__)
        self.assertEqual(report["semantic_pending"], [])
        self.assertTrue({"stored_evidence_hash_mismatch", "semantic_continuity"} <=
                        {row["code"] for row in report["errors"]})

    def test_pending_relation_still_requires_two_distinct_endpoints(self):
        native, b, store, review, contents = fixture()
        baseline = copy.deepcopy(store)
        store["records"]["bad"] = {**store["records"]["fact"], "kind": "relation",
                                   "endpoints": ["fact"], "validation": "review_required"}
        review["records"]["bad"] = {"status": "review_required",
                                    "reason": "relevant_evidence_or_endpoint_needs_review",
                                    "support": [["proof"]], "endpoints": {"fact": "preserved"}}
        _, report = compose(native, "digest", b, store, review, baseline, contents.__getitem__)
        self.assertIn({"code": "invalid_semantic_record", "item": "bad"}, report["errors"])
        self.assertFalse(report["semantic_pending"])

    def test_structural_rules_html_hardware_and_corpus_exclusion(self):
        sources = {"apps/web/index.html": b'<script src="app.js"></script>',
                   "apps/web/app.js": b"const on = true;",
                   "docs/build.md": b"[Declaration](../firmware/pins.h#L1)",
                   "firmware/pins.h": b"constexpr uint8_t BUTTON = 4;\nconstexpr uint8_t TIMEOUT = 10;",
                   "firmware/run.cpp": b'#include "pins.h"\nvoid run(){ pinMode(BUTTON, INPUT); }'}
        native = {"input_blobs": {p: sha(v) for p, v in sources.items()}, "nodes": [], "edges": [],
                  "revision": "revision"}
        result = enrich(native, {p: data for p, data in sources.items() if p.startswith("firmware/")}, sources)
        labels = {op["value"]["label"] for op in result["operations"] if op["operation"] == "add_node"}
        self.assertTrue({"index.html", "D4 · BUTTON", "TIMEOUT"} <= labels)
        self.assertTrue({"cites", "loads", "defines", "uses_pin"} <=
                        {op["value"]["relation"] for op in result["operations"] if op["operation"] == "add_edge"})
        tree = b"100644 blob a\ttools/graphify/data/semantic.json\0"
        self.assertEqual(select_sources(tree), {})


class CandidateIntegrationTests(unittest.TestCase):
    def test_complete_pipeline_reproduces_and_preserves_published_artifacts(self):
        before = {name: (ROOT / "graphify-out" / name).read_bytes() for name in EXPORTS}
        baseline_path = TOOLS / "data" / "semantic.json"
        before_baseline = baseline_path.read_bytes()
        original = json.loads(before_baseline)["records"]
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "candidate"
            proc = subprocess.run([sys.executable, "-B", str(TOOLS / "candidate_graphify.py"),
                                   "--revision", "HEAD", "--output", str(out)], cwd=ROOT,
                                  capture_output=True, timeout=300)
            report = json.loads((out / "validation.json").read_bytes())
            self.assertEqual(proc.returncode, 0, report["errors"])
            self.assertTrue(report["reproducibility"]["identical"])
            self.assertTrue(all(check["ok"] for check in report["graphify_queries"]))
            graph = json.loads((out / "graph.json").read_bytes())
            review = json.loads((out / "semantic-review.json").read_bytes())
            reconciled = json.loads((out / "semantic-reconciled.json").read_bytes())
            self.assertTrue(original.keys() <= reconciled["records"].keys())
            self.assertEqual(len(graph["hyperedges"]), sum(
                review["records"][key]["kind"] == "hyperedge" for key in review["confirmed_ids"]))
            self.assertNotIn("fact_opção_de_lembrar_acesso_grava_configurações_de_conexão_no_localstorage_inclusive_a_senha",
                             review["confirmed_ids"])
            self.assertTrue(all((out / artifact).is_file() for artifact in EXPORTS))
        self.assertEqual((TOOLS / "data" / "semantic.json").read_bytes(), before_baseline)
        for name, data in before.items():
            self.assertEqual((ROOT / "graphify-out" / name).read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
