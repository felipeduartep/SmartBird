"""Export and verify a candidate without changing its canonical relations."""

import base64
import json
import struct
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import PurePosixPath

from compose_graphify import edge_key, projection
from semantic_store import location
from update_graphify import write_json


def metrics(graph):
    domain = projection(graph)
    infrastructure = projection(graph, {"infrastructure", "tests"})
    return {
        "full": {name: len(graph[name]) for name in ("nodes", "links", "hyperedges")},
        "domain_induced": {name: len(domain[name]) for name in ("nodes", "links", "hyperedges")},
        "infrastructure_induced": {name: len(infrastructure[name]) for name in ("nodes", "links", "hyperedges")},
        "nodes_by_scope": dict(Counter(n["scope"] for n in graph["nodes"])),
        "parallel_pairs": sum(count > 1 for count in Counter((e["source"], e["target"]) for e in graph["links"]).values()),
        "self_loops": sum(e["source"] == e["target"] for e in graph["links"]),
    }


def historical_comparison(graph, official, review, validation, prior_ids=None):
    current = {n["id"]: n for n in graph["nodes"]}
    lookup = defaultdict(list)
    file_ids = defaultdict(list)
    for node in current.values():
        lookup[node.get("source_file"), node.get("source_location"), node["label"]].append(node["id"])
        path = node.get("source_file")
        if path and (node.get("entity_kind") == "file" or node["label"] == PurePosixPath(path).name):
            file_ids[path].append(node["id"])
    mapped = {}
    confirmed = set(review["confirmed_ids"])
    for node in official["nodes"]:
        id_ = node["id"]
        candidate = current.get(id_)
        if candidate and (
            candidate["label"] == node["label"]
            or node.get("qualified_name") and candidate.get("qualified_name") == node["qualified_name"]
            or id_ in confirmed and any(
                p["layer"] == "C" and p.get("record") == id_ for p in candidate.get("provenance", [])
            )
        ):
            mapped[id_] = id_
            continue
        resolved = review["structural_endpoints"].get(id_, {})
        path = node.get("source_file")
        span = node.get("source_location")
        if path and node.get("entity_kind") == "repository_file":
            candidates = file_ids[path]
        else:
            candidates = lookup[path, span, node["label"]] if path and span else []
        if resolved.get("after") and resolved["after"]["id"] in current:
            mapped[id_] = resolved["after"]["id"]
        elif len(candidates) == 1:
            mapped[id_] = candidates[0]
    links = {edge_key(e): e for e in graph["links"]}
    historical_nodes = {n["id"]: n for n in official["nodes"]}
    sites = defaultdict(set)
    for k, edge in links.items():
        for proof in edge["evidence"]:
            if proof["path"] == edge.get("source_file") and "start" in proof:
                sites[proof["path"], proof["start"][0], edge["relation"]].add(k)

    def same_endpoint(old, new):
        previous = historical_nodes[old]
        return mapped.get(old) == new or (
            previous.get("entity_kind") in {"external_type", "external_dependency", "external_method"}
            and current[new].get("scope") == "external" and previous["label"] == current[new]["label"])

    matches = set()
    gaps = []
    aliases = []
    alternatives = []
    for edge in official["links"]:
        key = edge_key(edge)
        equivalent = mapped.get(key[0]), key[1], mapped.get(key[2])
        if equivalent in links:
            matches.add(equivalent)
            if key != equivalent:
                aliases.append({"identity": key, "candidate": equivalent, "proof": "endpoint_identity"})
            continue
        pos = location(edge.get("source_location"))
        path = edge.get("source_file")
        row = pos[0] if pos else None
        candidates = sites[path, row, key[1]]
        anchored = [k for k in candidates if same_endpoint(key[0], k[0]) and same_endpoint(key[2], k[2])]
        if len(anchored) == 1:
            matches.add(anchored[0])
            aliases.append({"identity": key, "candidate": anchored[0], "proof": "same_site_and_endpoint"})
            continue
        alternate = []
        if key[1] == "calls_into":
            alternate.extend(k for k in sites[path, row, "calls"]
                             if same_endpoint(key[0], k[0]) and same_endpoint(key[2], k[2]))
        elif key[1] == "calls":
            owner = historical_nodes[key[0]].get("qualified_name")
            if owner:
                alternate.extend(k for k in candidates if current[k[0]].get("entity_kind") == "js_callback"
                                 and current[k[0]].get("qualified_name", "").startswith(owner + "/callback:")
                                 and same_endpoint(key[2], k[2]))
        if len(alternate) == 1:
            matches.add(alternate[0])
            alternatives.append({"identity": key, "candidate": alternate[0],
                                 "proof": "same_site_alternate_representation"})
            continue
        gaps.append({"identity": key, "source_file": path,
                     "source_location": edge.get("source_location"),
                     "reason": "ambiguous_canonical_match" if len(anchored) > 1 or len(alternate) > 1
                     else "no_verified_canonical_match"})
    return {
        "historical": {name: len(official[name]) for name in ("nodes", "links", "hyperedges")},
        "historical_nodes_mapped": len(mapped), "historical_links_matched": len(matches),
        "identity_aliases": aliases, "alternate_representations": alternatives,
        "historical_link_gaps": gaps, "candidate_links_without_historical_match": sorted(links.keys() - matches),
        "candidate_nodes_without_historical_match": sorted(current.keys() - set(mapped.values())),
        "preserved_semantic": sorted(key for key, rec in review["records"].items() if rec["status"] == "preserved"),
        "recovered_semantic": sorted(key for key, rec in review["records"].items() if rec.get("before")
                                     in {"unresolved", "review_required"} and key in review["confirmed_ids"]),
        "updated_semantic": sorted(key for key, rec in review["records"].items()
                                    if rec["status"] == "reference_updated"),
        "new_semantic": sorted(confirmed - prior_ids) if prior_ids is not None else [],
        "confirmed_semantic": len(confirmed),
        "pending_semantic": {key: rec["status"] for key, rec in review["records"].items()
                             if rec["status"] in {"review_required", "unresolved"}},
        "invalidated_semantic": {key: {"reason": rec.get("reason"),
                                       "successor": rec.get("retirement", {}).get("successor")}
                                 for key, rec in review["records"].items() if rec["status"] == "invalidated"},
        "corrected_native_occurrences": validation["suppressed"],
        "justified_removals": [w for w in validation["warnings"] if w["code"] == "justified_semantic_removal"],
        "historical_hyperedges": [{"id": he["id"], "label": he["label"],
                                   "status": review["records"].get(he["id"], {}).get("status", "missing"),
                                   "included": any(candidate["id"] == he["id"] for candidate in graph["hyperedges"])}
                                  for he in official["hyperedges"]],
    }


class CanvasPayload(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = None
        self.payloads = {}
        self.external = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "link", "img", "iframe"}:
            uri = attrs.get("src") or attrs.get("href")
            if uri and not uri.startswith(("data:", "#")):
                self.external.append(uri)
        if tag == "script":
            self.active = attrs.get("id")

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = None

    def handle_data(self, data):
        if self.active:
            self.payloads[self.active] = self.payloads.get(self.active, "") + data


def validate_html(path, graph):
    html = CanvasPayload()
    html.feed(path.read_text(encoding="utf-8"))
    html.close()
    meta = json.loads(html.payloads["graphify-meta"])
    payload = base64.b64decode(html.payloads["graphify-payload"].strip(), validate=True)
    expected = len(graph["nodes"]), len(graph["links"])
    if (html.external or payload[:4] != b"GFY1" or struct.unpack_from("<II", payload, 4) != expected
            or (meta["node_count"], meta["edge_count"]) != expected or meta["hyperedges_omitted"]
            or len(meta["hyperedges"]) != len(graph["hyperedges"])):
        raise ValueError("HTML perdeu dados ou depende de um recurso externo.")
    # Read direction, relation type, and parallel edges back from the visual payload.
    from graphify.exporters.html_large import sanitize_label

    # The Canvas exporter orders nodes by the insertion order of the input graph.
    order = [n["id"] for n in graph["nodes"]]
    m = expected[1]
    section = meta["sections"]
    sources = struct.unpack_from(f"<{m}I", payload, section["edge_src"])
    targets = struct.unpack_from(f"<{m}I", payload, section["edge_tgt"])
    relations = struct.unpack_from(f"<{m}H", payload, section["edge_relation"])
    rendered = Counter((order[s], meta["relations"][r], order[t]) for s, r, t in zip(sources, relations, targets))
    canonical = Counter((e["source"], sanitize_label(e["relation"]), e["target"]) for e in graph["links"])
    if rendered != canonical:
        raise ValueError("O payload visual diverge das relações dirigidas canônicas.")
    rendered_hyperedges = Counter(tuple(order[i] for i in e["nodes"]) for e in meta["hyperedges"])
    if rendered_hyperedges != Counter(tuple(e["nodes"]) for e in graph["hyperedges"]):
        raise ValueError("O payload visual diverge das hiperarestas canônicas.")


def export(directory, graph, comparison):
    from graphify.exporters.html_large import to_large_html
    from networkx.readwrite.json_graph import node_link_graph

    directory.mkdir()
    write_json(directory / "graph.json", graph)
    view = node_link_graph(graph, edges="links")
    view.graph["hyperedges"] = graph["hyperedges"]
    communities = defaultdict(list)
    for node in graph["nodes"]:
        communities[node["community"]].append(node["id"])
    html = directory / "graph.html"
    to_large_html(view, communities, str(html), community_labels=graph["graph"]["community_labels"],
                  title="SmartBird — grafo candidato")
    # Graphify writes in text mode, which emits CRLF on Windows.
    html.write_bytes(html.read_text(encoding="utf-8").encode("utf-8"))
    validate_html(html, graph)
    stats = metrics(graph)
    rows = ["# SmartBird — Grafo candidato", "", f"Revisão Git `{graph['built_at_commit']}`.", "",
            "| Recorte | Nós | Relações dirigidas | Hiperarestas |", "| --- | ---: | ---: | ---: |"]
    for name, label in (("full", "Todo o corpus"), ("domain_induced", "Domínio SmartBird"),
                        ("infrastructure_induced", "Infraestrutura e testes")):
        item = stats[name]
        rows.append(f"| {label} | {item['nodes']} | {item['links']} | {item['hyperedges']} |")
    rows.extend(["", "Os recortes induzidos omitem relações com endpoints fora do recorte.",
                 f"O grafo completo tem {stats['parallel_pairs']} pares dirigidos com múltiplos tipos de relação.",
                 "", "## Cobertura semântica", "",
                 "| Estado | Registros |", "| --- | ---: |",
                 f"| Confirmados | {comparison.get('confirmed_semantic', 0)} |",
                 f"| Novos confirmados | {len(comparison.get('new_semantic', []))} |",
                 f"| Pendentes de revisão | {len(comparison.get('pending_semantic', {}))} |",
                 f"| Invalidados ou substituídos | {len(comparison.get('invalidated_semantic', {}))} |",
                 "", "O inventário semântico mantém o histórico e as pendências. O grafo inclui os registros confirmados.",
                 "", "## Hiperarestas históricas", ""])
    for he in comparison["historical_hyperedges"]:
        rows.append(f"- {he['label']} — `{he['status']}`.")
    rows.extend(["", "## Formatos", "",
                 "O JSON canônico preserva direção, tipos paralelos, evidências e proveniência.",
                 "O HTML é uma projeção Canvas local. Relações paralelas podem se sobrepor visualmente.",
                 "O filtro de comunidades usa os escopos do repositório. A validação fica em `validation.json`.", ""])
    (directory / "GRAPH_REPORT.md").write_bytes("\n".join(rows).encode("utf-8"))
