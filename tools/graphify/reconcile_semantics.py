"""Reconcile approved semantic evidence against a Git revision and A+B."""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from copy import deepcopy
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path, PurePosixPath

from semantic_store import GitSources, anchor_at, bootstrap, location, sha
from update_graphify import git, write_json


CONFIRMED = {"preserved", "reference_updated"}
EVIDENCE_ERRORS = {"stored_evidence_revision_invalid", "stored_evidence_blob_mismatch",
                   "stored_evidence_hash_mismatch", "invalid_stored_evidence"}


@lru_cache(maxsize=128)
def line_changes(before, after):
    return SequenceMatcher(None, tuple(before), tuple(after), autojunk=False).get_opcodes()


def find_ranges(lines, excerpt):
    excerpt = list(excerpt)
    return [[index + 1, index + len(excerpt)] for index, value in enumerate(lines)
            if value == excerpt[0] and lines[index:index + len(excerpt)] == excerpt]


def follow_path(sources, previous, revision):
    path = previous["path"]
    current = sources.tree(revision)
    older = sources.tree(previous["revision"])
    if path in current:
        return path, "same_path"
    matches = sorted(p for p, blob in current.items() if blob == previous["blob"] and p not in older)
    if len(matches) > 1:
        return None, "multiple_identical_destinations"
    if matches:
        return matches[0], "same_blob_rename"
    renamed = sources.renames(previous["revision"], revision).get(path)
    if renamed in current:
        return renamed, "git_rename"
    return None, "source_removed"


def new_sources_with_fragment(sources, old, revision, excerpt):
    old_tree = sources.tree(old["revision"])
    candidates = []
    for name, blob in sources.tree(revision).items():
        if name in old_tree or PurePosixPath(name).suffix != PurePosixPath(old["path"]).suffix:
            continue
        try:
            if find_ranges(sources.lines(blob), excerpt):
                candidates.append(name)
        except UnicodeDecodeError:
            continue
    return sorted(candidates)


def verify_reference(sources, proof, ref):
    if not isinstance(ref, dict) or not {"path", "revision", "blob", "lines"} <= ref.keys():
        return "invalid_stored_evidence"
    try:
        blob = sources.tree(ref["revision"]).get(ref["path"])
    except (KeyError, TypeError, subprocess.CalledProcessError):
        return "stored_evidence_revision_invalid"
    if blob != ref["blob"]:
        return "stored_evidence_blob_mismatch"
    digest = proof.get("content_sha256")
    if not digest and "last_verified" not in proof:
        return None
    span = ref["lines"]
    if (not blob or not digest or not isinstance(span, list) or len(span) != 2
            or any(type(row) is not int for row in span)):
        return "invalid_stored_evidence"
    first, last = span
    try:
        lines = sources.lines(blob)
    except UnicodeDecodeError:
        return "stored_evidence_hash_mismatch"
    content = "\n".join(lines[first - 1:last])
    anchor = proof.get("anchor")
    if (not 1 <= first <= last <= len(lines) or sha(content.encode("utf-8")) != digest
            or (anchor is not None and (not isinstance(anchor, str) or anchor not in content))):
        return "stored_evidence_hash_mismatch"
    return None


def verify_proof(sources, proof):
    if not isinstance(proof, dict):
        return "invalid_stored_evidence"
    problem = verify_reference(sources, proof, proof.get("origin"))
    if problem is None and "last_verified" in proof and proof["last_verified"] != proof["origin"]:
        problem = verify_reference(sources, proof, proof["last_verified"])
    history = proof.get("supersedes", {})
    if not isinstance(history, dict):
        return "invalid_stored_evidence"
    return problem or next((error for old in history.values()
                            if (error := verify_proof(sources, old))), None)


def reconcile_evidence(sources, proof, revision):
    problem = verify_proof(sources, proof)
    old = (proof.get("last_verified") or proof.get("origin")) if isinstance(proof, dict) else None
    result = {"before": old, "after": None, "status": "unresolved", "reason": "missing_verified_anchor"}
    if problem:
        return {**result, "reason": problem}
    if not old["blob"] or not old["lines"] or not proof["content_sha256"]:
        return result
    before = sources.lines(old["blob"])
    first, last = old["lines"]
    excerpt = before[first - 1:last]
    path, route = follow_path(sources, old, revision)
    if path is None:
        if route == "source_removed":
            # A moved fragment can survive a deletion even when Git cannot
            # classify the file as a rename. Leave that possibility for review.
            candidates = new_sources_with_fragment(sources, old, revision, excerpt)
            if candidates:
                return {**result, "status": "review_required", "reason": "fragment_in_new_source",
                        "candidate_paths": sorted(candidates)}
            return {**result, "status": "invalidated", "reason": route}
        return {**result, "status": "review_required", "reason": route}
    blob = sources.tree(revision)[path]
    current = {"path": path, "blob": blob, "revision": revision, "lines": None}
    if blob == old["blob"]:
        matches = [old["lines"]]
    else:
        try:
            after = sources.lines(blob)
        except UnicodeDecodeError:
            return {**result, "after": current, "status": "review_required", "reason": "source_no_longer_text"}
        matches = find_ranges(after, excerpt)
        if len(matches) > 1:
            window_start = max(first - 3, 0)
            window_end = min(last + 2, len(before))
            context = before[window_start:window_end]
            if len(context) > len(excerpt):
                anchored = [m for m in matches if m[0] - 1 - (first - 1 - window_start) >= 0
                            and after[m[0] - 1 - (first - 1 - window_start):
                                      m[1] + (window_end - last)] == context]
                if len(anchored) == 1:
                    matches = anchored
        if not matches:
            overlapping = [(tag, j1, j2) for tag, i1, i2, j1, j2 in line_changes(tuple(before), tuple(after))
                           if i1 < last and i2 >= first]
            if overlapping and all(tag == "delete" for tag, _, _ in overlapping):
                candidates = new_sources_with_fragment(sources, old, revision, excerpt)
                if candidates:
                    return {**result, "after": current, "status": "review_required",
                            "reason": "fragment_in_new_source", "candidate_paths": candidates}
                return {**result, "after": current, "status": "invalidated", "reason": "evidence_lines_deleted"}
            if overlapping:
                start = min(j1 for _, j1, j2 in overlapping if j2 > j1) if any(
                    j2 > j1 for _, j1, j2 in overlapping) else None
                if start is not None:
                    end = max(j2 for _, j1, j2 in overlapping if j2 > j1)
                    current["lines"] = [start + 1, end]
                    current["candidate_content_sha256"] = sha("\n".join(after[start:end]).encode("utf-8"))
            return {**result, "after": current, "status": "review_required", "reason": "evidence_content_changed"}
    if len(matches) != 1:
        return {**result, "after": current, "status": "review_required", "reason": "ambiguous_evidence_anchor",
                "candidate_lines": matches}
    current["lines"] = matches[0]
    changed = path != old["path"] or current["lines"] != old["lines"]
    return {**result, "after": current, "status": "reference_updated" if changed else "preserved",
            "reason": route if path != old["path"] else
            "anchor_relocated" if changed else "unchanged_evidence"}


def parse_symbol(label):
    match = re.fullmatch(r"([\w$]+)\(\)", label or "")
    return match[1] if match else None


def renamed_symbol(sources, previous, candidate, path, revision):
    old_name = parse_symbol(previous["label"])
    new_name = parse_symbol(candidate.get("label"))
    if not old_name or not new_name or old_name == new_name:
        return False
    old_ref = previous["source"].get("last_verified")
    new_span = location(candidate.get("source_location"))
    if not old_ref or not new_span:
        return False
    old_lines = list(sources.lines(old_ref["blob"]))
    new_lines = list(sources.lines(sources.tree(revision)[path]))
    i, j = old_ref["lines"][0] - 1, new_span[0] - 1
    if not (i < len(old_lines) and j < len(new_lines)):
        return False
    replaced, count = re.subn(r"(?<![\w$])" + re.escape(old_name) + r"(?![\w$])", new_name, old_lines[i])
    if count != 1 or replaced != new_lines[j] or "(" not in replaced:
        return False
    if "{" not in replaced and (i + 1 == len(old_lines) or old_lines[i + 1].strip() != "{"):
        return False
    old_owner = (previous.get("qualified_name") or "").rsplit(".", 1)[0]
    new_owner = (candidate.get("qualified_name") or "").rsplit(".", 1)[0]
    if old_owner and new_owner and old_owner != new_owner:
        return False
    # Require a distinctive unchanged body witness, not just name or signature.
    body = []
    for old_line, new_line in zip(old_lines[i + 1:i + 5], new_lines[j + 1:j + 5]):
        if old_line != new_line or old_line.strip().startswith("}"):
            break
        body.append(old_line)
    if not any(re.search(r"\w.\w", row.strip()) and re.search(r"[;=(]", row) for row in body):
        return False
    witness = new_lines[j:j + len(body) + 1]
    return len(find_ranges(new_lines, witness)) == 1


def resolve_endpoint(sources, endpoint, by_path, revision):
    prior = endpoint.get("last_verified_endpoint") or endpoint
    proof = prior.get("source")
    result = {"before": prior["id"], "after": None, "status": "unresolved", "reason": "endpoint_without_source"}
    if not proof:
        return result
    evidence = reconcile_evidence(sources, proof, revision)
    if evidence["reason"] in EVIDENCE_ERRORS:
        return {**result, "reason": evidence["reason"], "source": evidence}
    old = proof.get("last_verified") or proof["origin"]
    path, route = follow_path(sources, old, revision)
    if path is None:
        return {**result, "reason": route, "status": evidence["status"], "source": evidence}
    candidates = []
    file_entity = (prior.get("entity_kind") in {"repository_file", "file"} or
                   prior["label"] in {old["path"], PurePosixPath(old["path"]).name})
    for node in by_path[path]:
        if file_entity:
            if node.get("entity_kind") in {"repository_file", "file"} or (
                node["label"] in {path, PurePosixPath(path).name} and
                node.get("file_type") in {"code", "document", "image"}
            ):
                # Git supplies file identity; a modified rename is only accepted
                # when the saved anchor still supports the destination.
                if route != "git_rename" or evidence["status"] in CONFIRMED:
                    candidates.append((node, "verified_file_identity"))
        elif (evidence["status"] in CONFIRMED and node["label"] == prior["label"]
              and location(node.get("source_location")) == evidence["after"]["lines"]
              and (not prior.get("qualified_name") or node.get("qualified_name") == prior["qualified_name"])):
            candidates.append((node, "verified_declaration_anchor"))
        elif renamed_symbol(sources, prior, node, path, revision):
            candidates.append((node, "verified_symbol_rename"))
    if len(candidates) != 1:
        if candidates:
            return {**result, "reason": "ambiguous_structural_endpoint",
                    "candidates": sorted(n["id"] for n, _ in candidates), "source": evidence}
        return {**result, "reason": "endpoint_missing_from_a_b", "source": evidence}
    node, reason = candidates[0]
    source = anchor_at(sources, revision, path, location(node.get("source_location")))
    updated = {k: node.get(k) for k in ("id", "label", "qualified_name", "entity_kind")}
    updated["source"] = source
    changed = node["id"] != prior["id"] or evidence["status"] == "reference_updated"
    return {**result, "after": updated, "source": evidence, "reason": reason,
            "status": "reference_updated" if changed else "preserved"}


def structural_nodes(native, enrichment):
    nodes = {node["id"]: node.copy() for node in native["nodes"]}
    for op in enrichment["operations"]:
        if op["operation"] == "add_node":
            nodes[op["identity"]] = op["value"].copy()
    for op in enrichment["operations"]:
        if op["operation"] == "annotate_node":
            nodes[op["identity"]].update(op["value"])
    by_path = defaultdict(list)
    for node in nodes.values():
        by_path[node.get("source_file")].append(node)
    return by_path


def verified_retirement(sources, key, records, proofs, revision):
    decision = records[key]["retirement"]
    if not isinstance(decision, dict) or not isinstance(decision.get("reason"), str) or not decision["reason"].strip():
        return False
    at = decision.get("revision")
    evidence = decision.get("evidence")
    if (not isinstance(at, str) or not isinstance(evidence, list) or not evidence
            or any(not isinstance(proof, str) or proof not in proofs for proof in evidence)
            or len(set(evidence)) != len(evidence)):
        return False
    try:
        if not sources.is_ancestor(at, revision):
            return False
    except ValueError:
        return False
    for identifier in evidence:
        proof = proofs[identifier]
        if (verify_proof(sources, proof) or proof["origin"]["revision"] != at
                or not proof.get("content_sha256")):
            return False
    visited = {key}
    successor = decision.get("successor")
    while successor is not None:
        if (not isinstance(successor, str) or successor in visited or successor not in records
                or records[successor]["kind"] != records[key]["kind"]):
            return False
        visited.add(successor)
        later = records[successor].get("retirement")
        successor = later.get("successor") if isinstance(later, dict) else None
    return True


def reconcile(sources, store, native, enrichment):
    revision = native["revision"]
    updated = deepcopy(store)
    updated["revision"] = revision
    proofs = {key: reconcile_evidence(sources, proof, revision) for key, proof in store["evidence"].items()}
    integrity_errors = [{"code": outcome["reason"], "item": key}
                        for key, outcome in proofs.items() if outcome["reason"] in EVIDENCE_ERRORS]
    for key, proof in proofs.items():
        if proof["status"] in CONFIRMED:
            updated["evidence"][key]["last_verified"] = proof["after"]
    by_path = structural_nodes(native, enrichment)
    endpoints = {key: resolve_endpoint(sources, ref, by_path, revision)
                 for key, ref in store["structural_endpoints"].items()}
    for key, endpoint in endpoints.items():
        source = store["structural_endpoints"][key].get("source")
        problem = verify_proof(sources, source) if source else None
        if problem or endpoint["reason"] in EVIDENCE_ERRORS:
            integrity_errors.append({"code": problem or endpoint["reason"], "item": key})
        if endpoint["status"] in CONFIRMED:
            updated["structural_endpoints"][key]["last_verified_endpoint"] = endpoint["after"]

    results = {}
    for key, record in sorted(store["records"].items(), key=lambda item: (item[1]["kind"] != "node", item[0])):
        bad_support = sorted({ev for group in record["support"] for ev in group if ev not in proofs})
        for evidence_id in bad_support:
            integrity_errors.append({"code": "missing_semantic_evidence",
                                     "item": {"record": key, "evidence": evidence_id}})
        groups = [[proofs.get(ev, {}).get("status", "unresolved") for ev in group]
                  for group in record["support"]]
        required = [group for group in groups if not CONFIRMED.intersection(group)]
        linked = {}
        for endpoint in record["endpoints"]:
            if endpoint in endpoints:
                linked[endpoint] = endpoints[endpoint]["status"]
            else:
                if store["records"].get(endpoint, {}).get("kind") != "node":
                    integrity_errors.append({"code": "unknown_semantic_endpoint",
                                             "item": {"record": key, "endpoint": endpoint}})
                linked[endpoint] = results.get(endpoint, {}).get("status", "unresolved")
        status, reason = "preserved", "support_and_endpoints_verified"
        retirement = None
        if "retirement" in record:
            if verified_retirement(sources, key, store["records"], store["evidence"], revision):
                retirement = record["retirement"]
                status, reason = "invalidated", "explicit_semantic_retirement"
            else:
                integrity_errors.append({"code": "invalid_semantic_retirement", "item": key})
                status, reason = "unresolved", "invalid_semantic_retirement"
        elif record["kind"] == "hyperedge" and record.get("approved_endpoints") != record["endpoints"]:
            status, reason = "review_required", "hyperedge_membership_changed"
            integrity_errors.append({"code": "hyperedge_membership_changed", "item": key})
        elif any(all(s == "invalidated" for s in g) for g in required) or "invalidated" in linked.values():
            status, reason = "invalidated", "required_support_or_endpoint_removed"
        elif any("review_required" in g for g in required) or "review_required" in linked.values():
            status, reason = "review_required", "relevant_evidence_or_endpoint_needs_review"
        elif required or not groups or "unresolved" in linked.values():
            status, reason = "unresolved", "missing_support_or_structural_endpoint"
        elif any("reference_updated" in g for g in groups) or "reference_updated" in linked.values():
            status, reason = "reference_updated", "verified_relocation_or_endpoint_update"
        updated["records"][key]["validation"] = status
        updated["records"][key]["validation_reason"] = reason
        if status in CONFIRMED:
            updated["records"][key]["last_confirmed_revision"] = revision
        elif record.get("last_confirmed_revision") or record["validation"] in CONFIRMED | {"imported"}:
            updated["records"][key]["last_confirmed_revision"] = (
                record.get("last_confirmed_revision") or store["revision"])
        results[key] = {"kind": record["kind"], "before": record["validation"], "status": status,
                        "reason": reason, "support": record["support"], "endpoints": linked}
        if retirement is not None:
            results[key]["retirement"] = retirement
        if record["kind"] == "hyperedge":
            results[key]["membership"] = {"approved": record.get("approved_endpoints"),
                                          "current": record["endpoints"]}
    confirmed = sorted(key for key in results if results[key]["status"] in CONFIRMED)
    old_tree, new_tree = sources.tree(store["revision"]), sources.tree(revision)
    renames = sources.renames(store["revision"], revision)
    changes = {path: {"before": old_tree.get(path), "after": new_tree.get(path)}
               for path in sorted(old_tree.keys() | new_tree.keys()) if old_tree.get(path) != new_tree.get(path)
               and not path.startswith("graphify-out/")}
    original = {renames.get(proof["origin"]["path"], proof["origin"]["path"])
                for proof in store["evidence"].values()}
    possible = [path for path, versions in changes.items() if versions["after"] and
                (path in {"README.md", "AGENTS.md"} or path.startswith(("docs/", "apps/", "firmware/"))) and
                versions["after"] not in {old_tree.get(old) for old, new in renames.items() if new == path}]
    report = {"revision": revision, "from_revision": store["revision"], "counts": dict(
        Counter(f"{r['kind']}:{r['status']}" for r in results.values())),
        "records": results, "evidence": proofs, "structural_endpoints": endpoints,
        "integrity_errors": integrity_errors,
        "confirmed_ids": confirmed, "source_changes": changes, "git_renames": renames,
        "possible_new_knowledge": [{"path": p, "existing_evidence": p in original,
                                    "reason": "source_changed_requires_content_review"} for p in possible]}
    return updated, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    sub = parser.add_subparsers(dest="command", required=True)
    initial = sub.add_parser("bootstrap")
    initial.add_argument("--official-ref", default="373b85c")
    run = sub.add_parser("reconcile")
    for name in ("semantic", "native", "enrichment"):
        run.add_argument(f"--{name}", required=True, type=Path)
    for command in (initial, run):
        command.add_argument("--output", required=True, type=Path, help="Diretório novo fora do checkout.")
    args = parser.parse_args()
    try:
        root = Path(git(args.repo, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve()
        output = args.output.resolve()
        if output.is_relative_to(root) or output.exists():
            parser.error("--output precisa ser um diretório novo fora do checkout.")
        sources = GitSources(root)
        if args.command == "bootstrap":
            ref = git(root, "rev-parse", "--verify", "--end-of-options",
                      f"{args.official_ref}^{{commit}}").decode("ascii").strip()
            raw = git(root, "cat-file", "blob", f"{ref}:graphify-out/graph.json")
            store, report = bootstrap(json.loads(raw), ref, sources, sha(raw))
            report_name = "inventory.json"
        else:
            inputs = {name: getattr(args, name).read_bytes() for name in ("semantic", "native", "enrichment")}
            store, native, enrichment = (json.loads(data) for data in inputs.values())
            for item, layer in ((store, "semantic"), (native, "native"), (enrichment, "deterministic_enrichment")):
                if item.get("schema_version") != 1 or item.get("layer") != layer:
                    raise ValueError(f"Formato incompatível: {layer}")
            if (native["revision"] != enrichment["revision"] or sha(inputs["native"]) != enrichment["native_sha256"]
                    or native["input_blobs"] != sources.corpus(native["revision"])):
                raise ValueError("As camadas A e B não correspondem ao mesmo snapshot Git.")
            store, report = reconcile(sources, store, native, enrichment)
            report["input_sha256"] = {name: sha(data) for name, data in inputs.items()}
            report_name = "review.json"
        output.mkdir()
        write_json(output / "semantic.json", store)
        write_json(output / report_name, report)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    print(output / report_name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
