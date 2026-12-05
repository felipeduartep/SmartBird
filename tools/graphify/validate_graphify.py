"""Exercise Graphify on disposable checkouts and record an element-level diff."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from importlib.metadata import version
from pathlib import Path


EXPORTS = ("graph.json", "graph.html", "GRAPH_REPORT.md")
KINDS = ("nodes", "links", "hyperedges")
FIXTURE = "graphify_validation_fixture.py"
MEGA = "firmware/arduino-mega/arduino-mega.ino"
ESP8266 = "firmware/esp8266/esp8266.ino"
SKETCHES = (MEGA, ESP8266)
ARDUINO_PROBE = "graphifyValidationArduinoProbe"
# These sketches declare free functions at column one. Match their current
# signature style, including multiline parameters, to inventory the source.
SKETCH_FUNCTION = re.compile(
    r"^[A-Za-z_][\w:<>&*]*(?:[ \t]+[\w:<>&*]+)*[ \t]+"
    r"(?P<name>[A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{", re.MULTILINE
)
SECTIONS = {"nodes": "Nós", "links": "Relações", "hyperedges": "Hiperarestas"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def tracked_blobs(root, revision):
    blobs = {}
    for entry in git(root, "ls-tree", "-rz", revision).split(b"\0"):
        if entry:
            metadata, path = entry.split(b"\t", 1)
            blobs[path.decode("utf-8")] = metadata.split()[2]
    return blobs


def prepare_baseline(clean, graph_commit, head, original, results):
    """Translate provenance only in the disposable checkout and record every exception."""
    old = tracked_blobs(clean, graph_commit)
    new = tracked_blobs(clean, head)
    plan = json.loads(Path(__file__).with_name("repository-paths.json").read_text(encoding="utf-8"))
    moved = {a: b for a, b in plan.items() if a in old and a not in new and b in new}
    translated = {moved.get(path, path): blob for path, blob in old.items()}
    changed = {p for p in translated.keys() | new.keys() if translated.get(p) != new.get(p)}
    if not moved:
        return original, changed

    from graphify.extract import extract

    graph, _ = read_graph(original)
    paths = {moved[n["source_file"]] for n in graph["nodes"]
             if n.get("_origin") == "ast" and n.get("source_file") in moved}
    # Learn the extractor's actual IDs. Keep this auxiliary cache outside the
    # checkout so the first graphify update still exercises a cold cache.
    with tempfile.TemporaryDirectory() as scratch:
        extracted = extract([clean / p for p in sorted(paths)], root=clean, cache_root=Path(scratch))
    by_symbol = defaultdict(list)
    for n in extracted["nodes"]:
        if n.get("source_file"):
            by_symbol[(Path(n["source_file"]).as_posix(), n["label"])].append(n)

    obsolete = {n["id"] for n in graph["nodes"] if n.get("source_file") == "README.md"
                and n["id"] in {"readme_hivemq_cloud", "readme_ponte_esp32"}}
    excluded = {"nodes": [], "links": [], "hyperedges": []}
    ids = {}
    unresolved = []
    for n in graph["nodes"]:
        old_path = n.get("source_file")
        if old_path not in moved or n.get("_origin") != "ast":
            continue
        dest = moved[old_path]
        label = Path(dest).name if n["label"] == Path(old_path).name else n["label"]
        matches = by_symbol[(dest, label)]
        if len(matches) > 1:
            matches = [m for m in matches if m.get("source_location") == n.get("source_location")]
        if len(matches) == 1:
            ids[n["id"]] = matches[0]["id"]
            n["label"] = label
        else:
            unresolved.append(n["id"])

    for kind in KINDS:
        kept = []
        for item in graph[kind]:
            if kind == "nodes":
                members = [item["id"]]
            elif kind == "links":
                members = [item["source"], item["target"]]
            else:
                members = item["nodes"]
            if obsolete.intersection(members):
                excluded[kind].append(item)
                continue
            if kind != "nodes" and is_semantic(kind, item):
                require(not set(unresolved).intersection(members),
                        f"Destino AST ambíguo ou ausente em relação semântica: {members}")
            if item.get("source_file") in moved:
                item["source_file"] = moved[item["source_file"]]
            if kind == "nodes":
                item["id"] = ids.get(item["id"], item["id"])
            elif kind == "links":
                item["source"], item["target"] = (ids.get(k, k) for k in members)
            else:
                item["nodes"] = [ids.get(k, k) for k in members]
            kept.append(item)
        graph[kind] = kept
    if "hyperedges" in graph.get("graph", {}):
        graph["graph"]["hyperedges"] = graph["hyperedges"]
    audit = {
        "renames": {a: {"destination": b, "same_git_blob": old[a] == new[b]} for a, b in moved.items()},
        "ast_id_map": ids, "unmatched_ast_nodes_for_reextraction": unresolved,
        "excluded_obsolete_readme_claims_and_incident_relations": excluded,
    }
    (results / "migration.json").write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")
    baseline = results / "baseline-migrated.json"
    baseline.write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
    read_graph(baseline)
    shutil.copyfile(baseline, clean / "graphify-out" / "graph.json")
    return baseline, changed


def read_graph(path):
    graph = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(graph, dict), f"{path}: raiz do JSON inválida")
    for flag in ("directed", "multigraph"):
        require(type(graph.get(flag)) is bool, f"{path}: campo {flag} inválido")

    indexed = {}
    for kind in KINDS:
        items = graph.get(kind)
        require(isinstance(items, list), f"{path}: {kind} deve ser uma lista")
        index = {}
        for item in items:
            require(isinstance(item, dict), f"{path}: item inválido em {kind}")
            fields = ("source", "target", "relation") if kind == "links" else ("id",)
            require(all(isinstance(item.get(f), str) and item[f] for f in fields),
                    f"{path}: identidade inválida em {kind}: {item}")
            item = item.copy()
            if kind == "links":
                if not graph["directed"]:
                    item["source"], item["target"] = sorted((item["source"], item["target"]))
                key = (item["source"], item["target"], item.get("key")) if graph["multigraph"] else (
                    item["source"], item["target"])
            else:
                key = item["id"]
            if kind == "hyperedges":
                members = item.get("nodes")
                require(isinstance(members, list) and len(members) >= 2
                        and all(isinstance(n, str) and n for n in members)
                        and len(set(members)) == len(members),
                        f"{path}: membros inválidos na hiperaresta {key}")
                item["nodes"] = sorted(members)
            require(key not in index, f"{path}: identidade duplicada em {kind}: {key}")
            index[key] = item
        indexed[kind] = index
    return graph, indexed


def integrity_issues(indexed):
    nodes = indexed["nodes"]
    issues = set()
    for edge in indexed["links"].values():
        source, target = edge["source"], edge["target"]
        if source not in nodes or target not in nodes:
            issues.add(f"Relação sem nó de origem ou destino: {source} → {target}")
        if source == target:
            issues.add(f"Relação de um nó consigo mesmo: {source}")
    for group in indexed["hyperedges"].values():
        for member in set(group["nodes"]) - nodes.keys():
            issues.add(f"Hiperaresta {group['id']} sem o membro {member}")
    return issues


def delta(before, after):
    return {
        "added": [after[key] for key in sorted(after.keys() - before.keys())],
        "removed": [before[key] for key in sorted(before.keys() - after.keys())],
        "modified": [
            {"before": before[key], "after": after[key]}
            for key in sorted(before.keys() & after.keys()) if before[key] != after[key]
        ],
    }


def is_semantic(kind, item):
    # The official graph has provenance on extracted items and untagged
    # structural stubs for external libraries.
    return kind == "hyperedges" or item.get("_origin") == "semantic"


def semantic_content(item):
    # Clustering and layout may change independently of extracted information.
    return {key: value for key, value in item.items()
            if key not in {"community", "community_name", "x", "y", "_origin"}}


def compare(before_path, after_path, changed_sources, output, summary, failures):
    before_graph, before = read_graph(before_path)
    after_graph, after = read_graph(after_path)
    for flag in ("directed", "multigraph"):
        if before_graph[flag] != after_graph[flag]:
            failures.append(f"O tipo do grafo mudou ({flag}).")

    comparison = {}
    summary.extend([
        "", "| Elementos | Antes | Depois | Adicionados | Removidos | Modificados |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for kind in KINDS:
        original, updated = before[kind], after[kind]
        changes = delta(original, updated)
        summary.append(
            f"| {SECTIONS[kind]} | {len(original)} | {len(updated)} | "
            f"{len(changes['added'])} | {len(changes['removed'])} | {len(changes['modified'])} |"
        )
        semantic = {key: item for key, item in original.items() if is_semantic(kind, item)}
        preserved, review, losses = [], [], []
        for key, item in semantic.items():
            replacement = updated.get(key)
            same = (replacement is not None and is_semantic(kind, replacement)
                    and semantic_content(item) == semantic_content(replacement))
            if item.get("source_file") in changed_sources:
                review.append({"before": item, "after": replacement, "preserved": same})
            elif same:
                preserved.append(key)
            else:
                losses.append({"before": item, "after": replacement})
        comparison[kind] = {
            "before_count": len(original),
            "after_count": len(updated),
            **changes,
            "semantic_preserved_from_unchanged_sources": preserved,
            "semantic_review_for_changed_sources": review,
            "semantic_losses_from_unchanged_sources": losses,
        }
        if losses:
            failures.append(f"{SECTIONS[kind]}: {len(losses)} perdas ou alterações semânticas de fontes intactas.")
        if any(not item["preserved"] for item in review):
            failures.append(f"{SECTIONS[kind]}: divergências semânticas em fontes alteradas exigem revisão.")
    baseline = integrity_issues(before)
    current = integrity_issues(after)
    comparison["integrity"] = {
        "original": sorted(baseline), "updated": sorted(current), "introduced": sorted(current - baseline),
    }
    structural_sources = [
        {node["source_file"] for node in graph["nodes"].values()
         if node.get("_origin") == "ast" and node.get("source_file")}
        for graph in (before, after)
    ]
    missing_coverage = sorted(structural_sources[0] - structural_sources[1] - changed_sources)
    comparison["unchanged_sources_without_structural_nodes_after_update"] = missing_coverage
    comparison["changed_sources_since_graph"] = sorted(changed_sources)
    output.write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8")

    summary.append("")
    for kind in KINDS:
        item = comparison[kind]
        summary.append(
            f"- {SECTIONS[kind]} (semântica): "
            f"{len(item['semantic_preserved_from_unchanged_sources'])} preservados de fontes intactas, "
            f"{len(item['semantic_losses_from_unchanged_sources'])} divergentes de fontes intactas e "
            f"{len(item['semantic_review_for_changed_sources'])} ligados a fontes alteradas (revisão de validade)."
        )
    summary.append(f"- Inconsistências de integridade: {len(baseline)} antes, {len(current)} depois.")
    if current - baseline:
        failures.append(f"{len(current - baseline)} novas inconsistências no grafo.")
    if missing_coverage:
        failures.append("Fontes intactas perderam todos os nós estruturais: " + ", ".join(missing_coverage))
    return after, after_graph["directed"]


def copy_exports(source, destination):
    destination.mkdir(parents=True, exist_ok=True)
    for name in EXPORTS:
        if (source / name).is_file():
            shutil.copy2(source / name, destination / name)


def local_state(root):
    out = root / "graphify-out"
    cache_files = sum(path.is_file() for path in (out / "cache").rglob("*"))
    manifests = sorted(path.name for path in out.iterdir() if "manifest" in path.name)
    return f"{cache_files} arquivos de cache, manifestos: {', '.join(manifests) or 'ausentes'}"


def add_arduino_probes(root, baseline):
    _, graph = read_graph(baseline)
    require(not any(node["label"] == f"{ARDUINO_PROBE}()" for node in graph["nodes"].values()),
            "A função de controle Arduino já aparece no grafo anterior.")
    for sketch in SKETCHES:
        path = root / sketch
        require(ARDUINO_PROBE not in path.read_text(encoding="utf-8-sig"),
                f"A função de controle já existe em {sketch}.")
        with path.open("ab") as stream:
            stream.write(f"\nvoid {ARDUINO_PROBE}() {{}}\n".encode("ascii"))


def validate_arduino(graph, root, output, controlled, directed, summary, failures):
    report = {}
    symbols = {}
    for sketch in SKETCHES:
        source = (root / sketch).read_text(encoding="utf-8-sig")
        definitions = {match["name"]: source.count("\n", 0, match.start()) + 1
                       for match in SKETCH_FUNCTION.finditer(source)}
        expected = definitions.keys()
        require({"setup", "loop"} <= expected, f"Inventário de funções incompleto em {sketch}.")
        ast_nodes = [node for node in graph["nodes"].values()
                     if node.get("_origin") == "ast" and node.get("source_file") == sketch]
        functions = {}
        for node in ast_nodes:
            if node["label"].endswith("()"):
                functions.setdefault(node["label"][:-2], []).append(node["id"])
        symbols[sketch] = functions
        missing = sorted(expected - functions.keys())
        duplicates = sorted(name for name in expected if len(functions.get(name, [])) > 1)
        alias = str(Path(sketch).with_suffix(".cpp").as_posix())
        alias_nodes = sorted(node["id"] for node in graph["nodes"].values()
                             if node.get("source_file") == alias)
        alias_links = [edge for edge in graph["links"].values() if edge.get("source_file") == alias]
        mislocated = sorted(
            name for name in ("setup", "loop", ARDUINO_PROBE) if name in expected and name in functions
            and any(graph["nodes"][node_id].get("source_location") != f"L{definitions[name]}"
                    for node_id in functions[name])
        )
        probe_ids = functions.get(ARDUINO_PROBE, [])
        report[sketch] = {
            "ast_nodes_with_original_path": len(ast_nodes),
            "expected_functions": sorted(expected),
            "detected_functions": functions,
            "missing_functions": missing,
            "duplicate_functions": duplicates,
            "mislocated_entry_points_or_probes": mislocated,
            "cpp_alias_nodes": alias_nodes,
            "cpp_alias_links": alias_links,
            "new_probe_nodes": probe_ids if controlled else [],
        }
        summary.append(f"- `{sketch}`: {len(expected) - len(missing)}/{len(expected)} funções esperadas "
                       f"com o caminho original. Ausentes: {', '.join(missing) or 'nenhuma'}.")
        if missing or duplicates or mislocated or alias_nodes or alias_links:
            failures.append(f"Inventário ou proveniência inválida em {sketch}. Consulte firmware.json.")
        if controlled:
            summary.append(f"- `{sketch}`: {len(probe_ids)} nó estrutural da função de controle nova.")
            if len(probe_ids) != 1:
                failures.append(f"Sem evidência de reprocessamento incremental de {sketch}.")

    for sketch, callee, callee_path in (
        (ESP8266, "lerDadosDoMega", ESP8266),
        (MEGA, "atualizarControle", "firmware/arduino-mega/Controle_SB.cpp"),
    ):
        callers = set(symbols[sketch].get("loop", []))
        targets = {node["id"] for node in graph["nodes"].values()
                   if node.get("_origin") == "ast" and node.get("source_file") == callee_path
                   and node["label"] == f"{callee}()"}
        matches = [
            edge for edge in graph["links"].values()
            if edge["relation"] == "calls" and edge.get("_origin") == "ast"
            and edge.get("source_file") == sketch
            and ((edge["source"] in callers and edge["target"] in targets)
                 or (not directed and edge["target"] in callers and edge["source"] in targets))
        ]
        # Only report the known cross-file resolution limitation if the real
        # definition and the literal call inside loop() are both confirmed.
        mega_call = sketch == MEGA and re.search(
            r"^void\s+loop\s*\(\s*\)\s*\{[^{}]*\batualizarControle\s*\(",
            (root / MEGA).read_text(encoding="utf-8-sig"), re.MULTILINE,
        )
        status = "detected"
        if not matches:
            if mega_call and len(callers) == 1 and len(targets) == 1:
                status = "cross_file_resolution_limit"
                summary.append("- Limitação no Mega: a chamada existe em `loop()` e o destino em "
                               "`Controle_SB.cpp`, mas o Graphify não gerou a relação entre arquivos.")
            else:
                status = "missing"
                failures.append(f"Relação estrutural ausente em {sketch}: loop() → {callee}().")
        else:
            summary.append(f"- Relação estrutural confirmada: `{sketch}`, loop() → {callee}().")
        report[sketch]["call"] = {"status": status, "target_file": callee_path, "edges": matches}
    (output / "firmware.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def run_graphify(args, cwd, env, log, timeout):
    command = [sys.executable, "-m", "graphify", *args] if os.name == "nt" else ["graphify", *args]
    started = time.monotonic()
    try:
        result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=timeout)
        returncode = str(result.returncode)
        stdout, stderr = result.stdout, result.stderr
    except subprocess.TimeoutExpired as error:
        returncode = f"indisponível (tempo limite de {timeout} s)"
        stdout, stderr = error.stdout or b"", error.stderr or b""
        result = None
    except OSError as error:
        log.write_text(f"Comando: {' '.join(command)}\nCódigo de saída: indisponível\n"
                       f"--- stdout ---\n\n--- stderr ---\n{error}\n", encoding="utf-8")
        raise

    report = (
        f"Comando: {' '.join(command)}\nCódigo de saída: {returncode}\n"
        f"Tempo: {time.monotonic() - started:.2f} s\n"
        f"--- stdout ---\n{stdout.decode('utf-8', errors='replace')}\n"
        f"--- stderr ---\n{stderr.decode('utf-8', errors='replace')}\n"
    )
    log.write_text(report, encoding="utf-8")
    print(report, flush=True)
    if result is None:
        raise RuntimeError(f"{' '.join(command)} excedeu {timeout} segundos. Consulte {log.name}.")
    return result


def run_update(root, artifacts, env, summary):
    artifacts.mkdir(parents=True, exist_ok=True)
    summary.append(f"- Estado inicial: {local_state(root)}.")
    graph_path = root / "graphify-out" / "graph.json"
    original_mtime = graph_path.stat().st_mtime_ns
    started = time.monotonic()
    try:
        result = run_graphify(["update", "."], root, env, artifacts / "update.log", timeout=300)
        summary.append(f"- Código de saída: {result.returncode}.")
        require(result.returncode == 0, "graphify update . falhou. Consulte update.log.")
        require(not any(message in stream.lower() for stream in (result.stdout, result.stderr) for message in (
            b"refused to shrink", b"refusing to overwrite", b"graph was not updated",
        )), "O log indica que a atualização foi recusada.")
        require(graph_path.stat().st_mtime_ns != original_mtime, "O Graphify não regravou graph.json.")
    finally:
        copy_exports(root / "graphify-out", artifacts)
        summary.append(f"- Tempo do comando: {time.monotonic() - started:.2f} s.")
    summary.append(f"- Estado após atualização: {local_state(root)}.")


def validate(repository, results, temp, summary, failures):
    original = results / "original"
    copy_exports(repository / "graphify-out", original)
    for name in EXPORTS:
        require((original / name).is_file(), f"Artefato oficial ausente: {name}")
    base_graph, _ = read_graph(original / "graph.json")
    clean = temp / "clean"
    subprocess.run(["git", "clone", "--quiet", "--local", "--no-hardlinks", "--no-checkout",
                    str(repository), str(clean)], check=True)
    head = git(repository, "rev-parse", "HEAD").decode().strip()
    git(clean, "checkout", "--quiet", "--detach", head)
    snapshot = head
    if "--working-tree" in sys.argv[2:]:
        require(not results.is_relative_to(repository), "Guarde os resultados fora do repositório.")
        paths = git(repository, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        for raw in paths.split(b"\0"):
            if not raw:
                continue
            rel = raw.decode("utf-8")
            source, dest = repository / rel, clean / rel
            if source.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, dest)
            elif not source.exists():
                dest.unlink(missing_ok=True)
        git(clean, "add", "-A")
        snapshot = git(clean, "write-tree").decode().strip()
        summary.append(f"- Snapshot local sem commit (árvore Git): `{snapshot}`.")
    mapping = (clean / ".graphifyrc").read_text(encoding="utf-8-sig")
    require(re.search(r"^\s*language\.ino\s*=\s*\.cpp\s*$", mapping, re.MULTILINE),
            "O checkout de teste não contém language.ino=.cpp no .graphifyrc.")
    graph_commit = git(clean, "rev-parse", "--verify", f"{base_graph['built_at_commit']}^{{commit}}").decode().strip()
    clean_baseline, changed = prepare_baseline(clean, graph_commit, snapshot, original / "graph.json", results)

    home = temp / "home"
    home.mkdir()
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
           "GIT_CONFIG_NOSYSTEM": "1", "PYTHONNOUSERSITE": "1", "PYTHONIOENCODING": "utf-8"}
    if os.name == "nt":
        env.update(SYSTEMROOT=os.environ["SYSTEMROOT"], USERPROFILE=str(home), TEMP=str(temp), TMP=str(temp))
    cli_version = version("graphifyy")
    summary.append(f"- Versão instalada de `graphifyy`: `{cli_version}`.")
    require(cli_version == "0.9.126", f"Versão inesperada: {cli_version}")
    summary.extend([
        f"- Revisão original do grafo: `{graph_commit}`.",
        f"- Revisão em teste: `{head}`.",
        "- Graphify executado com rede isolada, diretório pessoal vazio e ambiente sem credenciais de API.",
        "- O cenário limpo parte apenas dos arquivos versionados. O cenário controlado reutiliza "
        "o estado da primeira execução; os tempos incluem cargas diferentes e não isolam o efeito do cache.",
    ])
    help_result = run_graphify(["--help"], temp, env, results / "update-help.log", timeout=30)
    require(help_result.returncode == 0, "graphify --help falhou. Consulte update-help.log.")
    command_entry = rb"^[ \t]*update[ \t]+(?:<path>|\[path\])(?=[ \t\r\n]|$)"
    require(any(re.search(command_entry, stream, re.MULTILINE)
                for stream in (help_result.stdout, help_result.stderr)),
            "O comando update não aparece na lista de comandos. Consulte update-help.log.")

    for scenario in ("clean", "controlled"):
        summary.extend(["", f"## Cenário {scenario}"])
        output = results / scenario
        try:
            if scenario == "controlled":
                require((results / "clean" / "comparison.json").is_file(),
                        "O cenário limpo não gerou uma base validável.")
                worktree = clean
                fixture = worktree / FIXTURE
                with fixture.open("x", encoding="utf-8") as stream:
                    stream.write("def graphify_validation_target():\n    return 42\n\n"
                                 "def graphify_validation_caller():\n    return graphify_validation_target()\n")
                baseline = results / "clean" / "graph.json"
                add_arduino_probes(worktree, baseline)
                # The probes append independent functions, so existing semantic
                # entries must remain intact even in the two modified copies.
                sources = set()
            else:
                worktree, baseline, sources = clean, clean_baseline, changed
            # Remove derived presentation files in the copy so artifacts are fresh
            # if this version of Graphify emits them.
            for name in EXPORTS[1:]:
                (worktree / "graphify-out" / name).unlink(missing_ok=True)
            run_update(worktree, output, env, summary)
            graph, directed = compare(baseline, output / "graph.json", sources,
                                      output / "comparison.json", summary, failures)
            missing_sources = sorted({item["source_file"] for items in graph.values() for item in items.values()
                                      if item.get("source_file") and not (worktree / item["source_file"]).is_file()})
            ast_sources = {node.get("source_file") for node in graph["nodes"].values() if node.get("_origin") == "ast"}
            coverage = {p.relative_to(worktree).as_posix(): p.relative_to(worktree).as_posix() in ast_sources
                        for p in sorted((worktree / "firmware").rglob("*")) if p.suffix in {".h", ".cpp"}}
            (output / "sources.json").write_text(json.dumps({"missing": missing_sources, "firmware": coverage},
                                                            indent=2, ensure_ascii=False), encoding="utf-8")
            if missing_sources or not all(coverage.values()):
                failures.append(f"{scenario}: referências de origem ou cobertura .h/.cpp incompletas. Consulte sources.json.")
            summary.append(f"- Diff detalhado: `{scenario}/comparison.json`.")
            summary.append("- Exportações produzidas: " + ", ".join(
                name for name in EXPORTS if (output / name).is_file()) + ".")
            validate_arduino(graph, worktree, output, scenario == "controlled",
                             directed, summary, failures)
            require((output / "GRAPH_REPORT.md").is_file(), "O Graphify não gerou GRAPH_REPORT.md.")
            if scenario == "controlled":
                symbols = {
                    node["label"].removesuffix("()"): node["id"] for node in graph["nodes"].values()
                    if node.get("source_file") == FIXTURE
                }
                names = ("graphify_validation_caller", "graphify_validation_target")
                require(all(name in symbols for name in names), "O fixture não apareceu no grafo atualizado.")
                caller, target = (symbols[name] for name in names)
                require(any(edge["relation"] == "calls" and {edge["source"], edge["target"]} == {caller, target}
                            for edge in graph["links"].values()), "A chamada do fixture não apareceu no grafo.")
                summary.append("- O fixture gerou os dois símbolos e a relação de chamada esperada.")
        except (OSError, RuntimeError, ValueError, KeyError) as error:
            failures.append(f"{scenario}: {error}")


def main():
    results = Path(sys.argv[1]).resolve()
    results.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    summary = ["# Validação do Graphify", ""]
    failures = []
    try:
        with tempfile.TemporaryDirectory(prefix="smartbird-graphify-") as directory:
            validate(Path.cwd(), results, Path(directory), summary, failures)
    except Exception as error:
        failures.append(f"{type(error).__name__}: {error}")
    finally:
        summary.extend(["", f"Tempo total da validação: {time.monotonic() - started:.2f} s.", ""])
        if failures:
            summary.extend(["## Falhas", "", *(f"- {failure}" for failure in failures)])
        else:
            summary.append("Validação concluída. Revise a semântica associada a fontes alteradas antes de publicar.")
        report = "\n".join(summary) + "\n"
        (results / "comparison.md").write_text(report, encoding="utf-8")
        print(report, flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
