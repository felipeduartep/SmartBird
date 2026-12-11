import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from enrich_graphify import enrich, enrich_revision
from update_graphify import git
from validate_graphify import EXPORTS, SKETCHES


TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parents[1]
REVISION = "35c79b25dd514e4021dc6b251412083e6128841f"


def exercise(sources, nodes=(), edges=()):
    sources = {path: data.encode("utf-8") for path, data in sources.items()}
    native = {"nodes": list(nodes), "edges": list(edges), "revision": "fixture",
              "input_blobs": {path: hashlib.sha256(data).hexdigest() for path, data in sources.items()}}
    return enrich(native, sources)


def operations(result, action):
    return [op for op in result["operations"] if op["operation"] == action]


def identities(result):
    return {op["value"]["id"]: op["value"]["label"] for op in operations(result, "add_node")}


def named_edges(result):
    names = identities(result)
    return {(names.get(src, src), rel, names.get(dst, dst)) for src, rel, dst in
            (op["identity"] for op in operations(result, "add_edge"))}


class RepositoryResourceTests(unittest.TestCase):
    def test_tracked_txt_links_repair_native_references_and_reuse_file_nodes(self):
        path = "apps/web/vendor/README.md"
        edl = "apps/web/vendor/EDL-1.0.txt"
        epl = "apps/web/vendor/EPL-1.0.txt"
        inputs = {path: b"[EDL](EDL-1.0.txt) [EPL](EPL-1.0.txt)\n[Missing](missing.txt)\n",
                  edl: b"EDL license\n", epl: b"EPL license\n"}
        blobs = {name: hashlib.sha256(raw).hexdigest() for name, raw in inputs.items()}
        native = {"revision": "fixture", "input_blobs": blobs, "extract_targets": [path],
                  "nodes": [{"id": "readme", "label": "README.md", "source_file": path},
                            {"id": "existing-epl", "label": "EPL-1.0.txt", "source_file": epl}],
                  "edges": [{"source": "readme", "relation": "references", "target": target,
                             "source_file": path, "source_location": location}
                            for target, location in [("apps_web_vendor_edl_1_0", "L1"),
                                                     ("apps_web_vendor_epl_1_0", "L1"),
                                                     ("missing_file:apps_web_vendor_missing_txt", "L2")]]}
        result = enrich_revision(native, {blobs[name]: raw for name, raw in inputs.items()}.__getitem__)
        [new_file] = operations(result, "add_node")
        self.assertEqual(new_file["value"]["source_file"], edl)
        self.assertEqual(new_file["evidence"], [{"path": edl, "blob": blobs[edl], "mode": "whole_blob",
                                                "sha256": hashlib.sha256(inputs[edl]).hexdigest()}])

        removed = {tuple(op["native_refs"]): op for op in operations(result, "suppress_edge")}
        self.assertEqual(set(removed), {("edge:0",), ("edge:1",)})
        added = {tuple(op["identity"]): op for op in operations(result, "add_edge")}
        for ref, dest in (("edge:0", new_file["identity"]), ("edge:1", "existing-epl")):
            replacement = added["readme", "references", dest]
            self.assertIn(ref, replacement["native_refs"])
            self.assertEqual(replacement["rule"], removed[(ref,)]["rule"])
            self.assertEqual(replacement["evidence"][0], removed[(ref,)]["evidence"][0])

    def test_colliding_markdown_targets_at_the_same_site_are_not_guessed(self):
        path = "apps/web/vendor/README.md"
        license_path = "apps/web/vendor/LICENSE.txt"
        inputs = {path: b"[Missing](LICENSE.md) [License](LICENSE.txt)\n", license_path: b"License\n"}
        blobs = {name: hashlib.sha256(raw).hexdigest() for name, raw in inputs.items()}
        native = {"revision": "fixture", "input_blobs": blobs, "extract_targets": [path],
                  "nodes": [{"id": "readme", "label": "README.md", "source_file": path}],
                  "edges": [{"source": "readme", "relation": "references", "target": "apps_web_vendor_license",
                             "source_file": path, "source_location": "L1"}]}
        result = enrich_revision(native, {blobs[name]: raw for name, raw in inputs.items()}.__getitem__)
        self.assertFalse(operations(result, "suppress_edge"))
        self.assertTrue(all(op["value"]["relation"] == "cites" for op in operations(result, "add_edge")))


class JavaScriptTests(unittest.TestCase):
    def test_object_receivers_and_homonymous_methods(self):
        result = exercise({"app.js": """const a = {
  begin() { this.run(); b.run(); },
  run() {}
};
const b = { run() {} };
"""})
        methods = {o["value"]["qualified_name"]: o["value"]["id"] for o in operations(result, "add_node")
                   if o["value"]["entity_kind"] == "js_method"}
        self.assertNotEqual(methods["a.run"], methods["b.run"])
        edges = {tuple(o["identity"]) for o in operations(result, "add_edge")}
        self.assertIn((methods["a.begin"], "calls", methods["a.run"]), edges)
        self.assertIn((methods["a.begin"], "calls", methods["b.run"]), edges)

    def test_callback_arguments_and_options_preserve_lexical_this(self):
        result = exercise({"app.js": """const service = {
  run() {
    defer(() => this.run());
    open({close: () => this.run()});
    defer(function () { this.run(); });
  }
};"""})
        links = operations(result, "add_edge")
        registrations = [o for o in links if o["identity"][1] == "registers_callback"]
        callbacks = {o["identity"][2] for o in registrations}
        calls = [o for o in links if o["identity"][1] == "calls"]
        self.assertEqual(len(registrations), 3)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(o["identity"][0] in callbacks for o in calls))
        self.assertTrue(result["review"])

    def test_shadowed_mutated_and_computed_receivers_are_not_guessed(self):
        result = exercise({"app.js": """const target = { run() {} };
target.run = factory();
const caller = {
  start(target) { target.run(); this['start'](); },
  execute() { target.run(); unknown.run(); }
};"""})
        self.assertFalse(any(rel == "calls" for _, rel, _ in named_edges(result)))
        self.assertEqual(len(result["review"]), 4)

    def test_callback_resolves_visible_named_function(self):
        result = exercise({"app.js": """function render() {}
const view = { start() { defer(() => render()); } };
"""})
        self.assertIn(("Callback de view.start", "calls", "render()"), named_edges(result))

    def test_legitimate_recursion_and_method_qualification_on_native_node(self):
        node = dict(id="native_run", label="run()", source_file="app.js", source_location="L2")
        edge = dict(source="native_run", target="native_run", relation="calls",
                    source_file="app.js", source_location="L3")
        result = exercise({"app.js": "const a = {\nrun() {\n  this.run();\n}\n};"}, [node], [edge])
        self.assertIn(("native_run", "calls", "native_run"), named_edges(result))
        self.assertFalse(operations(result, "suppress_edge"))
        self.assertEqual(operations(result, "annotate_node")[0]["value"]["qualified_name"], "a.run")

    def test_rename_and_line_shift_recompute_evidence(self):
        source = "const service={ fire(){ later(()=>this.fire()); } };"
        first = exercise({"apps/old.js": source})
        moved = exercise({"apps/new.js": "\n\n" + source.replace("fire", "send")})
        shifted = exercise({"apps/old.js": "\n\n" + source})
        self.assertEqual(set(identities(first)), set(identities(shifted)))
        self.assertTrue(set(identities(first)).isdisjoint(identities(moved)))
        self.assertTrue(all(o["evidence"][0]["path"] == "apps/new.js" for o in moved["operations"]))
        self.assertIn(("Callback de service.send", "calls", "send()"), named_edges(moved))


class CppTests(unittest.TestCase):
    def test_sketch_call_through_header_to_moved_definition(self):
        sources = {"fw/main.ino": '#include "control.h"\nvoid setup(){ run(1); }\nvoid loop(){}',
                   "fw/control.h": "void run(int value);",
                   "fw/moved/control.cpp": '#include "../control.h"\n\nvoid run(int n) {}'}
        result = exercise(sources)
        self.assertIn(("setup()", "calls", "run()"), named_edges(result))
        self.assertIn(("control.h", "declares", "run()"), named_edges(result))
        declaration = next(o for o in operations(result, "add_edge") if o["identity"][1] == "declares")
        self.assertEqual([ev["path"] for ev in declaration["evidence"]],
                         ["fw/control.h", "fw/moved/control.cpp"])

    def test_overload_and_missing_include_are_reviewed(self):
        sources = {"fw/main.ino": '#include "control.h"\nvoid setup(){ f(1); g(); }\nvoid loop(){}',
                   "fw/control.h": 'void f(double);\nvoid f(int);',
                   "fw/control.cpp": '#include "control.h"\nvoid f(int x) {}\nvoid f(double x) {}\nvoid g(){}'}
        result = exercise(sources)
        self.assertFalse(any(rel == "calls" for _, rel, _ in named_edges(result)))
        self.assertEqual(len([item for item in result["review"] if item["rule"] == "cpp.call"]), 2)

    def test_external_receiver_type_and_actual_recursion_are_distinct(self):
        source = """#include <Transport.h>
Transport transport;
void loop() {
  transport.loop();
  loop();
}
"""
        node = dict(id="native_loop", label="loop()", source_file="main.ino", source_location="L3")
        edges = [dict(source="native_loop", target="native_loop", relation="calls",
                      source_file="main.ino", source_location=f"L{i}") for i in (4, 5)]
        result = exercise({"main.ino": source}, [node], edges)
        self.assertEqual([op["native_refs"] for op in operations(result, "suppress_edge")], [["edge:0"]])
        self.assertIn(("native_loop", "calls", "Transport.loop()"), named_edges(result))
        self.assertIn(("native_loop", "calls", "native_loop"), named_edges(result))
        self.assertIn(("main.ino", "references", "Transport"), named_edges(result))

    def test_receiver_scope_does_not_leak_out_of_block(self):
        result = exercise({"main.ino": """#include <Transport.h>
void loop() {
  { Transport nested; nested.loop(); }
  nested.loop();
}"""})
        calls = [o for o in operations(result, "add_edge") if o["identity"][1] == "calls"]
        self.assertEqual([o["evidence"][0]["start"][0] for o in calls], [3])
        self.assertTrue(any(o["evidence"]["start"][0] == 4 for o in result["review"]))

    def test_cpp_definition_after_call_requires_visible_declaration(self):
        code = "void first() { second(); }\nvoid second() {}"
        self.assertNotIn(("first()", "calls", "second()"), named_edges(exercise({"main.cpp": code})))
        self.assertIn(("first()", "calls", "second()"),
                      named_edges(exercise({"main.cpp": "void second();\n" + code})))

    def test_library_type_mapping_requires_the_corresponding_include(self):
        body = "void loop(){ JsonDocument doc; doc.clear(); }"
        good = exercise({"main.ino": '#include <ArduinoJson.h>\n' + body})
        wrong = exercise({"main.ino": '#include <Other.h>\n' + body})
        self.assertIn(("loop()", "references", "JsonDocument"), named_edges(good))
        self.assertIn(("loop()", "calls", "JsonDocument.clear()"), named_edges(good))
        self.assertNotIn(("loop()", "references", "JsonDocument"), named_edges(wrong))


class EnrichmentIntegrationTests(unittest.TestCase):
    def test_smartbird_rules_are_reproducible_and_preserve_inputs(self):
        official = {name: (REPO / "graphify-out" / name).read_bytes() for name in EXPORTS}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / "base"
            self.execute("update_graphify.py", "--revision", REVISION, "--output", str(base))
            native_path = base / "native.json"
            before = native_path.read_bytes()
            results = [root / "first.json", root / "second.json"]
            for path in results:
                self.execute("enrich_graphify.py", "--native", str(native_path), "--output", str(path))
            self.assertEqual(results[0].read_bytes(), results[1].read_bytes())
            self.assertEqual(before, native_path.read_bytes())
            result = json.loads(results[0].read_bytes())
        self.assertEqual(result["native_sha256"], hashlib.sha256(before).hexdigest())
        for name, original in official.items():
            self.assertEqual((REPO / "graphify-out" / name).read_bytes(), original)
        native = json.loads(before)
        removed = {int(ref.split(":")[1]) for op in operations(result, "suppress_edge")
                   for ref in op["native_refs"]}
        known = {("apps/web/app.js", f"L{i}") for i in (802, 845, 1005)}
        known.add(("firmware/esp8266/esp8266.ino", "L763"))
        self.assertEqual({(e["source_file"], e["source_location"]) for i, e in enumerate(native["edges"])
                          if i in removed and e["source"] == e["target"]}, known)
        self.assertEqual(result["metrics"]["enriched_self_loops"], 1)  # Native Python recursion
        labels = {n["id"]: n["label"] for n in native["nodes"]} | identities(result)
        calls = {(labels.get(src, src), labels.get(dst, dst), op["evidence"][0]["path"])
                 for op in operations(result, "add_edge") for src, rel, dst in [op["identity"]] if rel == "calls"}
        for src, dst, path in (("setup()", "inicializarControle()", SKETCHES[0]),
                               ("loop()", "atualizarControle()", SKETCHES[0]),
                               ("loop()", "lerDadosDoMega()", SKETCHES[1]),
                               ("loop()", "PubSubClient.loop()", SKETCHES[1])):
            self.assertIn((src, dst, path), calls)
        blobs = {}
        for item in result["operations"]:
            for evidence in item["evidence"]:
                path = evidence["path"]
                if path not in blobs:
                    blobs[path] = git(REPO, "cat-file", "blob", native["input_blobs"][path])
                if evidence.get("mode") == "whole_blob":
                    self.assertEqual(hashlib.sha256(blobs[path]).hexdigest(), evidence["sha256"])
                    continue
                start, column = evidence["start"]
                end, stop = evidence["end"]
                source = blobs[path].splitlines(keepends=True)
                if start == end:
                    anchor = source[start - 1][column - 1:stop - 1]
                else:
                    anchor = (source[start - 1][column - 1:] + b"".join(source[start:end - 1])
                              + (source[end - 1][:stop - 1] if end <= len(source) else b""))
                self.assertEqual(hashlib.sha256(anchor).hexdigest(), evidence["sha256"], (path, start))

    def execute(self, script, *args):
        result = subprocess.run([sys.executable, "-B", str(TOOLS / script), *args],
                                capture_output=True, cwd=REPO)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))


if __name__ == "__main__":
    unittest.main()
