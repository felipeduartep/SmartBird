import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from candidate_graphify import ARTIFACTS, official_files, resolve_revision, verify_publication
from publish_graphify import INVENTORY, MAIN, approved_files, inventory_digest, publication_is_current, publish
from semantic_store import sha
from update_graphify import git, write_json


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.remote = self.root / "remote.git"
        self.repo = self.root / "checkout"
        self.candidate = self.root / "candidate"
        self.candidate.mkdir()
        git(self.root, "init", "--bare", "--initial-branch=main", str(self.remote))
        git(self.root, "clone", str(self.remote), str(self.repo))
        git(self.repo, "config", "core.autocrlf", "false")
        for path in ("graphify-out", "tools/graphify/data", "docs"):
            (self.repo / path).mkdir(parents=True)
        for name in ARTIFACTS:
            (self.repo / "graphify-out" / name).write_bytes(b"official\n")
        write_json(self.repo / INVENTORY, {"records": {}})
        (self.repo / "docs/source.md").write_bytes(b"source\n")
        self.revision = self.commit("source")
        git(self.repo, "push", "origin", "HEAD:main")
        self.build_candidate(self.revision)

    def commit(self, message):
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", message)
        return resolve_revision(self.repo, "HEAD")

    def build_candidate(self, revision, *, passed=True, pending=False):
        write_json(self.candidate / "graph.json", {"built_at_commit": revision})
        for name in ("graph.html", "GRAPH_REPORT.md"):
            (self.candidate / name).write_bytes(b"approved\n")
        inventory = self.candidate / "semantic-reconciled.json"
        record = ({"validation": "review_required", "last_confirmed_revision": self.revision}
                  if pending else {"validation": "preserved"})
        write_json(inventory, {"revision": revision, "records": {"fact": record}})
        hashes = {name: sha((self.candidate / name).read_bytes()) for name in ARTIFACTS}
        intermediate = {"semantic": sha(inventory.read_bytes())}
        write_json(self.candidate / "validation.json", {
            "status": "passed" if passed else "failed", "revision": revision,
            "semantic_pending": [{"id": "fact", "status": "review_required"}] if pending else [],
            "errors": [] if passed else [{"code": "semantic_continuity"}], "reproducibility": {
                "identical": True, "first": hashes, "second": hashes,
                "first_intermediates": intermediate, "second_intermediates": intermediate,
            },
        })

    def assert_remote_at(self, revision):
        self.assertEqual(resolve_revision(self.remote, MAIN), revision)

    def test_approved_bundle_and_next_baseline(self):
        publish(self.repo, self.revision, self.candidate)
        head = resolve_revision(self.repo, "HEAD")
        self.assert_remote_at(head)
        self.assertEqual(resolve_revision(self.repo, "HEAD^"), self.revision)
        paths = git(self.repo, "diff", "--name-only", "HEAD^", "HEAD").decode().splitlines()
        self.assertEqual(set(paths), {INVENTORY, *(f"graphify-out/{name}" for name in ARTIFACTS)})
        store = json.loads((self.repo / INVENTORY).read_bytes())
        diagnostic = {"errors": []}
        verify_publication(self.repo, head, official_files(self.repo), store["publication"], diagnostic)
        self.assertFalse(diagnostic["errors"])
        self.assertEqual(store["records"]["fact"]["validation"], "preserved")
        self.build_candidate(head)
        publish(self.repo, head, self.candidate)
        self.assert_remote_at(head)
        self.assertEqual(resolve_revision(self.repo, "HEAD"), head)
        (self.repo / "graphify-out/graph.html").write_bytes(b"tampered\n")
        bad = self.commit("derived artifact changed")
        verify_publication(self.repo, bad, official_files(self.repo), store["publication"], diagnostic)
        self.assertEqual(diagnostic["errors"], [
            {"code": "revision_official_baseline_mismatch", "item": "graph.html"},
        ])

    def test_approved_bundle_keeps_pending_record_and_last_confirmation(self):
        self.build_candidate(self.revision, pending=True)
        state = json.loads(approved_files(self.candidate, self.revision)[INVENTORY])
        self.assertEqual(state["records"]["fact"], {
            "validation": "review_required", "last_confirmed_revision": self.revision,
        })

    def test_current_publication_requires_matching_corpus_inventory_and_artifacts(self):
        self.assertFalse(publication_is_current(self.repo, self.revision))
        publish(self.repo, self.revision, self.candidate)
        self.assertTrue(publication_is_current(self.repo, resolve_revision(self.repo, "HEAD")))
        (self.repo / ".unrelated").write_bytes(b"outside corpus\n")
        self.assertTrue(publication_is_current(self.repo, self.commit("outside corpus")))
        (self.repo / "graphify-out/graph.html").write_bytes(b"tampered\n")
        self.assertFalse(publication_is_current(self.repo, self.commit("broken artifact")))

    def test_manually_reviewed_inventory_is_not_considered_published_even_with_new_digest(self):
        publish(self.repo, self.revision, self.candidate)
        store = json.loads((self.repo / INVENTORY).read_bytes())
        store["records"]["fact"]["validation"] = "review_required"
        write_json(self.repo / INVENTORY, store)
        self.assertFalse(publication_is_current(self.repo, self.commit("inventory review")))
        store["publication"]["inventory_sha256"] = inventory_digest(store)
        write_json(self.repo / INVENTORY, store)
        self.assertFalse(publication_is_current(self.repo, self.commit("digest edited")))

    def test_failed_validation_and_tampered_candidate_preserve_official_files(self):
        original = official_files(self.repo)
        self.build_candidate(self.revision, passed=False)
        with self.assertRaisesRegex(ValueError, "validação"):
            publish(self.repo, self.revision, self.candidate)
        self.build_candidate(self.revision)
        (self.candidate / "semantic-reconciled.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "hashes"):
            publish(self.repo, self.revision, self.candidate)
        self.assert_remote_at(self.revision)
        self.assertEqual(official_files(self.repo), original)

    def test_stale_candidate_leaves_the_new_main_intact(self):
        (self.repo / "docs/source.md").write_bytes(b"new source\n")
        newer = self.commit("main advanced")
        git(self.repo, "push", "origin", "HEAD:main")
        git(self.repo, "checkout", "--detach", self.revision)
        with self.assertRaisesRegex(ValueError, "desatualizado"):
            publish(self.repo, self.revision, self.candidate)
        self.assert_remote_at(newer)

    def test_rewind_between_check_and_push_is_rejected(self):
        older = self.revision
        (self.repo / "docs/source.md").write_bytes(b"next source\n")
        source = self.commit("next source")
        git(self.repo, "push", "origin", "HEAD:main")
        self.build_candidate(source)

        def rewind_after_check(repo, *args):
            result = git(repo, *args)
            if args[0] == "ls-remote":
                git(self.remote, "update-ref", MAIN, older, source)
            return result

        with patch("publish_graphify.git", side_effect=rewind_after_check):
            with self.assertRaises(subprocess.CalledProcessError):
                publish(self.repo, source, self.candidate)
        self.assert_remote_at(older)

    def test_remote_rejection_preserves_the_official_revision(self):
        hook = self.remote / "hooks/pre-receive"
        hook.write_bytes(b"#!/bin/sh\necho 'Graphify test: write denied' >&2\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaises(subprocess.CalledProcessError):
            publish(self.repo, self.revision, self.candidate)
        self.assert_remote_at(self.revision)


if __name__ == "__main__":
    unittest.main()
