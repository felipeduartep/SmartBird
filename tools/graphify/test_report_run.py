import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from report_run import validation_summary


class ValidationSummaryTests(unittest.TestCase):
    def test_cli_writes_utf8_under_a_legacy_console_encoding(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "validation.json").write_text(json.dumps({
                "status": "failed", "errors": [{"code": "dangling_relation", "item": ["a", "references", "b"]}],
            }), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).with_name("report_run.py")), directory,
                 "--revision", "abc", "--state", "blocked"],
                capture_output=True, env={**os.environ, "PYTHONIOENCODING": "cp1252"}, check=True,
            )
        self.assertIn("Graphify — Resultado", result.stdout.decode("utf-8"))

    def test_pending_records_show_proof_locations_and_dependent_records(self):
        validation = {
            "revision": "abc", "status": "passed", "errors": [], "warnings": [],
            "metrics": {"full": {"nodes": 12, "links": 24, "hyperedges": 1}},
            "semantic_pending": [
                {"id": "fact", "reason": "meaning_changed", "support": [["proof"]]},
                {"id": "relation", "reason": "endpoint_pending", "support": [], "endpoints": {"fact": "review_required"}},
            ],
        }
        review = {"evidence": {"proof": {
            "before": {"path": "docs/old.md", "lines": [5, 6]},
            "after": {"path": "docs/new.md", "lines": [9, 10]},
            "reason": "evidence_content_changed", "excerpt": "raw source must stay out",
        }}}
        summary = validation_summary(validation, review, "main", "direct", "eligible")
        for value in ("abc", "12 nós", "24 relações", "docs/old.md:5", "docs/new.md:9",
                      "evidence_content_changed", "relation", "Aguardando publicação"):
            self.assertIn(value, summary)
        self.assertNotIn("raw source must stay out", summary)

    def test_broken_relation_shows_metadata_even_when_generation_fails(self):
        validation = {"revision": "abc", "status": "failed", "errors": [{
            "code": "dangling_relation", "item": ["a", "references", "b"],
            "missing_endpoints": ["b"], "locations": ["docs/guide.md:1"],
        }, {"code": "pipeline_failed", "item": "raw traceback must stay out"}]}
        summary = validation_summary(validation, {}, "abc", "direct", "blocked")
        for value in ("dangling_relation", "source=a", "relation=references", "target=b", "Endpoint ausente",
                      "docs/guide.md:1", "recusada"):
            self.assertIn(value, summary)
        self.assertNotIn("raw traceback must stay out", summary)

    def test_pending_structural_endpoint_shows_proof_locations(self):
        validation = {"semantic_pending": [{"id": "relation", "reason": "endpoint_pending",
                                            "endpoints": {"endpoint": "unresolved"}, "support": [["proof"]]}]}
        review = {"evidence": {"proof": {"status": "preserved"}}, "structural_endpoints": {"endpoint": {
            "reason": "endpoint_missing_from_a_b", "status": "unresolved", "source": {
                "before": {"path": "app.js", "lines": [5, 5]}, "after": {"path": "app.js", "lines": [9, 9]},
            },
        }}}
        summary = validation_summary(validation, review, "abc", "direct", "eligible")
        for value in ("endpoint_missing_from_a_b", "app.js:5", "app.js:9"):
            self.assertIn(value, summary)

    def test_missing_diagnostics_and_current_publication_are_distinct(self):
        current = validation_summary({}, {}, "abc", "direct", "current")
        missing = validation_summary({}, {}, "abc", "direct", "missing")
        self.assertIn("Grafo já atualizado", current)
        self.assertIn("sem relatório", missing)
