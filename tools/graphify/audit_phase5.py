"""Classify Phase 4 review records against verifiable candidate evidence."""

import argparse
import json
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from candidate_graphify import read_json
from compose_graphify import edge_key, projection
from export_candidate import historical_comparison
from update_graphify import git, write_json


def audit(repository, prior, current):
    graph = read_json(prior / "graph.json")
    updated = read_json(current / "graph.json")
    old_report = read_json(prior / "historical-comparison.json")
    review = read_json(prior / "semantic-review.json")
    historical = json.loads(git(repository, "cat-file", "blob", "373b85c:graphify-out/graph.json"))
    remapped = historical_comparison(graph, historical, review, {"suppressed": [], "warnings": []})
    aliases = {tuple(item["identity"]): item for item in remapped["identity_aliases"]}
    alternatives = {tuple(item["identity"]): item for item in remapped["alternate_representations"]}
    review_items = read_json(prior / "structural-review.json")
    pending_sites = {(item["evidence"]["path"], item["evidence"]["start"][0]) for item in review_items}
    missing = []
    for item in old_report["historical_link_gaps"]:
        identity = tuple(item["identity"])
        path = item["source_file"]
        site = item["source_location"]
        relation = identity[1]
        if identity in aliases:
            category, reason = "legitimate_identity_difference", aliases[identity]["proof"]
        elif identity in alternatives:
            category, reason = "equivalent_alternate_representation", alternatives[identity]["proof"]
        elif relation == "dispatches":
            category, reason = "additional_enrichment", "Vínculo entre despacho de código e comando de protocolo."
        elif relation in {"defines", "uses_pin"}:
            category, reason = "additional_enrichment", "O uso do pino depende do contrato explícito da biblioteca."
        elif site and (path, int(site.split("-")[0][1:])) in pending_sites:
            category, reason = "ambiguous", "Há ocorrência atual sem prova inequívoca do receptor ou destino."
        elif relation == "references":
            category, reason = "known_extractor_limit", "A qualificação do tipo externo permanece incompleta."
        else:
            category, reason = "ambiguous", "Sem equivalência dirigida inequívoca na evidência disponível."
        missing.append({**item, "classification": category, "diagnostic_reason": reason,
                        "priority": "domain" if path.startswith(("firmware/", "apps/", "docs/")) else "infrastructure"})

    @lru_cache(maxsize=None)
    def rows(blob):
        return git(repository, "cat-file", "blob", blob).split(b"\n")

    by_label = defaultdict(set)
    for node in graph["nodes"]:
        if node.get("source_file", "").startswith("firmware/"):
            by_label[node["label"].removesuffix("()")].add(node["id"])
    local_receivers = set()
    # Use only syntactically extracted identifiers in tracked firmware as candidates.
    from enrich_graphify import walk, text
    from enrich_cpp import unwrap
    from tree_sitter import Language, Parser
    import tree_sitter_cpp
    parser = Parser(Language(tree_sitter_cpp.language()))
    blobs = git(repository, "ls-tree", "-r", "-z", graph["built_at_commit"], "--", "firmware")
    for entry in blobs.split(b"\0"):
        if not entry:
            continue
        metadata, path = entry.split(b"\t", 1)
        if not path.endswith((b".h", b".cpp", b".ino")):
            continue
        root = parser.parse(git(repository, "cat-file", "blob", metadata.split()[2].decode())).root_node
        for node in walk(root):
            if node.type in {"declaration", "field_declaration", "parameter_declaration"}:
                for field in node.children_by_field_name("declarator"):
                    name = unwrap(field, {"identifier", "field_identifier"})
                    if name is not None:
                        local_receivers.add(text(name))
    pending = []
    for issue in review_items:
        evidence = issue["evidence"]
        first, col = evidence["start"]
        last, stop = evidence["end"]
        raw = rows(evidence["blob"])[first - 1:last]
        raw[-1] = raw[-1][:stop - 1]
        raw[0] = raw[0][col - 1:]
        excerpt = b"\n".join(raw).decode("utf-8")
        if issue["rule"] == "cpp.call":
            name = excerpt.split("(", 1)[0].strip().removeprefix("this->")
            if len(by_label[name]) == 1:
                category, reason = "additional_enrichment", "Símbolo candidato no corpus; falta prova de visibilidade ou assinatura."
            elif len(by_label[name]) > 1:
                category, reason = "ambiguous", "Mais de uma entidade tem o mesmo rótulo."
            else:
                category, reason = "known_extractor_limit", "Construtor, API externa ou destino fora da cobertura estática."
        elif issue["rule"] == "cpp.receiver":
            receiver = excerpt.rsplit(".", 1)[0].rsplit("->", 1)[0]
            if receiver in local_receivers:
                category, reason = "additional_enrichment", "Há declaração candidata no firmware sem prova do tipo no ponto de uso."
            elif receiver.isidentifier():
                category, reason = "known_extractor_limit", "Receptor sem declaração local verificável, comum em APIs do SDK."
            else:
                category, reason = "ambiguous", "Receptor depende do resultado de expressão ou indexação."
        elif excerpt.startswith("diagnostics."):
            category, reason = "additional_enrichment", "Objeto local recebe métodos por atribuições em tempo de execução."
        else:
            category, reason = "ambiguous", "Receptor ou propriedade dinâmica exige prova adicional."
        pending.append({**issue, "classification": category, "diagnostic_reason": reason})

    before, after = projection(graph), projection(updated)
    def structure(value):
        return ({n["id"] for n in value["nodes"]}, {edge_key(e) for e in value["links"]},
                {(h["id"], tuple(h["nodes"])) for h in value["hyperedges"]})
    pairs = list(zip(structure(before), structure(after)))
    return {"phase4_revision": graph["built_at_commit"], "head_revision": updated["built_at_commit"],
            "historical_missing": missing, "review_occurrences": pending,
            "historical_missing_counts": dict(Counter(r["classification"] for r in missing)),
            "review_counts": dict(Counter(r["classification"] for r in pending)),
            "obsolete_proven": [],
            "domain_removed_since_phase4": [sorted(a - b) for a, b in pairs],
            "domain_added_since_phase4": [sorted(b - a) for a, b in pairs]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[2]
    target = args.output.resolve()
    if target.is_relative_to(repository) or target.exists():
        parser.error("Use um arquivo de saída novo, fora do checkout.")
    write_json(target, audit(repository, args.prior, args.current))


if __name__ == "__main__":
    main()
