"""Bootstrap the independent semantic inventory and expose immutable Git sources."""

import hashlib
import json
import re
import subprocess
from collections import Counter
from functools import lru_cache
from pathlib import Path

from update_graphify import git, select_sources


STRUCTURAL_KINDS = {"repository_file", "pin_definition", "external_method", "external_dependency",
                    "external_type", "type_definition"}
STRUCTURAL_RELATIONS = {"calls", "calls_into", "contains", "references", "imports", "imports_from",
                        "cites", "loads", "declares", "defines", "uses_pin", "dispatches",
                        "registers_callback", "runs"}
CLAIM_RELATIONS = {"documents", "evidences", "specifies", "describes", "implements", "accesses",
                   "accesses_over_i2c", "delivers_commands", "delivers_status", "describes_ignore_policy",
                   "exchanges_json_over_uart", "handled_by", "mqtt_over_tls", "mqtt_over_wss",
                   "navigates_to", "offers_diagnostic", "returns_json_over_uart"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stable_id(kind, *parts):
    key = json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return f"{kind}:{sha(key)[:32]}"


def location(value):
    match = re.fullmatch(r"L(\d+)(?:-L?(\d+))?", value or "")
    return [int(match[1]), int(match[2] or match[1])] if match else None


def source_kind(path):
    if path.endswith((".md", ".html", ".svg", ".jpg", ".png")):
        return "documentary"
    if path.endswith((".cpp", ".h", ".ino", ".js", ".py", ".css")):
        return "code"
    return "configuration"


class GitSources:
    def __init__(self, root):
        self.root = root

    @lru_cache
    def tree(self, revision):
        paths = {}
        for entry in self.raw_tree(revision).split(b"\0"):
            if entry:
                metadata, path = entry.split(b"\t", 1)
                mode, kind, object_id = metadata.split()
                if mode in {b"100644", b"100755"} and kind == b"blob":
                    paths[path.decode("utf-8")] = object_id.decode("ascii")
        return paths

    @lru_cache
    def raw_tree(self, revision):
        return git(self.root, "ls-tree", "-r", "-z", revision)

    def corpus(self, revision):
        return select_sources(self.raw_tree(revision))

    @lru_cache
    def is_ancestor(self, older, newer):
        try:
            git(self.root, "merge-base", "--is-ancestor", older, newer)
        except subprocess.CalledProcessError:
            return False
        return True

    @lru_cache
    def lines(self, blob):
        return git(self.root, "cat-file", "blob", blob).decode("utf-8-sig").splitlines()

    @lru_cache
    def renames(self, old, new):
        result = {}
        delta = iter(git(self.root, "diff", "--name-status", "-z", "-M", old, new).split(b"\0"))
        for status in delta:
            if not status:
                break
            path = next(delta).decode("utf-8")
            if status.startswith((b"R", b"C")):
                dest = next(delta).decode("utf-8")
                if status.startswith(b"R"):
                    result[path] = dest
        return result


def classify_node(node):
    if node.get("entity_kind") in STRUCTURAL_KINDS:
        return "structural"
    if node.get("file_type") in {"rationale", "concept"} or node.get("entity_kind") == "wire_command":
        return "semantic"
    if node.get("_origin") == "semantic":
        return "ambiguous"
    return "structural"


def classify_link(link, nodes):
    relation = link["relation"]
    if relation in STRUCTURAL_RELATIONS:
        return "structural"
    types = {nodes.get(endpoint, "ambiguous") for endpoint in (link["source"], link["target"])}
    if relation in CLAIM_RELATIONS and "semantic" in types and "ambiguous" not in types:
        return "semantic"
    if relation in CLAIM_RELATIONS or link.get("_origin") == "semantic":
        # The two file-to-file architecture/policy relations describe an intent.
        if relation in {"describes_ignore_policy", "handled_by"} and types == {"structural"}:
            return "semantic"
        return "ambiguous"
    return "structural"


def anchor_at(sources, revision, path, interval, excerpt=None):
    if not path:
        return None
    blob = sources.tree(revision).get(path)
    ref = {"path": path, "blob": blob, "revision": revision, "lines": interval}
    proof = {"origin": ref, "kind": source_kind(path), "anchor": excerpt, "content_sha256": None}
    if not blob or not interval:
        return proof
    try:
        lines = sources.lines(blob)
    except UnicodeDecodeError:
        return proof
    first, last = interval
    if not 1 <= first <= last <= len(lines):
        return proof
    content = "\n".join(lines[first - 1:last])
    if content.strip() and (excerpt is None or excerpt in content):
        proof["content_sha256"] = sha(content.encode("utf-8"))
        proof["last_verified"] = ref.copy()
    return proof


def bootstrap(graph, artifact_revision, sources, artifact_sha256):
    revision = graph["built_at_commit"]
    classes = {node["id"]: classify_node(node) for node in graph["nodes"]}
    known = {node["id"]: node for node in graph["nodes"]}
    records = {}
    inventory = []
    endpoints = {}
    evidence = {}

    def proof_ids(item):
        explicit = item.get("evidence") or []
        locations = ([(e["path"], [e["line"], e["line"]], e.get("anchor")) for e in explicit]
                     if explicit else [(e.get("source_file"), location(e.get("source_location")), None)
                                       for e in [item, *item.get("occurrences", [])]])
        proofs = []
        for path, span, anchor in locations:
            proof = anchor_at(sources, revision, path, span, anchor)
            if proof is not None:
                key = stable_id("evidence", proof["origin"], proof["anchor"])
                evidence[key] = proof
                if key not in proofs:
                    proofs.append(key)
        # Legacy explicit sources may be complementary; treat each as required.
        # Repeated occurrences of the same relationship are alternative supports.
        return [[key] for key in proofs] if explicit else [proofs] if proofs else []

    def record(kind, key, item, refs=()):
        attrs = {k: item[k] for k in ("label", "status", "entity_kind", "file_type", "confidence",
                                     "confidence_score", "relation") if k in item}
        records[key] = {"id": key, "kind": kind, "attributes": attrs, "endpoints": list(refs),
                        "support": proof_ids(item), "origin_revision": revision,
                        "provenance": {"artifact_revision": artifact_revision, "historical_origin": item.get("_origin")},
                        "validation": "imported"}
        for ref in refs:
            if classes.get(ref) == "semantic" or ref in endpoints:
                continue
            node = known.get(ref, {})
            path = node.get("source_file")
            span = location(node.get("source_location"))
            endpoints[ref] = {"id": ref, "label": node.get("label"), "qualified_name": node.get("qualified_name"),
                              "entity_kind": node.get("entity_kind"), "source": anchor_at(
                                  sources, revision, path, span)}

    for node in graph["nodes"]:
        classification = classes[node["id"]]
        inventory.append({"kind": "node", "id": node["id"], "classification": classification,
                          "historical_origin": node.get("_origin")})
        if classification == "semantic":
            record("node", node["id"], node)
    for edge in graph["links"]:
        for role in [edge, *({**edge, **alt, "occurrences": alt.get("occurrences", [])}
                             for alt in edge.get("additional_relations", []))]:
            refs = [role["source"], role["target"]]
            key = stable_id("relation", refs[0], role["relation"], refs[1])
            classification = classify_link(role, classes)
            inventory.append({"kind": "relation", "id": key, "classification": classification,
                              "historical_origin": role.get("_origin"), "relation": role["relation"],
                              "endpoints": refs})
            if classification == "semantic":
                if key in records:
                    for group in proof_ids(role):
                        if group not in records[key]["support"]:
                            records[key]["support"].append(group)
                else:
                    record("relation", key, role, refs)
    for edge in graph["hyperedges"]:
        record("hyperedge", edge["id"], edge, edge["nodes"])
        records[edge["id"]]["approved_endpoints"] = list(edge["nodes"])
        inventory.append({"kind": "hyperedge", "id": edge["id"], "classification": "semantic",
                          "historical_origin": edge.get("_origin"), "endpoints": edge["nodes"]})
    return {
        "schema_version": 1, "layer": "semantic", "revision": revision,
        "baseline": {"artifact_revision": artifact_revision, "graph_sha256": artifact_sha256,
                     "source_revision": revision},
        "records": records, "structural_endpoints": endpoints, "evidence": evidence,
    }, {
        "historical_counts": {"node": len(graph["nodes"]), "relation": len(graph["links"]),
                              "hyperedge": len(graph["hyperedges"])},
        "classification": dict(Counter(f"{x['kind']}:{x['classification']}" for x in inventory)),
        "reclassified_structural": [x for x in inventory if x["classification"] == "structural"
                                    and x["historical_origin"] == "semantic"],
        "ambiguous": [x for x in inventory if x["classification"] == "ambiguous"],
        "inventory": sorted(inventory, key=lambda item: (item["kind"], item["id"])),
    }
