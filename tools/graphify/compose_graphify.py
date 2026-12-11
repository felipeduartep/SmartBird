"""Compose a directed, evidence-preserving Graphify publication candidate."""

import ast
import json
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath, PureWindowsPath

from reconcile_semantics import CONFIRMED
from semantic_store import location, sha
from validate_graphify import SKETCHES


SCOPES = ("firmware", "web", "documentation", "infrastructure", "tests", "external", "conceptual")
DOMAIN = {"firmware", "web", "documentation", "conceptual"}
IMPORTS = {"imports", "imports_from", "re_exports"}
SEMANTIC_PENDING = {"review_required", "unresolved"}
PENDING_REASONS = {"relevant_evidence_or_endpoint_needs_review", "missing_support_or_structural_endpoint"}
SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:gh[pousr]_[A-Za-z0-9]{25,}|AKIA[A-Z0-9]{16}|"
    r"sk-(?:proj-)?[A-Za-z0-9_-]{20,})\b|https?://[^/\s@:]+:[^/\s@]+@|"
    r"""(?i:\b(?:password|passwd|secret|api[_-]?key|token)\s*[:=]\s*['"][^'"\n]{8,}['"])"""
)
ABSOLUTE = re.compile(r"(?:\b[A-Za-z]:[\\/]|file://|(?:^|[\s'\"])/(?:home|Users|tmp|mnt|var|etc)/)")


def dump_key(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def edge_key(edge):
    return edge["source"], edge["relation"], edge["target"]


def portable(path):
    return bool(path and not PureWindowsPath(path).anchor and not PurePosixPath(path).anchor
                and "\\" not in path and all(part not in ("", ".", "..") for part in path.split("/")))


def scope(node):
    path = node.get("source_file") or ""
    if node.get("_origin") == "semantic":
        return "conceptual"
    if node.get("entity_kind", "").startswith("external") or not path:
        return "external"
    if PurePosixPath(path).name.startswith("test_") or "/tests/" in path:
        return "tests"
    if path.startswith("firmware/"):
        return "firmware"
    if path.startswith("apps/"):
        return "web"
    if path.startswith("docs/") or path == "README.md":
        return "documentation"
    return "infrastructure"


def projection(graph, scopes=DOMAIN):
    selected = {n["id"] for n in graph["nodes"] if n["scope"] in scopes}
    return {
        **graph, "nodes": [n for n in graph["nodes"] if n["id"] in selected],
        "links": [e for e in graph["links"] if {e["source"], e["target"]} <= selected],
        "hyperedges": [e for e in graph["hyperedges"] if set(e["nodes"]) <= selected],
    }


def find_privacy_issues(data, prefix="$"):
    if isinstance(data, dict):
        for key, value in data.items():
            yield from find_privacy_issues(value, f"{prefix}.{key}")
    elif isinstance(data, list):
        for i, value in enumerate(data):
            yield from find_privacy_issues(value, f"{prefix}[{i}]")
    elif isinstance(data, str):
        if ABSOLUTE.search(data):
            yield {"code": "absolute_path", "item": prefix}
        if SECRET.search(data):
            yield {"code": "possible_credential", "item": prefix}


class Validation:
    def __init__(self, blobs, read_blob):
        self.blobs = blobs
        self.read_blob = read_blob
        self.cache = {}
        self.parsed = {}
        self.errors = []
        self.warnings = []

    def error(self, code, item):
        self.errors.append({"code": code, "item": item})

    def data(self, blob):
        if blob not in self.cache:
            self.cache[blob] = self.read_blob(blob)
        return self.cache[blob]

    def native_evidence(self, path, source_location, item):
        if not portable(path) or path not in self.blobs:
            self.error("invalid_source", item)
            return None
        blob = self.blobs[path]
        span = location(source_location)
        if not span:
            self.error("invalid_native_location", item)
            return None
        raw = self.data(blob).split(b"\n")
        first, last = span
        if not 1 <= first <= last <= len(raw):
            self.error("invalid_native_location", item)
            return None
        return {"path": path, "blob": blob, "start": [first, 1], "end": [last, len(raw[last - 1]) + 1],
                "sha256": sha(b"\n".join(raw[first - 1:last]))}

    def proof(self, evidence, item):
        path, blob = evidence.get("path"), evidence.get("blob")
        if not portable(path) or self.blobs.get(path) != blob or not blob:
            self.error("evidence_blob_mismatch", item)
            return False
        data = self.data(blob)
        if evidence.get("mode") == "whole_blob":
            part = data
        else:
            raw = data.split(b"\n")
            try:
                start, col = evidence["start"]
                end, stop = evidence["end"]
                if not (1 <= start <= end <= len(raw) and 1 <= col <= len(raw[start - 1]) + 1
                        and 1 <= stop <= len(raw[end - 1]) + 1 and (start, col) <= (end, stop)):
                    raise ValueError
                selected = raw[start - 1:end]
                selected[-1] = selected[-1][:stop - 1]
                selected[0] = selected[0][col - 1:]
                part = b"\n".join(selected)
            except (KeyError, ValueError, TypeError, IndexError):
                self.error("invalid_evidence_range", item)
                return False
        if sha(part) != evidence.get("sha256"):
            self.error("evidence_hash_mismatch", item)
            return False
        return True

    def python_recursion(self, node, proof):
        path = proof["path"]
        if not path.endswith(".py"):
            return False
        if path not in self.parsed:
            try:
                self.parsed[path] = ast.parse(self.data(self.blobs[path]))
            except SyntaxError:
                return False
        name = node["label"].removesuffix("()")
        row = proof["start"][0]
        functions = [f for f in ast.walk(self.parsed[path]) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and f.lineno <= row <= f.end_lineno]
        if not functions:
            return False
        caller = min(functions, key=lambda f: f.end_lineno - f.lineno)
        declared = location(node.get("source_location"))
        if caller.name != name or declared is None or declared[0] != caller.lineno:
            return False
        return any(isinstance(call, ast.Call) and call.lineno == row and
                   (isinstance(call.func, ast.Name) and call.func.id == name or
                    isinstance(call.func, ast.Attribute) and call.func.attr == name and
                    isinstance(call.func.value, ast.Name) and call.func.value.id in {"self", "cls"})
                   for call in ast.walk(caller))


def compose(native, native_sha256, enrichment, store, review, baseline, read_blob):
    validation = Validation(native["input_blobs"], read_blob)
    revision = native["revision"]
    if (native.get("schema_version"), native.get("layer"), native.get("directed")) != (1, "native", True):
        validation.error("native_schema", revision)
    if native.get("hyperedges"):
        validation.error("unexpected_native_hyperedges", revision)
    if (enrichment.get("schema_version"), enrichment.get("layer"), enrichment.get("native_sha256")) != (
            1, "deterministic_enrichment", native_sha256):
        validation.error("enrichment_schema_or_binding", revision)
    if (store.get("schema_version"), store.get("layer")) != (1, "semantic"):
        validation.error("semantic_schema", revision)
    if any(data.get("revision") != revision for data in (enrichment, store, review)):
        validation.error("revision_mismatch", revision)
    for path in native["input_blobs"]:
        if not portable(path) or "graphify-out" in PurePosixPath(path).parts or path.startswith("tools/graphify/data/"):
            validation.error("invalid_corpus_input", path)

    nodes = {}
    links = {}
    hyperedges = {}
    suppressed = {}
    grouped = defaultdict(list)
    repair_refs = defaultdict(list)
    recursive = set()
    node_attributes = {"id", "label", "source_file", "source_location", "file_type", "qualified_name",
                       "entity_kind", "location_role", "node_kind"}

    def register(value, origin, proof, provenance, item):
        node = {k: v for k, v in value.items() if k in node_attributes and v not in (None, "")}
        key = node.get("id")
        if not isinstance(key, str) or not key or not isinstance(node.get("label"), str) or not node["label"]:
            validation.error("invalid_node", item)
            return
        if key not in nodes:
            nodes[key] = {**node, "_origin": origin, "evidence": [], "provenance": []}
        else:
            previous = nodes[key]
            same_span = any(all(a.get(k) == b.get(k) for k in ("path", "blob", "start", "end", "sha256"))
                            for a in previous["evidence"] for b in proof)
            conflict = any(k in previous and previous[k] != v for k, v in node.items())
            if conflict or (origin != previous["_origin"] and not same_span):
                validation.error("conflicting_node_identity", key)
                return
            previous.update(node)
        nodes[key]["evidence"].extend(proof)
        nodes[key]["provenance"].append(provenance)

    def relation(value, evidence, provenance):
        key = edge_key(value)
        if not all(isinstance(x, str) and x for x in key):
            validation.error("invalid_relation_identity", str(key))
            return
        if key not in links:
            links[key] = {"source": key[0], "relation": key[1], "target": key[2], "key": key[1],
                          "_src": key[0], "_tgt": key[2], "confidence": value.get("confidence", "EXTRACTED"),
                          "evidence": [], "provenance": []}
        if value.get("confidence") == "EXTRACTED":
            links[key]["confidence"] = "EXTRACTED"
        links[key]["evidence"].extend(evidence)
        links[key]["provenance"].append(provenance)
        if "source_file" not in links[key] and evidence:
            links[key].update(source_file=evidence[0]["path"], source_location=f"L{evidence[0]['start'][0]}")

    seen_native = set()
    for ix, node in enumerate(native["nodes"]):
        if node["id"] in seen_native:
            validation.error("duplicate_native_id", node["id"])
        seen_native.add(node["id"])
        proof = validation.native_evidence(node["source_file"], node.get("source_location"), node["id"]) \
            if node.get("source_file") else None
        register(node, "ast", [proof] if proof else [], {"layer": "A", "node": ix}, ix)

    for ix, op in enumerate(enrichment["operations"]):
        action, key = op["operation"], op["identity"]
        if action not in {"add_node", "annotate_node", "add_edge", "suppress_edge"} or not op.get("rule"):
            validation.error("invalid_enrichment_operation", ix)
            continue
        if not op.get("reason") or not op.get("evidence"):
            validation.error("unsupported_enrichment_operation", ix)
            continue
        if not all(validation.proof(proof, ix) for proof in op["evidence"]):
            continue
        refs = []
        for ref in op["native_refs"]:
            if ref.startswith("node:") and ref[5:] in seen_native:
                continue
            if ref.startswith("edge:") and ref[5:].isdigit() and int(ref[5:]) < len(native["edges"]):
                refs.append(int(ref[5:]))
            else:
                validation.error("invalid_native_reference", {"operation": ix, "reference": ref})
        if action == "suppress_edge":
            if len(refs) != 1 or tuple(key) != edge_key(native["edges"][refs[0]]):
                validation.error("invalid_suppression", ix)
                continue
            native_edge = native["edges"][refs[0]]
            proof = op["evidence"][0]
            native_span = location(native_edge.get("source_location"))
            if (not native_span or proof.get("path") != native_edge.get("source_file")
                    or proof.get("start", [None])[0] != native_span[0]):
                validation.error("suppression_site_mismatch", ix)
                continue
            suppressed.setdefault(refs[0], []).append(ix)
        if action == "add_edge":
            if tuple(key) != edge_key(op["value"]):
                validation.error("enrichment_edge_identity", ix)
                continue
            for ref in refs:
                repair_refs[ref].append(ix)
        grouped[action].append((ix, op))

    for ref, corrections in suppressed.items():
        for correction in corrections:
            sup = enrichment["operations"][correction]
            old = native["edges"][ref]
            candidates = [enrichment["operations"][ix] for ix in repair_refs[ref]]
            if not any(o["rule"] == sup["rule"] and o["value"]["relation"] == old["relation"]
                       and o["evidence"][0] == sup["evidence"][0]
                       and edge_key(o["value"]) != edge_key(old) for o in candidates):
                validation.error("suppression_without_replacement", ref)

    for ix, op in grouped["add_node"]:
        if op["identity"] != op["value"].get("id"):
            validation.error("enrichment_node_identity", ix)
            continue
        register(op["value"], "structural_rule", op["evidence"],
                 {"layer": "B", "operation": ix, "rule": op["rule"]}, ix)
    for ix, op in grouped["annotate_node"]:
        key = op["identity"]
        if key not in nodes or set(op["value"]) - {"qualified_name", "entity_kind", "location_role"}:
            validation.error("invalid_annotation", ix)
            continue
        previous = [p for p in nodes[key]["provenance"] if p["layer"] == "B"]
        for prop, value in op["value"].items():
            if any(enrichment["operations"][p["operation"]]["value"].get(prop, value) != value for p in previous):
                validation.error("conflicting_annotations", key)
            nodes[key][prop] = value
        nodes[key]["evidence"].extend(op["evidence"])
        nodes[key]["provenance"].append({"layer": "B", "operation": ix, "rule": op["rule"]})

    imports = defaultdict(list)
    for ix, edge in enumerate(native["edges"]):
        if ix not in suppressed and edge["relation"] in IMPORTS and edge["source"] in nodes:
            imports[edge["target"]].append((ix, edge))
    externals = set(native.get("unresolved_endpoints", []))
    for key in sorted(externals & imports.keys() - nodes.keys()):
        suffixes = {PurePosixPath(edge["source_file"]).suffix for _, edge in imports[key]}
        languages = {"cpp" if ext in {".ino", ".cpp", ".c", ".cc", ".cxx", ".h", ".hpp"} else
                     "js" if ext in {".js", ".mjs", ".cjs"} else ext for ext in suffixes}
        if len(languages) != 1:
            validation.error("ambiguous_external_import", key)
            continue
        for ix, edge in imports[key]:
            proof = validation.native_evidence(edge.get("source_file"), edge.get("source_location"), ix)
            if proof:
                register({"id": key, "label": key, "entity_kind": "external_dependency"}, "ast",
                         [proof], {"layer": "A", "import_edge": ix}, ix)

    for ix, op in grouped["add_edge"]:
        value = op["value"]
        primary = op["evidence"][0]
        span = location(value.get("source_location"))
        if primary["path"] != value.get("source_file") or not span or primary.get("start", [None])[0] != span[0]:
            validation.error("enrichment_site_mismatch", ix)
        relation(value, op["evidence"], {"layer": "B", "operation": ix, "rule": op["rule"]})
        if value["source"] == value["target"] and op["rule"] in {"cpp.call", "js.receiver"}:
            recursive.add((edge_key(value), primary["path"], primary["start"][0]))
    for ix, edge in enumerate(native["edges"]):
        if ix in suppressed:
            if edge["source"] == edge["target"] and edge.get("source_file", "").endswith(".py"):
                proof = validation.native_evidence(edge["source_file"], edge.get("source_location"), ix)
                if proof and validation.python_recursion(nodes.get(edge["source"], {"label": ""}), proof):
                    validation.error("suppressed_legitimate_recursion", ix)
            continue
        proof = validation.native_evidence(edge.get("source_file"), edge.get("source_location"), ix)
        if edge["source"] == edge["target"] and proof:
            site = edge_key(edge), proof["path"], proof["start"][0]
            if edge["relation"] != "calls" or (site not in recursive and
                    not validation.python_recursion(nodes.get(edge["source"], {"label": ""}), proof)):
                validation.error("unverified_self_loop", {"edge": ix, "path": proof["path"], "line": site[2]})
        relation(edge, [proof] if proof else [], {"layer": "A", "edge": ix, "confidence": edge.get("confidence")})

    confirmed = review["confirmed_ids"]
    if len(set(confirmed)) != len(confirmed) or set(confirmed) != {
        rid for rid, rec in review["records"].items() if rec["status"] in CONFIRMED
    }:
        validation.error("confirmed_id_set_mismatch", revision)
    validation.errors.extend(review.get("integrity_errors", []))
    pending = []
    for key in sorted(baseline["records"].keys() | store["records"].keys()):
        historical = baseline["records"].get(key, {})
        record = store["records"].get(key)
        outcome = review["records"].get(key)
        if record is None or outcome is None:
            validation.error("missing_baseline_record", key)
            continue
        kind = record["kind"]
        endpoints = record["endpoints"]
        if (kind not in {"node", "relation", "hyperedge"}
                or kind == "node" and endpoints
                or kind == "relation" and (len(endpoints) != 2 or len(set(endpoints)) != 2)
                or kind == "hyperedge" and (len(endpoints) < 2 or len(set(endpoints)) != len(endpoints))
                or not record["support"] or not all(record["support"])):
            validation.error("invalid_semantic_record", key)
            continue
        status = outcome["status"]
        reason = outcome.get("reason")
        if record["validation"] != status:
            validation.error("semantic_status_mismatch", key)
        previous = historical.get("last_confirmed_revision")
        if status not in CONFIRMED and previous and record.get("last_confirmed_revision") != previous:
            validation.error("semantic_confirmation_lost", key)
        if status in SEMANTIC_PENDING and reason in PENDING_REASONS:
            pending.append({"id": key, "kind": kind, "status": status, "reason": reason,
                            "support": outcome["support"], "endpoints": outcome["endpoints"]})
        elif status == "invalidated":
            failure = any(group and all(review["evidence"].get(ev, {}).get("status") == "invalidated"
                                        for ev in group) for group in outcome["support"])
            removed_endpoint = any(state == "invalidated" for state in outcome["endpoints"].values())
            retirement = outcome.get("retirement")
            retired = (reason == "explicit_semantic_retirement" and retirement
                       and retirement == record.get("retirement"))
            if not (failure or removed_endpoint or retired):
                validation.error("unjustified_semantic_removal", key)
            else:
                validation.warnings.append({"code": "justified_semantic_removal", "item": key})
        elif status not in CONFIRMED:
            validation.error("semantic_continuity", {"id": key, "status": status, "reason": reason})
    for key in sorted(set(confirmed), key=lambda rid: (store["records"].get(rid, {}).get("kind") != "node", rid)):
        record = store["records"].get(key)
        if record is None or record["validation"] not in CONFIRMED:
            validation.error("unconfirmed_semantic_record", key)
            continue
        proofs = []
        for group in record["support"]:
            supported = []
            for evidence_id in group:
                outcome = review["evidence"][evidence_id]
                if outcome["status"] in CONFIRMED:
                    ref = outcome["after"]
                    if ref["revision"] != revision:
                        validation.error("semantic_evidence_revision", evidence_id)
                    first, last = ref["lines"]
                    excerpt = validation.data(ref["blob"]).decode("utf-8-sig").splitlines()
                    if not 1 <= first <= last <= len(excerpt) or sha("\n".join(excerpt[first - 1:last]).encode(
                        "utf-8")) != store["evidence"][evidence_id]["content_sha256"]:
                        validation.error("semantic_evidence_hash", evidence_id)
                        continue
                    proof = validation.native_evidence(ref["path"], f"L{first}-L{last}", evidence_id)
                    if proof and proof["blob"] == ref["blob"]:
                        supported.append({**proof, "evidence_id": evidence_id})
            if not supported:
                validation.error("unverified_semantic_support", key)
            proofs.extend(supported)
        if not proofs:
            validation.error("missing_semantic_support", key)
            continue
        attributes = record["attributes"].copy()
        provenance = {"layer": "C", "record": key, "origin_revision": record["origin_revision"],
                      "validation": record["validation"]}
        endpoints = []
        for endpoint in record["endpoints"]:
            if endpoint in store["structural_endpoints"]:
                outcome = review["structural_endpoints"][endpoint]
                if outcome["status"] not in CONFIRMED or not outcome.get("after"):
                    validation.error("unverified_semantic_endpoint", {"record": key, "endpoint": endpoint})
                else:
                    endpoints.append(outcome["after"]["id"])
            else:
                endpoints.append(endpoint)
        if len(endpoints) != len(record["endpoints"]):
            continue
        if record["kind"] == "node":
            register({"id": key, "source_file": proofs[0]["path"],
                      "source_location": f"L{proofs[0]['start'][0]}", **attributes},
                     "semantic", proofs, provenance, key)
            if key in nodes and "status" in attributes:
                nodes[key]["status"] = attributes["status"]
        elif record["kind"] == "relation":
            if len(endpoints) != 2 or endpoints[0] == endpoints[1]:
                validation.error("invalid_semantic_relation", key)
                continue
            relation({"source": endpoints[0], "target": endpoints[1], **attributes}, proofs, provenance)
        elif record["kind"] == "hyperedge":
            if len(endpoints) < 2 or len(set(endpoints)) != len(endpoints):
                validation.error("invalid_hyperedge_members", key)
                continue
            hyperedges[key] = {"id": key, "nodes": endpoints, **attributes, "_origin": "semantic",
                               "evidence": proofs, "provenance": [provenance],
                               "source_file": proofs[0]["path"], "source_location": f"L{proofs[0]['start'][0]}"}
        else:
            validation.error("unknown_semantic_kind", key)

    for key, entry in links.items():
        if key[0] not in nodes or key[2] not in nodes:
            validation.error("dangling_relation", key)
            validation.errors[-1].update(
                missing_endpoints=sorted({key[0], key[2]} - nodes.keys()),
                locations=sorted({f"{proof['path']}:{proof['start'][0]}" for proof in entry["evidence"]}),
            )
        if key[0] == key[2] and not any(p["layer"] == "A" for p in entry["provenance"]) and not any(
            candidate[0] == key for candidate in recursive
        ):
            validation.error("unverified_enriched_self_loop", key)
    for key, edge in hyperedges.items():
        if not set(edge["nodes"]) <= nodes.keys():
            validation.error("dangling_hyperedge", key)
    for sketch in SKETCHES:
        for label in ("setup()", "loop()"):
            found = [n for n in nodes.values() if n.get("source_file") == sketch and n["label"] == label]
            if len(found) != 1:
                validation.error("sketch_entry_point", {"sketch": sketch, "label": label})
    for item in [*nodes.values(), *links.values(), *hyperedges.values()]:
        for name in ("evidence", "provenance"):
            contents = {dump_key(value): value for value in item[name]}
            item[name] = [contents[k] for k in sorted(contents)]
    for node in nodes.values():
        node["scope"] = scope(node)
        node["community"] = SCOPES.index(node["scope"])
    graph = {"directed": True, "multigraph": True, "built_at_commit": revision,
             "graph": {"schema_version": 1, "graphify_version": native.get("generator", {}).get("version"),
                       "community_labels": dict(enumerate(SCOPES)), "native_sha256": native_sha256},
             "nodes": [nodes[k] for k in sorted(nodes)], "links": [links[k] for k in sorted(links)],
             "hyperedges": list(hyperedges.values())}
    validation.errors.extend(find_privacy_issues(graph))
    validation.errors.extend(find_privacy_issues(baseline, "$semantic_baseline"))
    return graph, {
        "errors": validation.errors, "warnings": validation.warnings,
        "semantic_status": "pending" if pending else "complete",
        "semantic_pending": pending,
        "suppressed": [
            {"native_edge": index, "identity": edge_key(native["edges"][index]),
             "corrections": [{"operation": ix, **{key: enrichment["operations"][ix][key]
                                                  for key in ("rule", "reason", "evidence")}}
                             for ix in operations],
             "replacements": [{"operation": ix, "identity": enrichment["operations"][ix]["identity"]}
                              for ix in sorted(repair_refs[index])]}
            for index, operations in sorted(suppressed.items())
        ],
        "scopes": dict(Counter(node["scope"] for node in graph["nodes"])),
        "semantic": dict(Counter(item["status"] for item in review["records"].values())),
    }
