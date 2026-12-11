
"""Build and validate a SmartBird graph candidate in an isolated output directory."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

from compose_graphify import compose
from enrich_graphify import enrich_revision
from export_candidate import export, historical_comparison, metrics
from reconcile_semantics import reconcile
from semantic_store import GitSources, sha
from update_graphify import extract_revision, git, write_json


TOOLS = Path(__file__).resolve().parent
ARTIFACTS = ("graph.json", "graph.html", "GRAPH_REPORT.md")
INVENTORY = "tools/graphify/data/semantic.json"


def read_json(path):
    return json.loads(path.read_bytes())


def resolve_revision(repository, revision):
    return git(repository, "rev-parse", "--verify", "--end-of-options",
               f"{revision}^{{commit}}").decode("ascii").strip()


def official_files(repository):
    return {name: (repository / "graphify-out" / name).read_bytes() for name in ARTIFACTS}


def git_history(repository, published, official, validation):
    historical = {}
    for name, data in official.items():
        historical[name] = git(repository, "cat-file", "blob", f"{published}:graphify-out/{name}")
        if data.replace(b"\r\n", b"\n") != historical[name].replace(b"\r\n", b"\n"):
            validation["errors"].append({"code": "official_baseline_mismatch", "item": name})
    return historical


def verify_revision_artifacts(repository, revision, historical, validation):
    tree = GitSources(repository).tree(revision)
    for name, expected in historical.items():
        path = f"graphify-out/{name}"
        blob = tree.get(path)
        data = git(repository, "cat-file", "blob", blob) if blob else b""
        if data.replace(b"\r\n", b"\n") != expected.replace(b"\r\n", b"\n"):
            validation["errors"].append({"code": "revision_official_baseline_mismatch", "item": name})


def verify_publication(repository, revision, official, publication, validation):
    source = resolve_revision(repository, publication["revision"])
    git(repository, "merge-base", "--is-ancestor", source, revision)
    published = {name: git(repository, "cat-file", "blob", f"{revision}:graphify-out/{name}")
                 for name in ARTIFACTS}
    for name, data in published.items():
        if sha(data) != publication["sha256"][name]:
            validation["errors"].append({"code": "revision_official_baseline_mismatch", "item": name})
        if data.replace(b"\r\n", b"\n") != official[name].replace(b"\r\n", b"\n"):
            validation["errors"].append({"code": "official_baseline_mismatch", "item": name})
    if json.loads(published["graph.json"])["built_at_commit"] != source:
        validation["errors"].append({"code": "publication_source_mismatch", "item": source})


def verify_inventory_history(baseline, previous, validation):
    archived_proofs = {}
    stack = list(baseline["evidence"].values())
    while stack:
        for key, proof in stack.pop().get("supersedes", {}).items():
            archived_proofs.setdefault(key, []).append(proof)
            stack.append(proof)
    for section, stable in (("records", ("id", "kind", "endpoints", "origin_revision")),
                            ("evidence", ("origin", "content_sha256")),
                            ("structural_endpoints", ("id", "source"))):
        for key, old in previous[section].items():
            new = baseline[section].get(key)
            item = {"section": section, "id": key}
            if section == "evidence" and old in archived_proofs.get(key, ()):
                continue
            if new is None:
                validation["errors"].append({"code": "missing_inventory_history", "item": item})
                continue
            if (any(new.get(field) != old.get(field) for field in stable)
                    or section == "evidence" and (
                        old.get("last_verified") and not new.get("last_verified")
                        or any(history not in archived_proofs.get(proof_id, ())
                               for proof_id, history in old.get("supersedes", {}).items()))
                    or section == "records" and (
                        new["attributes"].get("relation") != old["attributes"].get("relation")
                        or old.get("retirement") and new.get("retirement") != old["retirement"]
                        or old.get("last_confirmed_revision") and
                        old["last_confirmed_revision"] != new.get("last_confirmed_revision"))):
                validation["errors"].append({"code": "changed_inventory_history", "item": item})


def previous_inventory(repository, revision, base_revision):
    if base_revision is None:
        parents = git(repository, "rev-list", "--parents", "-n", "1", revision).decode("ascii").split()
        base_revision = parents[1] if len(parents) > 1 else None
    if base_revision is None:
        return None
    base = resolve_revision(repository, base_revision)
    sources = GitSources(repository)
    if not sources.is_ancestor(base, revision):
        raise ValueError("A base do inventário não é ancestral da revisão analisada.")
    blob = sources.tree(base).get(INVENTORY)
    return json.loads(git(repository, "cat-file", "blob", blob)) if blob else None


def isolated_env(home):
    home.mkdir()
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR") if key in os.environ}
    env.update(HOME=str(home), USERPROFILE=str(home), TMPDIR=str(home), TMP=str(home), TEMP=str(home),
               PYTHONUTF8="1", PYTHONHASHSEED="0")
    return env


def verify_query(directory, graph, env):
    graph_file = directory / "graphify-out" / "graph.json"
    nodes = {node["id"]: node for node in graph["nodes"]}
    cross_sketch = [edge for edge in graph["links"] if edge["relation"] == "calls"
                    and nodes[edge["source"]].get("source_file", "").endswith(".ino")
                    and nodes[edge["target"]].get("source_file", "").endswith((".cpp", ".cc", ".cxx"))]
    if not cross_sketch:
        return [{"operation": "path", "exit_code": None, "ok": False,
                 "diagnostic": "Nenhuma chamada verificável de sketch a outra unidade de compilação."}]
    sample = cross_sketch[0]
    source, target = nodes[sample["source"]], nodes[sample["target"]]
    name = target["label"].removesuffix("()")
    commands = [
        (["query", name, "--seed", target["id"], "--budget", "900", "--graph", str(graph_file)],
         ("Graph:", name)),
        (["path", source["id"], target["id"]], (name, "calls")),
    ]
    checks = []
    for args, expected in commands:
        response = subprocess.run([sys.executable, "-B", "-s", "-m", "graphify", *args], cwd=directory,
                                  env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=60)
        ok = response.returncode == 0 and all(token in response.stdout for token in expected)
        if args[0] == "query":
            ok = ok and f"({len(graph['nodes'])} nodes)" in response.stdout
        checks.append({"operation": args[0], "exit_code": response.returncode, "ok": ok,
                       **({"diagnostic": (response.stdout + response.stderr).replace(str(directory), ".")}
                          if not ok else {})})
    return checks


def pass_candidate(repository, revision, stage, baseline, history, prior_ids):
    work = stage / "native"
    work.mkdir(parents=True)
    if extract_revision(repository, revision, work):
        return {"errors": [{"code": "native_extraction_failed", "item": read_json(work / "run.json")}],
                "warnings": []}, None, None, None
    native_bytes = (work / "native.json").read_bytes()
    native = json.loads(native_bytes)
    env = isolated_env(stage / "home")
    sources = GitSources(repository)
    if native["revision"] != revision or native["input_blobs"] != sources.corpus(revision):
        return {"errors": [{"code": "native_snapshot_mismatch", "item": revision}], "warnings": []}, None, None, None

    @lru_cache(maxsize=None)
    def read_blob(blob):
        return git(repository, "cat-file", "blob", blob)

    enrichment = enrich_revision(native, read_blob)
    enrichment["native_sha256"] = sha(native_bytes)
    b_path = stage / "enrichment.json"
    write_json(b_path, enrichment)
    store, review = reconcile(sources, baseline, native, enrichment)
    review["input_sha256"] = {"native": sha(native_bytes), "enrichment": sha(b_path.read_bytes())}
    write_json(stage / "semantic.json", store)
    write_json(stage / "review.json", review)
    graph, validation = compose(native, sha(native_bytes), enrichment, store, review, baseline, read_blob)
    validation["intermediates"] = {**review["input_sha256"],
                                   **{name: sha((stage / f"{name}.json").read_bytes())
                                      for name in ("semantic", "review")}}
    validation["sketches"] = read_json(work / "run.json")["sketches"]
    validation["structural_review_count"] = len(enrichment["review"])
    write_json(stage / "structural-review.json", enrichment["review"])
    if validation["errors"]:
        return validation, graph, store, review
    try:
        comparison = historical_comparison(graph, history, review, validation, prior_ids)
        export(stage / "graphify-out", graph, comparison)
        validation["graphify_queries"] = verify_query(stage, graph, env)
        for check in validation["graphify_queries"]:
            if not check["ok"]:
                validation["errors"].append({"code": "graphify_query_failed", "item": check["operation"]})
        write_json(stage / "comparison.json", comparison)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        validation["errors"].append({"code": "export_validation_failed", "item": str(error)})
    return validation, graph, store, review


def run(repository, revision, output, semantic, base_revision=None):
    validation = {"revision": revision, "errors": [], "warnings": []}
    original = official_files(repository)
    baseline = read_json(semantic)
    previous = previous_inventory(repository, revision, base_revision)
    if previous is not None:
        verify_inventory_history(baseline, previous, validation)
    prior_ids = set((previous or baseline)["records"])
    baseline_ref = resolve_revision(repository, baseline["baseline"]["artifact_revision"])
    if "publication" in baseline:
        verify_publication(repository, revision, original, baseline["publication"], validation)
        historical_graph = git(repository, "cat-file", "blob", f"{baseline_ref}:graphify-out/graph.json")
    else:
        historical = git_history(repository, baseline_ref, original, validation)
        verify_revision_artifacts(repository, revision, historical, validation)
        historical_graph = historical["graph.json"]
    if sha(historical_graph) != baseline["baseline"]["graph_sha256"]:
        validation["errors"].append({"code": "semantic_baseline_digest_mismatch", "item": baseline_ref})
    history = json.loads(historical_graph)
    store = None
    if baseline.get("layer") != "semantic" or baseline.get("schema_version") != 1:
        validation["errors"].append({"code": "invalid_semantic_baseline", "item": baseline_ref})
    with tempfile.TemporaryDirectory(prefix=".candidate-", dir=output) as directory:
        work = Path(directory).resolve()
        if not validation["errors"]:
            first = work / "first"
            validation_pass, graph, store, review = pass_candidate(repository, revision, first, baseline, history,
                                                                  prior_ids)
            validation.update(validation_pass)
            if review is not None:
                write_json(output / "semantic-review.json", review)
            if (first / "structural-review.json").is_file():
                shutil.copyfile(first / "structural-review.json", output / "structural-review.json")
            if not validation["errors"]:
                second = work / "second"
                check, _, store_again, review_again = pass_candidate(repository, revision, second, baseline, history,
                                                                    prior_ids)
                if check["errors"]:
                    validation["errors"].extend(check["errors"])
                else:
                    first_hash = {n: sha((first / "graphify-out" / n).read_bytes()) for n in ARTIFACTS}
                    second_hash = {n: sha((second / "graphify-out" / n).read_bytes()) for n in ARTIFACTS}
                    consistent = (first_hash == second_hash and store == store_again and review == review_again
                                  and validation["intermediates"] == check["intermediates"]
                                  and (first / "comparison.json").read_bytes() ==
                                  (second / "comparison.json").read_bytes())
                    validation["reproducibility"] = {"identical": consistent, "first": first_hash,
                                                     "second": second_hash,
                                                     "first_intermediates": validation["intermediates"],
                                                     "second_intermediates": check["intermediates"]}
                    if not consistent:
                        validation["errors"].append({"code": "non_reproducible_candidate", "item": revision})
            if graph is not None:
                validation["metrics"] = metrics(graph)
        after = official_files(repository)
        validation["official_hashes"] = {name: {"before": sha(original[name]), "after": sha(after[name])}
                                         for name in ARTIFACTS}
        if after != original:
            validation["errors"].append({"code": "official_files_changed", "item": revision})
        if not validation["errors"]:
            for name in ARTIFACTS:
                shutil.copyfile(first / "graphify-out" / name, output / name)
            shutil.copyfile(first / "comparison.json", output / "historical-comparison.json")
            write_json(output / "semantic-reconciled.json", store)
        elif store is not None:
            write_json(output / "semantic-pending.json", store)
    validation["status"] = "passed" if not validation["errors"] else "failed"
    write_json(output / "validation.json", validation)
    return 0 if validation["status"] == "passed" else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=TOOLS.parents[1])
    parser.add_argument("--revision", required=True)
    parser.add_argument("--base-revision", help="Commit ancestral com o inventário anterior, por padrão o primeiro pai.")
    parser.add_argument("--semantic", type=Path, default=TOOLS / "data" / "semantic.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        repository = Path(git(args.repo, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve()
        revision = resolve_revision(repository, args.revision)
        output = args.output.resolve()
        if output.is_relative_to(repository):
            parser.error("--output precisa ficar fora do checkout.")
        output.mkdir()
    except (OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    try:
        result = run(repository, revision, output, args.semantic.resolve(), args.base_revision)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        write_json(output / "validation.json", {"status": "failed", "revision": revision,
                                               "errors": [{"code": "pipeline_failed", "item": str(error)}]})
        result = 1
    print(output / "validation.json", file=sys.stderr if result else sys.stdout)
    return result


if __name__ == "__main__":
    sys.exit(main())
