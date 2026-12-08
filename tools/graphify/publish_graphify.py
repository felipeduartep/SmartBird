"""Publish one approved Graphify candidate as a fast-forward of its source revision."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from candidate_graphify import ARTIFACTS, read_json, resolve_revision
from semantic_store import GitSources, sha
from update_graphify import git


INVENTORY = "tools/graphify/data/semantic.json"
MAIN = "refs/heads/main"


def inventory_digest(store):
    state = {key: value for key, value in store.items() if key != "publication"}
    return sha(json.dumps(state, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def approved_files(candidate, revision):
    result = read_json(candidate / "validation.json")
    repeat = result.get("reproducibility", {})
    if (result["status"] != "passed" or result["errors"] or result["revision"] != revision
            or not repeat.get("identical")):
        raise ValueError("Candidato sem validação aprovada para a revisão solicitada.")
    artifacts = {name: (candidate / name).read_bytes() for name in ARTIFACTS}
    digests = {name: sha(data) for name, data in artifacts.items()}
    inventory = (candidate / "semantic-reconciled.json").read_bytes()
    semantic = sha(inventory)
    if (repeat["first"] != digests or repeat["second"] != digests
            or repeat["first_intermediates"]["semantic"] != semantic
            or repeat["second_intermediates"]["semantic"] != semantic):
        raise ValueError("Os arquivos recebidos divergem dos hashes da validação.")
    store = json.loads(inventory)
    if store["revision"] != revision or json.loads(artifacts["graph.json"])["built_at_commit"] != revision:
        raise ValueError("A revisão do inventário ou do grafo diverge da revisão validada.")
    store["publication"] = {"revision": revision, "sha256": digests, "inventory_sha256": inventory_digest(store)}
    payload = (json.dumps(store, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    return {**{f"graphify-out/{name}": data for name, data in artifacts.items()}, INVENTORY: payload}


def publish(repository, revision, candidate):
    if resolve_revision(repository, "HEAD") != revision or git(repository, "status", "--porcelain"):
        raise ValueError("A publicação exige um checkout limpo na revisão validada.")
    files = approved_files(candidate, revision)
    remote = git(repository, "ls-remote", "--exit-code", "origin", MAIN).decode("ascii").split()
    if remote != [revision, MAIN]:
        raise ValueError("Candidato desatualizado. A main avançou desde a revisão validada.")

    current = read_json(repository / INVENTORY)
    previous = current.get("publication")
    if previous:
        sources = GitSources(repository)
        if (previous["inventory_sha256"] == inventory_digest(current)
                and sources.corpus(previous["revision"]) == sources.corpus(revision)):
            print("Nenhuma mudança relevante desde a publicação anterior.")
            return
    if all((repository / path).read_bytes() == data for path, data in files.items()):
        print("Os quatro arquivos já estão publicados.")
        return

    with tempfile.TemporaryDirectory(prefix="graphify-hooks-") as directory:
        hooks = Path(directory)
        guard = hooks / "pre-push"
        # Check the ref advertised by this push, including a rewind after ls-remote.
        # The server then rejects any change since that advertisement.
        guard.write_bytes(b"""#!/bin/sh
while read -r local_ref local_oid remote_ref remote_oid; do
    if [ "$remote_ref" != refs/heads/main ] || [ "$remote_oid" != "$GRAPHIFY_SOURCE_REVISION" ]; then
        echo "Graphify: main moved during publication." >&2
        exit 1
    fi
done
""")
        guard.chmod(0o755)
        for path, data in files.items():
            (repository / path).write_bytes(data)
        git(repository, "-c", "core.autocrlf=false", "add", "--", *files)
        if any(git(repository, "cat-file", "blob", f":{path}") != data for path, data in files.items()):
            raise ValueError("A área de staging alterou os bytes aprovados.")
        git(repository, "-c", f"core.hooksPath={hooks.as_posix()}",
            "-c", "user.name=github-actions[bot]", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit", "-m", "chore(graphify): publicar grafo validado")
        subprocess.run(["git", "-C", str(repository), "-c", f"core.hooksPath={hooks.as_posix()}",
                        "push", "origin", f"HEAD:{MAIN}"], check=True,
                       env={**os.environ, "GRAPHIFY_SOURCE_REVISION": revision})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--revision", required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--prepare", type=Path, help="Grava o pacote aprovado em um diretório novo, sem publicar.")
    args = parser.parse_args()
    try:
        candidate = args.candidate.resolve()
        if args.prepare:
            files = approved_files(candidate, args.revision)
            args.prepare.mkdir()
            for path, data in files.items():
                output = args.prepare / path
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(data)
        else:
            publish(args.repo.resolve(), args.revision, candidate)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Publicação recusada: {error}\n")


if __name__ == "__main__":
    main()
