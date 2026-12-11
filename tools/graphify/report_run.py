"""Render runner diagnostics as a concise GitHub Actions job summary."""

import argparse
import json
import sys
from collections import defaultdict
from html import escape
from pathlib import Path

from compose_graphify import find_privacy_issues


PUBLICATION_STATES = {
    "eligible": "Aguardando publicação direta.",
    "bundle": "Pacote disponível para revisão.",
    "blocked": "Publicação recusada. Consulte os diagnósticos.",
    "current": "Grafo já atualizado. Nenhum pacote novo a publicar.",
    "missing": "Publicação indisponível. Consulte o primeiro passo com falha.",
}
RESULT_LIMIT = 40


def code(value):
    value = str(value)
    if any(find_privacy_issues(value)):
        return "[metadado omitido]"
    return f"<code>{escape(' '.join(value.split())[:300])}</code>"


def location(reference):
    if not reference or not reference.get("path"):
        return "—"
    path = reference["path"]
    if reference.get("lines"):
        path += f":{reference['lines'][0]}"
    if reference.get("revision"):
        path += " @ " + reference["revision"][:12]
    return code(path)


def format_issue(issue):
    item = issue.get("item")
    if issue.get("code") == "dangling_relation" and isinstance(item, (list, tuple)) and len(item) == 3:
        fields = [code(f"{key}={value}") for key, value in zip(("source", "relation", "target"), item)]
    elif isinstance(item, dict):
        keys = ("id", "record", "section", "source", "target", "relation", "source_file", "source_location",
                "path", "line", "endpoint", "edge", "reference", "operation", "reason", "status")
        fields = [code(f"{key}={item[key]}") for key in keys if isinstance(item.get(key), (str, int))]
    elif issue.get("code") in {"pipeline_failed", "export_validation_failed", "native_extraction_failed"}:
        fields = []  # Process messages can include local paths or fragments of input.
    else:
        fields = [code(item)] if isinstance(item, (str, int)) else []
    fields.extend(f"Endpoint ausente {code(endpoint)}" for endpoint in issue.get("missing_endpoints", []))
    fields.extend(map(code, issue.get("locations", [])))
    return "- " + " · ".join([code(issue.get("code", "desconhecido")), *fields])


def validation_summary(validation, review, revision, mode, state):
    generated = {"passed": "aprovada", "failed": "bloqueada"}.get(validation.get("status"), "sem relatório")
    if state == "current":
        generated = "dispensada após verificação do pacote publicado"
    lines = ["## Graphify — Resultado da execução", "",
             f"- Revisão processada {code(validation.get('revision', revision))}",
             f"- Validação estrutural {generated}",
             f"- Modo configurado {code(mode or 'desabilitado')}",
             f"- {PUBLICATION_STATES[state]}"]
    if full := validation.get("metrics", {}).get("full"):
        lines.append(f"- Grafo com {full['nodes']} nós, {full['links']} relações e {full['hyperedges']} hiperarestas")

    errors = validation.get("errors", [])
    warnings = validation.get("warnings", [])
    pending = validation.get("semantic_pending", [])
    if validation:
        lines.extend([f"- Erros bloqueantes **{len(errors)}**", f"- Pendências semânticas **{len(pending)}**",
                      f"- Avisos **{len(warnings)}**"])
    if "structural_review_count" in validation:
        lines.append(f"- Ocorrências estruturais em revisão **{validation['structural_review_count']}**")
    for label, issues in (("Erros bloqueantes", errors), ("Avisos", warnings)):
        if issues:
            lines.extend(["", f"### {label}", "", *map(format_issue, issues[:RESULT_LIMIT])])
            if len(issues) > RESULT_LIMIT:
                lines.append("- Demais itens em `validation.json`.")

    if pending:
        lines.extend(["", "### Pendências semânticas", ""])
        dependents = defaultdict(list)
        for record in pending:
            for endpoint in record.get("endpoints", {}):
                dependents[endpoint].append(record["id"])
        for record in pending[:RESULT_LIMIT]:
            identifier = record["id"]
            lines.append(f"- {code(identifier)} · {code(record['reason'])}")
            evidence_ids = dict.fromkeys(item for group in record.get("support", []) for item in group)
            evidence = review.get("evidence", {})
            for key in evidence_ids:
                proof = evidence.get(key, {})
                if proof.get("status") in {"preserved", "reference_updated"}:
                    continue
                if proof:
                    lines.append(f"  - {code(proof.get('reason', key))} · {location(proof.get('before'))}"
                                 f" → {location(proof.get('after'))}")
            for endpoint, status in record.get("endpoints", {}).items():
                outcome = review.get("structural_endpoints", {}).get(endpoint)
                if outcome and status not in {"preserved", "reference_updated"}:
                    proof = outcome.get("source", {})
                    lines.append(f"  - {code(endpoint)} · {code(outcome['reason'])} · {location(proof.get('before'))}"
                                 f" → {location(proof.get('after'))}")
            if dependents[identifier]:
                lines.append("  - Dependentes " + ", ".join(map(code, dependents[identifier])))
        if len(pending) > RESULT_LIMIT:
            lines.append("- Demais itens em `semantic-review.json`.")
    return "\n".join(lines) + "\n"


def read_diagnostics(path):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--mode", default="")
    parser.add_argument("--state", choices=PUBLICATION_STATES, required=True)
    args = parser.parse_args()
    summary = validation_summary(read_diagnostics(args.candidate / "validation.json"),
                                 read_diagnostics(args.candidate / "semantic-review.json"),
                                 args.revision, args.mode, args.state)
    sys.stdout.buffer.write(summary.encode("utf-8"))


if __name__ == "__main__":
    main()
