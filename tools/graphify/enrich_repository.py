"""Represent tracked resources, literal links and hardware constants."""

import hashlib
import posixpath
import re
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from graphify.extract import _file_node_id
from tree_sitter import Language, Parser
import tree_sitter_cpp

from enrich_cpp import include_name, unwrap
from enrich_graphify import identity, line, text, walk


class ResourceLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "base":
            return
        for key, value in attrs:
            if value and key in {"href", "src"}:
                self.links.append((self.getpos()[0], value))


def literal_links(path, data):
    if not path.endswith((".html", ".md")):
        return []
    source = data.decode("utf-8-sig")
    if path.endswith(".html"):
        parser = ResourceLinks()
        parser.feed(source)
        return parser.links
    links = []
    fence = None
    for number, row in enumerate(source.splitlines(), 1):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", row)
        if marker:
            token, rest = marker.groups()
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not rest.strip():
                fence = None
            continue
        if fence is None:
            plain = re.sub(r"(`+)[^`]*\1", "", row)
            links.extend((number, match[1] or match[2]) for match in re.finditer(
                r"!?\[[^\]\n]*\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:\s+\"[^\"]*\")?\s*\)", plain))
    return links


def relative_links(path, data):
    for number, url in literal_links(path, data):
        try:
            target = urlsplit(url)
        except ValueError:
            continue
        if target.scheme or target.netloc or not target.path or target.path.startswith("/"):
            continue
        dest = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(target.path)))
        yield number, dest, unquote(target.fragment)


def enrich_repository(layer, sources, cpp_sources):
    files = defaultdict(set)
    for node in layer.nodes.values():
        path = node.get("source_file")
        if path and node["label"] == PurePosixPath(path).name and path in sources:
            files[path].add(node["id"])
    for op in layer.operations.values():
        value = op.get("value", {})
        if op["operation"] == "add_node" and value.get("entity_kind") == "file":
            files[value["source_file"]].add(value["id"])

    def file_id(path):
        if len(files[path]) > 1:
            return None
        if files[path]:
            return next(iter(files[path]))
        key = identity("file", path, path)
        files[path].add(key)
        blob = layer.native["input_blobs"][path]
        evidence = {"path": path, "blob": blob, "mode": "whole_blob",
                    "sha256": hashlib.sha256(sources[path]).hexdigest()}
        layer.record("add_node", "repository.file", key, "Arquivo rastreado no snapshot Git.",
                     [evidence], payload={"id": key, "label": PurePosixPath(path).name,
                                          "source_file": path, "entity_kind": "file",
                                          "qualified_name": path, "location_role": "definition"})
        return key

    for path, data in sorted(sources.items()):
        if path.lower().endswith((".html", ".svg", ".jpg", ".jpeg", ".png", ".json", ".txt")) or path.startswith("."):
            file_id(path)
        rows = data.split(b"\n")
        links = list(relative_links(path, data))
        markdown = path.endswith(".md")
        paths_by_site = defaultdict(set)
        if markdown:
            for number, dest, _ in links:
                paths_by_site[number, _file_node_id(PurePosixPath(dest))].add(dest)
        for number, dest, fragment in links:
            if dest not in sources or dest == path:
                continue
            src_id, dst_id = file_id(path), file_id(dest)
            if not src_id or not dst_id:
                continue
            if re.fullmatch(r"L\d+(?:-L?\d+)?", fragment):
                lines = [int(value) for value in re.findall(r"\d+", fragment)]
                if not 1 <= lines[0] <= lines[-1] <= len(sources[dest].splitlines()):
                    continue
            row = rows[number - 1]
            proof = {"path": path, "blob": layer.native["input_blobs"][path], "start": [number, 1],
                     "end": [number, len(row) + 1], "sha256": hashlib.sha256(row).hexdigest()}
            relation = "loads" if path.endswith(".html") else "cites"
            rule = "repository.literal_link"
            reason = "Referência literal a caminho rastreado."
            refs = [f"node:{n}" for n in (src_id, dst_id) if n in layer.nodes]
            if markdown and dest.lower().endswith(".txt"):
                target = _file_node_id(PurePosixPath(dest))
                # Graphify may emit a reference without extracting its text target.
                # Require a unique literal path at the native occurrence before repairing it.
                if target not in layer.nodes and paths_by_site[number, target] == {dest}:
                    for index, edge in layer.sites[path, f"L{number}", "references"]:
                        if edge["source"] == src_id and edge["target"] == target:
                            ref = f"edge:{index}"
                            layer.record("suppress_edge", rule, [src_id, "references", target],
                                         "A referência nativa é substituída pelo arquivo rastreado.",
                                         [proof], references=[ref])
                            refs.append(ref)
                            relation = "references"
            key = [src_id, relation, dst_id]
            layer.record("add_edge", rule, key, reason,
                         [proof], payload=dict(source=src_id, target=dst_id, relation=relation,
                                               source_file=path, source_location=f"L{number}"),
                         references=refs)

    parser = Parser(Language(tree_sitter_cpp.language()))
    roots = {path: parser.parse(data).root_node for path, data in cpp_sources.items()}
    pins = defaultdict(list)
    included = defaultdict(set)
    bindings = defaultdict(Counter)
    for path, root in roots.items():
        for node in walk(root):
            if node.type == "preproc_include":
                name, quoted = include_name(node)
                if name and quoted:
                    dest = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
                    if dest in roots:
                        included[path].add(dest)
                continue
            if node.type in {"declaration", "parameter_declaration", "optional_parameter_declaration"}:
                for declaration in node.children_by_field_name("declarator"):
                    name = unwrap(declaration, {"identifier"})
                    if name is not None:
                        bindings[path][text(name)] += 1
            if node.type != "call_expression":
                continue
            fn, args = node.child_by_field_name("function"), node.child_by_field_name("arguments")
            if text(fn) in {"pinMode", "digitalRead", "digitalWrite", "analogRead", "analogWrite", "pulseIn"}:
                if args and args.named_children and args.named_children[0].type == "identifier":
                    pins[text(args.named_children[0])].append((path, node))
    reachable = {}
    for path in roots:
        seen, queue = set(), [path]
        while queue:
            source = queue.pop()
            if source not in seen:
                seen.add(source)
                queue.extend(included[source])
        reachable[path] = seen
    for path, root in roots.items():
        stem = PurePosixPath(path).stem.lower()
        hardware_header = PurePosixPath(path).suffix in {".h", ".hpp"} and (
            stem.startswith(("hardware", "pins")) or stem.endswith(("_pins", "_hardware")))
        for node in walk(root):
            if node.type != "declaration" or not any(c.type == "type_qualifier" and text(c) == "constexpr"
                                                     for c in node.named_children):
                continue
            for declarator in node.children_by_field_name("declarator"):
                name = declarator.child_by_field_name("declarator")
                value = declarator.child_by_field_name("value")
                if name is None or name.type != "identifier" or value is None or value.type != "number_literal":
                    continue
                if not re.fullmatch(r"\d+", text(value)):
                    continue
                name = text(name)
                uses = [(caller, site) for caller, site in pins[name]
                        if path in reachable[caller]
                        and sum(bindings[p][name] for p in reachable[caller]) == 1]
                if not (hardware_header or uses):
                    continue
                pin = bool(uses)
                label = f"D{text(value)} · {name}" if pin else name
                key = layer.symbol("hardware.constant", path, node, label,
                                   "hardware_pin" if pin else "hardware_constant", name, reuse=False,
                                   proof=[layer.evidence(caller, site) for caller, site in uses])
                file_key = file_id(path)
                if file_key:
                    layer.relation("hardware.constant", path, node, file_key, "defines", key,
                                   "Constante inteira explícita em hardware ou usada por API de pino.")
                for caller, site in uses:
                    src = file_id(caller)
                    if src:
                        layer.relation("hardware.pin_use", caller, site, src, "uses_pin", key,
                                       "Identificador com declaração única alcançável em chamada de API de pino.",
                                       proof=[layer.evidence(path, node)])
