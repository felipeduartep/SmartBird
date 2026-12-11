"""Produce a deterministic enrichment patch for a Graphify native.json."""

import argparse
import hashlib
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from update_graphify import git, select_sources


def walk(node):
    yield node
    for child in node.named_children:
        yield from walk(child)


def text(node):
    return node.text.decode("utf-8") if node is not None else ""


def line(node):
    return f"L{node.start_point.row + 1}"


def identity(kind, *parts):
    digest = hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()
    return f"enriched:{kind}:{digest[:32]}"


class Enrichment:
    def __init__(self, native):
        self.native = native
        self.nodes = {node["id"]: node for node in native["nodes"]}
        self.symbols = defaultdict(list)
        self.sites = defaultdict(list)
        self.operations = {}
        self.review = {}
        for node in native["nodes"]:
            self.symbols[node.get("source_file"), node.get("source_location"), node["label"]].append(node["id"])
        for index, edge in enumerate(native["edges"]):
            self.sites[edge.get("source_file"), edge.get("source_location"), edge.get("relation")].append(
                (index, edge))

    def evidence(self, path, node):
        return {
            "path": path, "blob": self.native["input_blobs"][path],
            "start": [node.start_point.row + 1, node.start_point.column + 1],
            "end": [node.end_point.row + 1, node.end_point.column + 1],
            "sha256": hashlib.sha256(node.text).hexdigest(),
        }

    def record(self, operation, rule, key, reason, evidence, *, payload=None, references=()):
        ref = sorted(set(references))
        item = dict(operation=operation, rule=rule, identity=key, reason=reason,
                    evidence=evidence, native_refs=ref)
        if payload is not None:
            item["value"] = payload
        # The same logical relation can occur at multiple spans. Keep each proof.
        self.operations[json.dumps(item, sort_keys=True)] = item

    def issue(self, rule, reason, path, site):
        item = dict(rule=rule, reason=reason, evidence=self.evidence(path, site))
        self.review[json.dumps(item, sort_keys=True)] = item

    def symbol(self, rule, path, site, label, kind, qualified, *, location_role="definition",
               proof=(), reuse=True, stable_name=None):
        matches = self.symbols[path, line(site), label] if reuse else []
        evidence = [self.evidence(path, site), *proof]
        attributes = {"qualified_name": qualified, "entity_kind": kind, "location_role": location_role}
        if len(matches) == 1:
            key = matches[0]
            self.record("annotate_node", rule, key, "A identidade foi confirmada pela declaração.",
                        evidence, payload=attributes, references=[f"node:{key}"])
            return key
        scope = path if location_role != "usage" else ""
        key = identity(kind, scope, stable_name or qualified)
        # The use-site belongs to the evidence. External entities have no local definition.
        node = dict(id=key, label=label, **attributes)
        if location_role != "usage":
            node.update(source_file=path, source_location=line(site))
        self.record("add_node", rule, key, "A análise sintática identificou a entidade.",
                    evidence, payload=node, references=[f"node:{m}" for m in matches])
        return key

    def file_node(self, rule, path, site):
        matches = [n["id"] for n in self.nodes.values()
                   if n.get("source_file") == path and n["label"] == Path(path).name]
        if len(matches) == 1:
            return matches[0]
        return self.symbol(rule, path, site, Path(path).name, "file", path, reuse=False)

    def relation(self, rule, path, site, source, relation, target, reason, *, proof=(), references=()):
        key = [source, relation, target]
        refs = [f"node:{node}" for node in (source, target) if node in self.nodes]
        self.record("add_edge", rule, key, reason, [self.evidence(path, site), *proof],
                    payload=dict(source=source, relation=relation, target=target, source_file=path,
                                 source_location=line(site)), references=[*refs, *references])

    def suppress(self, rule, path, site, index, edge, reason, *, proof=()):
        self.record("suppress_edge", rule, [edge["source"], edge["relation"], edge["target"]],
                    reason, [self.evidence(path, site), *proof], references=[f"edge:{index}"])

    def metrics(self):
        removed = {int(ref.removeprefix("edge:")) for item in self.operations.values()
                   if item["operation"] == "suppress_edge" for ref in item["native_refs"]}
        added_nodes = {item["identity"] for item in self.operations.values()
                       if item["operation"] == "add_node"}
        before = {(e["source"], e["relation"], e["target"]) for e in self.native["edges"]}
        remaining = {(e["source"], e["relation"], e["target"]) for i, e in enumerate(self.native["edges"])
                     if i not in removed}
        added = {tuple(item["identity"]) for item in self.operations.values()
                 if item["operation"] == "add_edge"}
        return {"native_nodes": len(self.nodes), "native_edge_records": len(self.native["edges"]),
                "native_logical_edges": len(before), "suppressed_records": len(removed),
                "added_nodes": len(added_nodes), "new_logical_edges": len(added - before),
                "enriched_nodes": len(self.nodes.keys() | added_nodes),
                "enriched_logical_edges": len(remaining | added),
                "native_self_loops": sum(src == dst for src, _, dst in before),
                "enriched_self_loops": sum(src == dst for src, _, dst in remaining | added)}


def enrich(native, sources, artifacts=None):
    from enrich_cpp import enrich_cpp
    from enrich_js import enrich_js

    layer = Enrichment(native)
    js_sources = {path: data for path, data in sources.items() if Path(path).suffix in {".js", ".mjs", ".cjs"}}
    cpp_sources = {path: data for path, data in sources.items()
                   if Path(path).suffix in {".ino", ".h", ".hpp", ".cpp", ".cc", ".cxx"}}
    enrich_js(layer, js_sources)
    enrich_cpp(layer, cpp_sources)
    if artifacts is not None:
        from enrich_repository import enrich_repository
        enrich_repository(layer, {**sources, **artifacts}, cpp_sources)
    return {"schema_version": 1, "layer": "deterministic_enrichment", "rule_version": 1,
            "revision": native["revision"], "operations": [layer.operations[k] for k in sorted(layer.operations)],
            "review": [layer.review[k] for k in sorted(layer.review)], "metrics": layer.metrics()}


def enrich_revision(native, read_blob):
    blobs = native["input_blobs"]
    sources = {path: read_blob(blobs[path]) for path in native["extract_targets"]
               if path in blobs and Path(path).suffix in
               {".js", ".mjs", ".cjs", ".ino", ".h", ".hpp", ".cpp", ".cc", ".cxx"}}
    artifacts = {path: read_blob(blob) for path, blob in blobs.items()
                 if path not in sources and (Path(path).suffix.lower() in
                     {".html", ".md", ".txt", ".svg", ".jpg", ".jpeg", ".png", ".css", ".json", ".py"}
                     or path in {".gitignore", ".graphifyrc", ".graphifyignore"})}
    return enrich(native, sources, artifacts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="Novo arquivo JSON fora do checkout.")
    args = parser.parse_args()
    try:
        root = Path(git(args.repo, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve()
        output = args.output.resolve()
        if output.is_relative_to(root) or output.exists():
            parser.error("--output precisa ser um arquivo novo fora do checkout.")
        raw = args.native.read_bytes()
        native = json.loads(raw)
        if native.get("layer") != "native" or native.get("schema_version") != 1:
            raise ValueError("Formato de native.json incompatível.")
        revision = git(root, "rev-parse", "--verify", "--end-of-options",
                       f"{native['revision']}^{{commit}}").decode("ascii").strip()
        blobs = select_sources(git(root, "ls-tree", "-r", "-z", revision))
        if blobs != native["input_blobs"] or revision != native["revision"]:
            raise ValueError("Os blobs registrados em native.json divergem da revisão Git.")
        from native_extract import verify_environment
        verify_environment()
        result = enrich_revision(native, lambda blob: git(root, "cat-file", "blob", blob))
        result["native_sha256"] = hashlib.sha256(raw).hexdigest()
        # Exclusive open also prevents a concurrent invocation from overwriting a result.
        with output.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
