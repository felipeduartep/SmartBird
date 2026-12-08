import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

from native_extract import normalize_missing_file_ids, normalize_paths, relative_source, run
from update_graphify import extract_revision, git, select_sources, write_json
from validate_graphify import EXPORTS, SKETCHES


TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parents[1]
REFERENCE = "9c597b4a2d63bfa6abbcdea32f949320336ce24a"


def read_json(path):
    return json.loads(path.read_bytes())


class NativeUnitTests(unittest.TestCase):
    def test_missing_markdown_file_id_is_portable_and_still_unresolved(self):
        from graphify.extractors.base import _make_id

        for root in (PureWindowsPath("C:/TEMP/WORK"), Path("/tmp/run")):
            with self.subTest(root=root):
                edge = {"relation": "references", "source": "document",
                        "target": _make_id(str(root / "docs" / "missing.md"))}
                normalize_missing_file_ids([], [edge], root)
                self.assertEqual(edge["target"], "missing_file:docs_missing_md")

    def test_selects_authored_sources_and_excludes_generated_files(self):
        selected = [".graphifyrc", "apps/web/app.js", "docs/guia.md",
                    ".github/workflows/graphify-test.yml", "firmware/esp8266/esp8266.ino"]
        ignored = ["graphify-out/graph.json", "docs/graphify-out/cache/input.json",
                   "apps/web/dist/build.js", ".env", "a.out"]
        tree = b"".join(f"100644 blob id\t{path}\0".encode() for path in selected + ignored)
        tree += b"120000 blob id\tapps/web/link.js\0"
        self.assertEqual(list(select_sources(tree)), selected)

    def test_normalizes_windows_linux_and_nested_provenance(self):
        rel = "firmware/esp8266/esp8266.ino"
        win = PureWindowsPath("C:/Temp/Scan")
        self.assertEqual(relative_source(r"c:\TEMP\scan\firmware\esp8266\esp8266.ino", win), rel)
        self.assertEqual(relative_source(f"/tmp/scan/{rel}", "/tmp/scan"), rel)
        self.assertEqual(normalize_paths({"metadata": {"file": rel.replace("/", "\\")}}, "/tmp"),
                         {"metadata": {"file": rel}})
        for path in ("../secret.cpp", "/tmp/other/secret.cpp", "D:/other/secret.cpp"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                relative_source(path, win)

    def test_extractor_failure_prevents_native_result(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            snapshot = work / "source"
            nodes = []
            for index, sketch in enumerate(SKETCHES):
                path = snapshot / sketch
                path.parent.mkdir(parents=True)
                path.write_text("void setup() {}\nvoid loop() {}\n", encoding="utf-8")
                nodes.extend({"id": f"{index}_{name}", "label": f"{name}()", "source_file": sketch,
                              "source_location": f"L{line}"}
                             for line, name in enumerate(("setup", "loop"), 1))
            write_json(work / "input.json", {"revision": REFERENCE, "blobs": {}})
            detection = {"files": {"code": [snapshot / p for p in SKETCHES],
                                   "document": [], "paper": []}}
            extraction = {"nodes": nodes, "edges": [], "failed_sources": [snapshot / "broken.cpp"],
                          "skipped_sources": []}
            with (patch("native_extract.verify_environment", return_value={}),
                  patch("graphify.detect.detect", return_value=detection),
                  patch("graphify.extract.extract", return_value=extraction)):
                self.assertEqual(run(snapshot, work), 1)
            self.assertFalse((work / "native.json").exists())
            self.assertEqual(read_json(work / "diagnostics.json")["failed_sources"], ["broken.cpp"])

    def test_worker_failure_and_snapshot_isolation(self):
        def fail(command, **kwargs):
            snapshot = kwargs["cwd"]
            self.assertFalse(snapshot.is_relative_to(REPO))
            self.assertFalse((snapshot / "graphify-out").exists())
            self.assertTrue((snapshot / ".graphifyrc").is_file())
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            return subprocess.CompletedProcess(command, 1, "", "injected failure")

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with (patch("update_graphify.git", side_effect=[b"100644 blob id\t.graphifyrc\0",
                                                          b"language.ino=.cpp\n"]),
                  patch("update_graphify.subprocess.run", side_effect=fail)):
                self.assertEqual(extract_revision(REPO, REFERENCE, output), 1)
            report = read_json(output / "run.json")
            self.assertEqual(report["status"], "error")
            self.assertIn("injected failure", report["stderr"])
            self.assertFalse((output / "native.json").exists())


class NativeIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.official = {name: (REPO / "graphify-out" / name).read_bytes() for name in EXPORTS}
        cls.runs = [Path(directory.name) / name for name in ("first", "second")]
        for output in cls.runs:
            proc = subprocess.run([sys.executable, "-B", str(TOOLS / "update_graphify.py"),
                                   "--repo", str(REPO / "firmware"), "--revision", REFERENCE,
                                   "--output", str(output)], capture_output=True)
            if proc.returncode:
                message = output / "run.json"
                raise AssertionError(message.read_text(encoding="utf-8") if message.exists()
                                     else proc.stderr.decode(errors="replace"))
        cls.native = read_json(cls.runs[0] / "native.json")
        cls.report = read_json(cls.runs[0] / "run.json")

    def test_recognizes_both_sketches_with_original_paths(self):
        for sketch, count in zip(SKETCHES, (2, 19)):
            with self.subTest(sketch=sketch):
                inventory = self.report["sketches"][sketch]
                self.assertTrue(inventory["ok"])
                self.assertEqual(len(inventory["expected"]), count)
                self.assertIn(sketch, self.native["extract_targets"])
                alias = sketch.removesuffix(".ino") + ".cpp"
                self.assertFalse(any(node.get("source_file") == alias for node in self.native["nodes"]))

    def test_intermediate_contains_only_selected_committed_inputs(self):
        self.assertEqual(self.native["revision"], REFERENCE)
        self.assertIn("apps/web/app.js", self.native["input_blobs"])
        self.assertIn("docs/documento-mestre.md", self.native["extract_targets"])
        self.assertNotIn("a.out", self.native["input_blobs"])
        self.assertTrue(all(not path.startswith("graphify-out/") for path in self.native["input_blobs"]))
        self.assertTrue(all(not (node.get("source_file") or "").startswith("graphify-out/")
                            for node in self.native["nodes"]))
        self.assertEqual(self.native["layer"], "native")
        self.assertEqual(self.native["hyperedges"], [])

    def test_preserves_official_files_and_rejects_worktree_output(self):
        for name, before in self.official.items():
            with self.subTest(artifact=name):
                self.assertEqual((REPO / "graphify-out" / name).read_bytes(), before)
                published = git(REPO, "cat-file", "blob", f"373b85c:graphify-out/{name}")
                self.assertEqual(before.replace(b"\r\n", b"\n"), published.replace(b"\r\n", b"\n"))
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "update_graphify.py"),
                               "--output", str(REPO / "graphify-out")], capture_output=True)
        self.assertEqual(proc.returncode, 2)

    def test_two_full_extractions_have_identical_intermediates(self):
        first, second = self.runs
        self.assertEqual((first / "native.json").read_bytes(), (second / "native.json").read_bytes())
        for path in self.runs:
            report = read_json(path / "run.json")
            self.assertIn("AST cache: 0/", report["stdout"])
            self.assertEqual(report["status"], "ok")
            self.assertFalse(report["failed_sources"])

    def test_known_native_self_loops_are_reported_and_preserved(self):
        self.assertEqual(len(self.report["self_loops"]), 4)
        self.assertTrue(all(loop["known"] for loop in self.report["self_loops"]))
        self.assertEqual(sum(e["source"] == e["target"] for e in self.native["edges"]), 4)


if __name__ == "__main__":
    unittest.main()
