"""Export and verify a candidate without changing its canonical relations."""

import base64
import json
import struct
from collections import Counter, defaultdict
from html.parser import HTMLParser

from compose_graphify import edge_key, projection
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


def historical_comparison(graph, official, review, validation):
    current = {n["id"]: n for n in graph["nodes"]}
    lookup = defaultdict(list)
    for node in current.values():
        lookup[node.get("source_file"), node.get("source_location"), node["label"]].append(node["id"])
    mapped = {}
    for node in official["nodes"]:
        id_ = node["id"]
        if id_ in current and (current[id_]["label"] == node["label"]
                               or current[id_].get("qualified_name") == node.get("qualified_name")
                               and node.get("qualified_name")):
            mapped[id_] = id_
            continue
        resolved = review["structural_endpoints"].get(id_, {})
        candidates = lookup[node.get("source_file"), node.get("source_location"), node["label"]]
        if resolved.get("after") and resolved["after"]["id"] in current:
            mapped[id_] = resolved["after"]["id"]
        elif len(candidates) == 1:
            mapped[id_] = candidates[0]
    links = {edge_key(e): e for e in graph["links"]}
    matches = set()
    gaps = []
    for edge in official["links"]:
        key = edge_key(edge)
        equivalent = mapped.get(key[0]), key[1], mapped.get(key[2])
        if equivalent in links:
            matches.add(equivalent)
        else:
            gaps.append({"identity": key, "source_file": edge.get("source_file"),
                         "source_location": edge.get("source_location"), "reason": "no_verified_canonical_match"})
    return {
        "historical": {name: len(official[name]) for name in ("nodes", "links", "hyperedges")},
        "historical_nodes_mapped": len(mapped), "historical_links_matched": len(matches),
        "historical_link_gaps": gaps, "candidate_links_without_historical_match": sorted(links.keys() - matches),
        "candidate_nodes_without_historical_match": sorted(current.keys() - set(mapped.values())),
        "preserved_semantic": sorted(key for key, rec in review["records"].items() if rec["status"] == "preserved"),
        "recovered_semantic": sorted(key for key, rec in review["records"].items() if rec.get("before")
                                     in {"unresolved", "review_required"} and key in review["confirmed_ids"]),
        "updated_semantic": sorted(key for key, rec in review["records"].items()
                                    if rec["status"] == "reference_updated"),
        "new_semantic": [],
        "pending_semantic": {key: rec["status"] for key, rec in review["records"].items()
                             if key not in review["confirmed_ids"]},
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
                 "", "## Hiperarestas históricas", ""])
    for he in comparison["historical_hyperedges"]:
        rows.append(f"- {he['label']} — `{he['status']}`.")
    rows.extend(["", "## Formatos", "",
                 "O JSON canônico preserva direção, tipos paralelos, evidências e proveniência.",
                 "O HTML é uma projeção Canvas local. Relações paralelas podem se sobrepor visualmente.",
                 "O filtro de comunidades usa os escopos do repositório. A validação fica em `validation.json`.", ""])
    (directory / "GRAPH_REPORT.md").write_bytes("\n".join(rows).encode("utf-8"))
