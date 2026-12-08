"""Structural evidence from C++ declarations, includes and call expressions."""

import posixpath
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath

from tree_sitter import Language, Parser
import tree_sitter_cpp

from enrich_graphify import line, text, walk
from enrich_js import ancestors


HEADERS = {".h", ".hpp"}
CLASSES = {"class_specifier", "struct_specifier"}
VARIABLE_SCOPES = {"function_definition", "compound_statement", "for_statement", "for_range_loop",
                   "if_statement", "while_statement", "switch_statement", "catch_clause"}
EXTERNAL_HEADERS = {
    "DateTime": {"RTClib.h"}, "RTC_DS3231": {"RTClib.h"}, "RTC_DS1307": {"RTClib.h"},
    "JsonDocument": {"ArduinoJson.h"}, "JsonObject": {"ArduinoJson.h"},
    "JsonVariantConst": {"ArduinoJson.h"}, "Stream": {"Arduino.h", "Stream.h"},
    "byte": {"Arduino.h"},
}


def unwrap(node, kinds):
    while node is not None and node.type not in kinds:
        child = node.child_by_field_name("declarator")
        if child is None and node.type in {"parenthesized_declarator", "reference_declarator"}:
            child = next(iter(node.named_children), None)
        node = child
    return node


@dataclass
class Function:
    path: str
    node: object
    name: str
    signature: tuple
    arity: int
    local: bool
    owner: str
    id: str = ""


def signature_parameter(parameter):
    declarator = parameter.child_by_field_name("declarator")
    name = unwrap(declarator, {"identifier", "field_identifier"})
    value = parameter.text
    if name is not None:
        start = name.start_byte - parameter.start_byte
        end = name.end_byte - parameter.start_byte
        value = value[:start] + value[end:]
    # Default arguments and variadics require overload handling beyond arity.
    if parameter.type != "parameter_declaration":
        return None
    return "".join(value.decode("utf-8").split())


def function(path, node):
    if node.has_error or node.child_by_field_name("type") is None:
        return None
    parent_scope = next((p for p in ancestors(node.parent)
                         if p.type in CLASSES | {"function_definition", "namespace_definition",
                                                 "lambda_expression", "template_declaration"}), None)
    if parent_scope is not None and parent_scope.type not in CLASSES:
        return None
    declarator = unwrap(node.child_by_field_name("declarator"), {"function_declarator"})
    if declarator is None or declarator.has_error:
        return None
    name_node = declarator.child_by_field_name("declarator")
    owner = text(parent_scope.child_by_field_name("name")) if parent_scope is not None else ""
    if name_node.type == "qualified_identifier":
        owner = text(name_node.child_by_field_name("scope"))
        name_node = name_node.child_by_field_name("name")
    if name_node is None or name_node.type not in {"identifier", "field_identifier"}:
        return None
    parameters = declarator.child_by_field_name("parameters")
    values = tuple(signature_parameter(p) for p in parameters.named_children if p.type != "comment")
    if None in values:
        return None
    if values == ("void",):
        values = ()
    qualifiers = tuple(text(child) for child in declarator.named_children if child.type in
                       {"type_qualifier", "ref_qualifier"})
    return_type = text(node.child_by_field_name("type"))
    return Function(path, node, text(name_node), (values, qualifiers, return_type), len(values),
                    any(c.type == "storage_class_specifier" and text(c) == "static" for c in node.named_children),
                    owner)


def include_name(node):
    path = node.child_by_field_name("path")
    if path is None or path.type not in {"system_lib_string", "string_literal"}:
        return None, False
    return text(path)[1:-1], path.type == "string_literal"


def enrich_cpp(layer, sources):
    parser = Parser(Language(tree_sitter_cpp.language()))
    trees = {path: parser.parse(data) for path, data in sources.items()}
    includes = defaultdict(list)
    declarations = defaultdict(list)
    definitions = defaultdict(list)
    enums_and_types = set()
    for path, tree in trees.items():
        for node in walk(tree.root_node):
            if node.type == "preproc_include":
                name, quoted = include_name(node)
                if name is None:
                    layer.issue("cpp.include", "O include calculado exige confirmação.", path, node)
                    continue
                candidate = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
                local = candidate if quoted and candidate in sources else None
                includes[path].append((node, name, local, quoted))
            elif node.type in CLASSES | {"enum_specifier", "type_definition", "alias_declaration"}:
                enums_and_types.add(text(node.child_by_field_name("name") or
                                         node.child_by_field_name("declarator")))
            elif node.type in {"declaration", "field_declaration", "function_definition"}:
                found = function(path, node)
                if found is not None:
                    group = definitions if node.type == "function_definition" else declarations
                    group[found.owner, found.name].append(found)

    def visible(path):
        result = set()
        pending = [path]
        while pending:
            item = pending.pop()
            if item not in result:
                result.add(item)
                pending.extend(local for _, _, local, _ in includes[item] if local is not None)
        return result

    reachable = {path: visible(path) for path in sources}

    def external_proof(path, type_name):
        expected = EXTERNAL_HEADERS.get(type_name, set()) | {f"{type_name}.h", f"{type_name}.hpp"}
        candidates = sorted((name, file, node.start_byte, node) for file in reachable[path]
                            for node, name, local, quoted in includes[file]
                            if local is None and not quoted and PurePosixPath(name).name in expected)
        headers = {item[0] for item in candidates}
        if len(headers) != 1 or type_name in enums_and_types:
            return None
        name, file, _, include = candidates[0]
        return name, layer.evidence(file, include)

    def file_id(path):
        return layer.file_node("cpp.file", path, trees[path].root_node)

    for path in sources:
        for node, name, local, quoted in includes[path]:
            if quoted and local is None:
                layer.issue("cpp.include", "Cabeçalho citado sem caminho local verificável.", path, node)
                continue
            target = file_id(local) if local else layer.symbol(
                "cpp.include", path, node, name, "external_header", name, location_role="usage", reuse=False)
            src = file_id(path)
            refs = []
            native_imports = layer.sites[path, line(node), "imports"]
            if len(native_imports) == 1 and len([entry for entry in includes[path] if line(entry[0]) == line(node)]) == 1:
                index, edge = native_imports[0]
                if edge["source"] == src:
                    refs.append(f"edge:{index}")
                    if edge["target"] != target:
                        layer.suppress("cpp.include", path, node, index, edge,
                                       "O caminho completo do cabeçalho substitui o destino normalizado por nome.")
            layer.relation("cpp.include", path, node, src, "imports", target,
                           "O cabeçalho aparece literalmente em uma diretiva de inclusão.", references=refs)

    for key, functions in definitions.items():
        for item in functions:
            matches = [n for n in declarations[key] if n.signature == item.signature
                       and n.path in reachable[item.path] and PurePosixPath(n.path).suffix in HEADERS
                       and not item.local]
            label = (f"{item.owner}::" if item.owner else "") + item.name
            # Native labels differ for member methods. Reuse an unambiguous declaration-site match.
            if not layer.symbols[item.path, line(item.node), label + "()"]:
                label = item.name
            if item.owner or matches:
                item.id = layer.symbol("cpp.function", item.path, item.node, label + "()", "cpp_function",
                                       f"{'::'.join(filter(None, key))}{item.signature!r}",
                                       proof=[layer.evidence(m.path, m.node) for m in matches])
            else:
                candidates = layer.symbols[item.path, line(item.node), label + "()"]
                item.id = candidates[0] if len(candidates) == 1 else layer.symbol(
                    "cpp.function", item.path, item.node, label + "()", "cpp_function",
                    f"{'::'.join(filter(None, key))}{item.signature!r}")
            for declaration in matches:
                layer.relation("cpp.declaration", declaration.path, declaration.node, file_id(declaration.path),
                               "declares", item.id,
                               "Cabeçalho alcançável e definição concordam no nome e na assinatura.",
                               proof=[layer.evidence(item.path, item.node)])

    for path, tree in trees.items():
        items = list(walk(tree.root_node))
        starts = {item.node: item for group in definitions.values() for item in group if item.path == path}
        variables = variable_bindings(items, starts)
        call_sites = defaultdict(list)
        for node in items:
            if node.type != "call_expression" or node.has_error:
                continue
            owner = next((p for p in ancestors(node.parent)
                          if p.type in {"function_definition", "lambda_expression"}), None)
            caller = starts.get(owner)
            if caller is None:
                continue
            callee = node.child_by_field_name("function")
            if callee.type == "identifier":
                name = text(callee)
            elif callee.type == "field_expression":
                name = text(callee.child_by_field_name("field"))
            else:
                continue
            call_sites[line(node), name].append((node, caller, callee))

        def call_candidates(key, arity, site):
            matches = []
            for item in definitions[key]:
                if arity != item.arity:
                    continue
                if item.path == path:
                    prior = [decl for decl in declarations[key] if decl.signature == item.signature
                             and (decl.path == path and decl.node.start_byte < site.start_byte or
                                  decl.path != path and decl.path in reachable[path]
                                  and PurePosixPath(decl.path).suffix in HEADERS)]
                    if item.node.start_byte < site.start_byte or path.endswith(".ino") or prior:
                        matches.append((item, [layer.evidence(decl.path, decl.node) for decl in prior]))
                elif not item.local:
                    common = [decl for decl in declarations[key] if decl.signature == item.signature
                              and decl.path in reachable[path] & reachable[item.path]
                              and PurePosixPath(decl.path).suffix in HEADERS]
                    if common:
                        matches.append((item, [layer.evidence(d.path, d.node) for d in common]))
            return matches

        for (location, name), calls in call_sites.items():
            for site, caller, callee in calls:
                args = site.child_by_field_name("arguments")
                arity = len([arg for arg in args.named_children if arg.type != "comment"])
                proof = []
                target = None
                if callee.type == "identifier":
                    if find_binding(variables, site, name):
                        continue
                    key = (caller.owner, name)
                    matches = call_candidates(key, arity, site) if caller.owner and (
                        definitions[key] or declarations[key]) else call_candidates(("", name), arity, site)
                else:
                    receiver = callee.child_by_field_name("argument")
                    bound = find_binding(variables, site, text(receiver))
                    if receiver.type != "identifier" or len(bound) != 1:
                        layer.issue("cpp.receiver", "Tipo do receptor sem declaração única antes da chamada.", path, callee)
                        continue
                    type_name, declaration = bound[0]
                    matches = call_candidates((type_name, name), arity, site)
                    proof = [layer.evidence(path, declaration)]
                    external = external_proof(path, type_name)
                    if not matches and external:
                        header, evidence = external
                        proof.append(evidence)
                        qualified = f"{header}:{type_name}.{name}"
                        target = layer.symbol("cpp.external_method", path, site, f"{type_name}.{name}()",
                                              "external_method", qualified, location_role="usage",
                                              proof=proof, reuse=False)
                if len(matches) == 1:
                    definition, declarations_at_site = matches[0]
                    target = definition.id
                    proof.extend([layer.evidence(definition.path, definition.node), *declarations_at_site])
                if target is None:
                    if callee.type == "field_expression" or len(matches) > 1 or any(
                        key[1] == name for key in definitions):
                        layer.issue("cpp.call", "Sem definição acessível e inequívoca por nome e aridade.", path, site)
                    continue
                refs = []
                if len(calls) == 1:
                    for index, edge in layer.sites[path, location, "calls"]:
                        label = layer.nodes.get(edge["target"], {}).get("label", "")
                        if edge["source"] == caller.id and (label == name + "()" or
                                                            label.endswith(f"::{name}()")):
                            refs.append(f"edge:{index}")
                            if edge["target"] != target:
                                layer.suppress("cpp.call", path, site, index, edge,
                                               "Declaração e receptor identificam outro destino.", proof=proof)
                layer.relation("cpp.call", path, site, caller.id, "calls", target,
                               "A chamada tem destino sustentado pelo escopo, receptor ou cabeçalho.",
                               proof=proof, references=refs)

        for node in items:
            if node.type not in {"type_identifier", "primitive_type"}:
                continue
            ext = external_proof(path, text(node))
            if ext is None:
                continue
            header, evidence = ext
            owner = next((p for p in ancestors(node.parent) if p.type == "function_definition"), None)
            if owner is not None and owner not in starts:
                continue
            src = starts[owner].id if owner is not None else file_id(path)
            target = layer.symbol("cpp.external_type", path, node, text(node), "external_type",
                                  f"{header}:{text(node)}", location_role="usage", proof=[evidence], reuse=False)
            refs = []
            for index, edge in layer.sites[path, line(node), "references"]:
                if layer.nodes.get(edge["target"], {}).get("label") == text(node) and edge["source"] == src:
                    refs.append(f"edge:{index}")
                    if edge["target"] != target:
                        layer.suppress("cpp.external_type", path, node, index, edge,
                                       "A identidade do tipo externo inclui seu cabeçalho.", proof=[evidence])
            layer.relation("cpp.external_type", path, node, src, "references", target,
                           "O tipo aparece num nó de tipo e tem cabeçalho externo compatível.",
                           proof=[evidence], references=refs)


def find_binding(bindings, site, name):
    for scope in [*(p for p in ancestors(site) if p.type in VARIABLE_SCOPES), None]:
        matches = [entry for entry in bindings[scope].get(name, []) if entry[1].start_byte < site.start_byte]
        if matches:
            return matches
    return []


def variable_bindings(items, starts):
    bindings = defaultdict(lambda: defaultdict(list))
    for node in items:
        if node.type not in {"declaration", "parameter_declaration", "optional_parameter_declaration"} or node.has_error:
            continue
        owner = next((p for p in ancestors(node.parent)
                      if p.type in {"function_definition", "lambda_expression", "namespace_definition"}), None)
        if owner is not None and owner not in starts:
            continue
        value_type = node.child_by_field_name("type")
        if value_type is None:
            continue
        scope = next((p for p in ancestors(node.parent) if p.type in VARIABLE_SCOPES), None)
        for declarator in node.children_by_field_name("declarator"):
            if declarator.type == "function_declarator":
                # Tree-sitter may read T value(existingObject) as a prototype.
                # A previously declared value used as its sole argument disambiguates it.
                params = declarator.child_by_field_name("parameters").named_children
                if len(params) != 1:
                    continue
                arg = text(params[0].child_by_field_name("type"))
                if not find_binding(bindings, node, arg):
                    continue
            ident = unwrap(declarator, {"identifier"})
            if ident is not None:
                bindings[scope][text(ident)].append((text(value_type), node))
    return bindings
