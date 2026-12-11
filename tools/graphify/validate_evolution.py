"""Exercise versioned evolution scenarios in disposable local clones."""

import argparse
import json
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from candidate_graphify import ARTIFACTS, official_files, read_json, resolve_revision
from semantic_store import GitSources, anchor_at, sha
from update_graphify import git, write_json
from validate_graphify import SKETCHES


TOOLS = Path(__file__).resolve().parent
DOC = "docs/documento-mestre.md"
CPP = "firmware/arduino-mega/Controle_SB.cpp"
WEB = "apps/web/app.js"
PIN = "firmware/arduino-mega/Hardware_SB.h"
ADDITIONS = (b"\nstatic void phase5Tick() {\n    atualizarControle();\n}\n"
             b"static void phase5Caller() {\n    phase5Tick();\n}\n")
FIXTURE_DOC = "docs/phase5-evidence.md"
FIXTURE_FACT = "phase5:alternative-evidence"


def append(path, value):
    with path.open("ab") as stream:
        stream.write(value)


def signatures(graph):
    return ({n["id"] for n in graph.get("nodes", [])},
            {(e["source"], e["relation"], e["target"]) for e in graph.get("links", [])})


def calls(graph):
    labels = {n["id"]: n["label"] for n in graph.get("nodes", [])}
    return {(labels[e["source"]], labels[e["target"]]) for e in graph.get("links", [])
            if e["relation"] == "calls"}


class Suite:
    def __init__(self, repository, work, revision, seed):
        self.repository, self.work, self.revision, self.seed = repository, work, revision, seed
        self.candidate = TOOLS / "candidate_graphify.py"

    def clone(self, name):
        repo = self.work / f"repo-{name}"
        git(self.repository, "clone", "--local", "--no-hardlinks", "--no-checkout", "--quiet",
            str(self.repository), str(repo))
        git(repo, "config", "--local", "core.autocrlf", "false")
        self.checkout(repo)
        return repo

    def checkout(self, repo, revision=None):
        git(repo, "checkout", "--quiet", "--detach", revision or self.revision)

    def commit(self, repo, title):
        resolved = repo.resolve()
        if not resolved.is_relative_to(self.work) or resolved == self.work:
            raise ValueError("Commit experimental fora de uma cópia descartável.")
        git(resolved, "add", "-A")
        git(resolved, "-c", "user.name=SmartBird Graphify Validation",
            "-c", "user.email=graphify-validation@example.invalid",
            "-c", f"core.hooksPath={self.work / 'empty-hooks'}",
            "commit", "--quiet", "--no-gpg-sign", "-m", title)
        return resolve_revision(resolved, "HEAD")

    def execute(self, case, repo, label, *, revision=None, seed=None, parent="A", expected=0, error=None):
        revision = revision or resolve_revision(repo, "HEAD")
        seed = seed or self.confirmed
        dest = self.work / case
        original = official_files(repo)
        started = time.monotonic()
        proc = subprocess.run([sys.executable, "-B", str(self.candidate), "--repo", str(repo),
                               "--revision", revision, "--semantic", str(seed), "--output", str(dest)],
                              capture_output=True, timeout=240)
        seconds = round(time.monotonic() - started, 3)
        validation = read_json(dest / "validation.json")
        file = dest / "semantic-review.json"
        review = read_json(file) if file.is_file() else {}
        graph_file = dest / "graph.json"
        graph = read_json(graph_file) if graph_file.is_file() else {}
        previous = self.work / parent if parent else None
        reference = read_json(previous / "graph.json") if previous and (previous / "graph.json").is_file() else {}
        old_nodes, old_edges = signatures(reference)
        nodes, edges = signatures(graph)
        statuses = {key: value["status"] for key, value in review.get("records", {}).items()}
        old_review = previous / "semantic-review.json" if previous else None
        old_status = (read_json(old_review)["records"] if old_review and old_review.is_file() else {})
        expected_evidence = {key: r["status"] for key, r in review.get("evidence", {}).items()}
        old_evidence = read_json(old_review)["evidence"] if old_review and old_review.is_file() else {}
        changes = {
            "nodes_added": sorted(nodes - old_nodes), "nodes_removed": sorted(old_nodes - nodes),
            "relations_added": sorted(edges - old_edges), "relations_removed": sorted(old_edges - edges),
        } if graph and reference else None
        intact = official_files(repo) == original
        errors = [e["code"] for e in validation["errors"]]
        result = {"case": case, "expected": label, "revision": revision, "compared_with": parent,
                  "exit_code": proc.returncode, "expected_exit_code": expected, "seconds": seconds,
                  "quality": validation["status"], "errors": errors, "official_intact": intact,
                  "metrics": validation.get("metrics"), "structural_delta": changes,
                  "semantic_counts": dict(Counter(statuses.values())),
                  "semantic_changes": {k: s for k, s in statuses.items() if old_status.get(k, {}).get("status") != s},
                  "evidence_counts": dict(Counter(expected_evidence.values())),
                  "evidence_changes": {k: s for k, s in expected_evidence.items()
                                       if old_evidence.get(k, {}).get("status") != s},
                  "hyperedges": {k: r["status"] for k, r in review.get("records", {}).items() if r["kind"] == "hyperedge"},
                  "state": {k: v for k, v in statuses.items() if v not in {"preserved", "reference_updated"}},
                  "output": case, "checks": {"exit_code": proc.returncode == expected,
                                              "official_intact": intact,
                                              "expected_gate": error in errors if error else not errors,
                                              "candidate_only_on_pass": bool(graph) == (expected == 0)}}
        return result, graph, review

    def finish(self, result, **checks):
        result["checks"].update(checks)
        result["passed"] = all(result["checks"].values())
        write_json(self.work / result["case"] / "scenario.json", result)
        print(f"{result['case']}: {result['passed']} ({result['quality']}, {result['seconds']} s)", flush=True)
        return result

    def code(self):
        repo = self.clone("code")
        append(repo / CPP, ADDITIONS)
        self.commit(repo, "B: add C++ functions and calls")
        results = []
        result, graph, _ = self.execute("B", repo, "As duas chamadas C++ são encontradas.")
        results.append(self.finish(result, new_calls={
            ("phase5Caller()", "phase5Tick()"), ("phase5Tick()", "atualizarControle()")} <= calls(graph)))
        # Bind a test assertion to the actual structural identity produced by B.
        source = next(n for n in graph["nodes"] if n["label"] == "phase5Tick()" and n.get("source_file") == CPP)
        bound_seed = read_json(self.work / "B" / "semantic-reconciled.json")
        proof = next(iter(bound_seed["evidence"]))
        endpoint = source["id"]
        row = int(source["source_location"][1:])
        bound_seed["structural_endpoints"][endpoint] = {
            **{k: source.get(k) for k in ("id", "label", "qualified_name", "entity_kind")},
            "source": anchor_at(GitSources(repo), result["revision"], CPP, [row, row]),
        }
        bound_seed["records"]["phase5:rename"] = fixture_record(bound_seed, proof, "relation", [endpoint, "smartbird_mega"])
        bound_path = self.work / "rename-input.json"
        write_json(bound_path, bound_seed)
        path = repo / CPP
        path.write_bytes(path.read_bytes().replace(b"phase5Tick", b"phase5Pulse"))
        self.commit(repo, "F: rename function, references and bound entity")
        result, graph, review = self.execute("F", repo, "Identidade da afirmação preservada após renomeação da função.",
                                             seed=bound_path, parent="B")
        results.append(self.finish(result, renamed_call=("phase5Caller()", "phase5Pulse()") in calls(graph),
                                   structural_identity=review["structural_endpoints"][endpoint]["reason"] ==
                                   "verified_symbol_rename", assertion="phase5:rename" in review["confirmed_ids"]))
        path.write_bytes(path.read_bytes().removesuffix(ADDITIONS.replace(b"phase5Tick", b"phase5Pulse")))
        self.commit(repo, "G: remove experimental functions and references")
        result, graph, review = self.execute("G", repo, "Funções removidas. A relação fica no inventário para revisão.",
                                             seed=self.work / "F" / "semantic-reconciled.json", parent="F")
        results.append(self.finish(result, missing_entity=review["records"]["phase5:rename"]["status"] == "unresolved"))
        self.checkout(repo)
        for id_, sketch in enumerate(SKETCHES):
            path = repo / sketch
            append(path, f"\nvoid phase5Sketch{id_}() {{ loop(); }}\n".encode())
        self.commit(repo, "C: add one function per sketch")
        result, graph, _ = self.execute("C", repo, "Ambos os sketches usam suas novas funções.")
        results.append(self.finish(result, sketch_functions=all(any(n["label"] == f"phase5Sketch{i}()"
                        and n.get("source_file") == p for n in graph["nodes"]) for i, p in enumerate(SKETCHES))))
        self.checkout(repo)
        append(repo / WEB, b"\nconst Phase5Object = { start() { setTimeout(() => this.tick()); }, tick() {} };\n")
        self.commit(repo, "D: add JS object methods and callback")
        result, graph, _ = self.execute("D", repo, "O callback explícito tem chamada ligada ao método qualificado.")
        results.append(self.finish(result, callback_call=("Callback de Phase5Object.start", "tick()") in calls(graph)))
        self.checkout(repo)
        append(repo / "tools/graphify/validate_graphify.py",
               b"\ndef phase5Recursive(n):\n    return phase5Recursive(n - 1) if n else 0\n")
        self.commit(repo, "M: add demonstrably recursive Python function")
        result, graph, _ = self.execute("M", repo, "Uma recursão legítima adicional sobrevive.")
        results.append(self.finish(result, recursion=("phase5Recursive()", "phase5Recursive()") in calls(graph)))
        return results

    def evidence(self):
        repo = self.clone("evidence")
        doc = repo / DOC
        original = doc.read_bytes()
        append(doc, b"\n<!-- phase5: unrelated comment -->\n")
        self.commit(repo, "H: edit outside semantic anchors")
        result, _, review = self.execute("H", repo, "Todas as afirmações permanecem confirmadas.")
        results = [self.finish(result, unchanged=len(review["confirmed_ids"]) == self.confirmed_count)]
        after_h = result["revision"]
        doc.rename(repo / "docs/phase5-dangling.md")
        self.commit(repo, "E-dangling: rename without fixing references")
        result, _, _ = self.execute("E-dangling", repo, "Renomeação com links quebrados é recusada com IDs portáteis.",
                                    seed=self.work / "H" / "semantic-reconciled.json", parent="H",
                                    expected=1, error="dangling_relation")
        details = read_json(self.work / "E-dangling" / "validation.json")["errors"]
        results.append(self.finish(result, stable_missing_ids=all(
            item["item"][2].startswith("missing_file:") for item in details if item["code"] == "dangling_relation")))
        self.checkout(repo, after_h)
        (repo / "docs/manual-usuario.md").rename(repo / "docs/phase5-master.md")
        for name in git(repo, "ls-files", "-z", "--", "*.md").decode().split("\0"):
            if name:
                path = repo / name
                if not path.is_file():
                    continue  # The old name remains in the index until the commit.
                raw = path.read_bytes()
                repaired = raw.replace(b"manual-usuario.md", b"phase5-master.md")
                if raw != repaired:
                    path.write_bytes(repaired)
        self.commit(repo, "E: rename a tracked document")
        result, _, review = self.execute("E", repo, "Renomeação Git mantém provas e entidades do documento.",
                                         seed=self.work / "H" / "semantic-reconciled.json", parent="H")
        results.append(self.finish(result, all_confirmed=len(review["confirmed_ids"]) == self.confirmed_count,
                                   relocated=any(x["reason"] in {"same_blob_rename", "git_rename"}
                                                 for x in review["evidence"].values())))
        path = repo / "docs/phase5-master.md"
        approved = path.read_bytes()
        state = self.work / "E" / "semantic-reconciled.json"
        model = read_json(state)
        supported = next(r for r in model["records"].values() if r["kind"] == "node" and r["support"]
                         and any(model["evidence"][g[0]].get("last_verified", {}).get("path") == "docs/phase5-master.md"
                                 for g in r["support"] if len(g) == 1))
        proof = next(model["evidence"][g[0]] for g in supported["support"] if len(g) == 1
                     and model["evidence"][g[0]].get("last_verified", {}).get("path") == "docs/phase5-master.md")
        index = proof["last_verified"]["lines"][0] - 1
        rows = approved.split(b"\n")
        rows[index] += b" (changed assertion in phase5)"
        path.write_bytes(b"\n".join(rows))
        self.commit(repo, "I: change a semantic evidence line")
        result, graph, review = self.execute("I", repo, "Evidência alterada fica pendente e sai do grafo confirmado.",
                                             seed=state, parent="E")
        results.append(self.finish(result, pending=review["records"][supported["id"]]["status"] == "review_required",
                                   excluded=supported["id"] not in {node["id"] for node in graph["nodes"]}))
        first_pending = self.work / "I" / "semantic-reconciled.json"
        append(path, b"\n<!-- phase5: still pending -->\n")
        self.commit(repo, "I-repeat: unrelated commit does not clear semantic review")
        result, _, review = self.execute("I-repeat", repo, "A revisão subsequente mantém a pendência sem bloquear a estrutura.",
                                         seed=first_pending, parent="I")
        repeat_pending = self.work / "I-repeat" / "semantic-reconciled.json"
        expected_confirmation = model["records"][supported["id"]]["last_confirmed_revision"]
        results.append(self.finish(result, still_pending=review["records"][supported["id"]]["status"] == "review_required",
                                   preserved_confirmation=read_json(repeat_pending)["records"][supported["id"]][
                                       "last_confirmed_revision"] == expected_confirmation))
        path.write_bytes(approved)
        self.commit(repo, "I-recovery: restore the checked evidence")
        result, recovered_graph, review = self.execute(
            "I-recovery", repo, "O mesmo ID volta ao conjunto confirmado.",
            seed=repeat_pending, parent="E")
        recovered = read_json(self.work / "I-recovery" / "semantic-reconciled.json")
        results.append(self.finish(result, recovered=supported["id"] in review["confirmed_ids"],
                                   same_structure=signatures(recovered_graph) ==
                                   signatures(read_json(self.work / "E" / "graph.json")),
                                   same_ids=set(recovered["records"]) == set(model["records"]),
                                   same_evidence=set(recovered["evidence"]) == set(model["evidence"]),
                                   original_anchors=all(recovered["evidence"][k]["origin"] == p["origin"]
                                                        for k, p in model["evidence"].items()),
                                   keeps_renamed_reference=any(p.get("last_verified", {}).get("path") == "docs/phase5-master.md"
                                                               for p in recovered["evidence"].values())))
        self.checkout(repo)
        self.assert_original(repo / DOC, original)
        path = repo / PIN
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b"SENSOR_BOIA_AGUA = 30;", b"SENSOR_BOIA_AGUA = 39;"))
        self.commit(repo, "L: alter one hyperedge pin declaration")
        result, _, review = self.execute("L", repo, "A hiperaresta de reposição exige revalidação do pino.")
        results.append(self.finish(result, water_pending="smartbird_reposicao_agua" not in review["confirmed_ids"],
                                   command_intact="smartbird_percurso_comando" in review["confirmed_ids"]))
        return results

    @staticmethod
    def assert_original(path, expected):
        if path.read_bytes() != expected:
            raise ValueError(f"Falha ao preparar cenário independente: {path.name}")

    def alternatives(self):
        repo = self.clone("support")
        path = repo / FIXTURE_DOC
        path.write_bytes(b"# Phase 5 fixture\nPrimary proof.\nAlternative proof.\n")
        rev = self.commit(repo, "Test fixture: two approved alternatives")
        store = read_json(self.confirmed)
        for key, row in (("phase5-primary", 2), ("phase5-secondary", 3)):
            store["evidence"][key] = anchor_at(GitSources(repo), rev, FIXTURE_DOC, [row, row])
        item = fixture_record(store, "phase5-primary")
        item["support"][0].append("phase5-secondary")
        store["records"][FIXTURE_FACT] = item
        seed = self.work / "alternatives-input.json"
        write_json(seed, store)
        path.write_bytes(b"# Phase 5 fixture\nAlternative proof.\n")
        self.commit(repo, "J: remove one of two approved proofs")
        result, _, review = self.execute("J", repo, "A evidência alternativa mantém a afirmação confirmada.", seed=seed)
        first = self.finish(result, alternate=FIXTURE_FACT in review["confirmed_ids"],
                            primary_deleted=review["evidence"]["phase5-primary"]["status"] == "invalidated")
        path.write_bytes(b"# Phase 5 fixture\n")
        self.commit(repo, "K: remove remaining proof")
        result, _, review = self.execute("K", repo, "A remoção comprovada das duas provas invalida a afirmação.",
                                         seed=self.work / "J" / "semantic-reconciled.json", parent="J")
        second = self.finish(result, invalidated=review["records"][FIXTURE_FACT]["status"] == "invalidated",
                             excluded=FIXTURE_FACT not in review["confirmed_ids"])
        return [first, second]

    def failures(self):
        repo = self.clone("failures")
        (repo / ".graphifyrc").unlink()
        self.commit(repo, "N: remove required extraction configuration")
        result, _, _ = self.execute("N", repo, "Extração recusa revisão sem .graphifyrc.", expected=1,
                                     error="native_extraction_failed")
        results = [self.finish(result)]
        self.checkout(repo)
        seed = repo / "tools/graphify/data/phase5-invalid.json"
        invalid = read_json(self.confirmed)
        invalid["baseline"]["graph_sha256"] = "0" * 64
        write_json(seed, invalid)
        self.commit(repo, "O: add a tampered semantic fixture")
        result, _, _ = self.execute("O", repo, "Barreira recusa inventário com SHA-256 inválido.", seed=seed,
                                     expected=1, error="semantic_baseline_digest_mismatch")
        results.append(self.finish(result))
        self.checkout(repo)
        append(repo / "graphify-out/GRAPH_REPORT.md", b"\n# Generated artifact changed in disposable revision\n")
        changed = self.commit(repo, "Q: modify generated artifact only")
        self.checkout(repo)
        result, _, _ = self.execute("Q", repo, "Artefato modificado no commit analisado bloqueia, mesmo com checkout íntegro.",
                                     revision=changed, expected=1, error="revision_official_baseline_mismatch")
        results.append(self.finish(result))
        (repo / "firmware/phase5-untracked.cpp").write_bytes(b"void untrackedNoise(){}")
        (repo / "graphify-out/phase5-cache.json").write_bytes(b'{"derived":true}')
        result, _, _ = self.execute("P", repo, "Não rastreados e artefatos temporários não afetam A/B nem a saída.",
                                     seed=self.seed)
        before = read_json(self.work / "A" / "validation.json")["reproducibility"]
        after = read_json(self.work / "P" / "validation.json").get("reproducibility", {})
        results.append(self.finish(result, same_artifacts=before["first"] == after.get("first"),
                                   same_intermediates=before["first_intermediates"] == after.get("first_intermediates")))
        return results

    def run(self, workers):
        (self.work / "empty-hooks").mkdir()
        base, _, _ = self.execute("A", self.repository, "Duas execuções limpas coincidem e preservam a base oficial.",
                                  revision=self.revision, seed=self.seed, parent=None)
        reproducibility = read_json(self.work / "A" / "validation.json").get("reproducibility", {})
        base = self.finish(base, deterministic=reproducibility.get("identical") is True)
        if not base["passed"]:
            return [base]
        self.confirmed = self.work / "A" / "semantic-reconciled.json"
        self.confirmed_count = sum(r["validation"] in {"preserved", "reference_updated"}
                                   for r in read_json(self.confirmed)["records"].values())
        with ThreadPoolExecutor(max_workers=workers) as pool:
            groups = list(pool.map(lambda method: method(), (self.code, self.evidence, self.alternatives, self.failures)))
        return [base, *sorted((row for group in groups for row in group), key=lambda row: row["case"])]


def fixture_record(store, proof, kind="node", refs=()):
    attributes = {"label": "Approved synthetic assertion", "file_type": "rationale"} if kind == "node" else {
        "relation": "test_binding"}
    return {"id": FIXTURE_FACT if kind == "node" else "phase5:rename", "kind": kind, "attributes": attributes,
            "endpoints": list(refs), "support": [[proof]], "origin_revision": store["revision"],
            "provenance": {"fixture": True}, "validation": "imported"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=TOOLS.parents[1])
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3, 4), default=3)
    args = parser.parse_args()
    repo = Path(git(args.repo, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    out = args.output.resolve()
    if out.is_relative_to(repo) or out.exists():
        parser.error("--output precisa ser um diretório novo fora do checkout.")
    out.mkdir()
    suite = Suite(repo, out, resolve_revision(repo, args.revision), TOOLS / "data" / "semantic.json")
    original = official_files(repo)
    try:
        results = suite.run(args.jobs)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        write_json(out / "suite-error.json", {"error": str(error), "official_intact": original == official_files(repo)})
        raise
    intact = original == official_files(repo)
    write_json(out / "evolution.json", {"revision": suite.revision, "original_official_intact": intact,
                                       "scenarios": results})
    return 0 if intact and all(row["passed"] for row in results) else 1


if __name__ == "__main__":
    sys.exit(main())
