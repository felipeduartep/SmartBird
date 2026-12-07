"""Resolve JavaScript object methods and lexically attributable callbacks."""

from collections import defaultdict

from tree_sitter import Language, Parser
import tree_sitter_javascript

from enrich_graphify import line, text, walk


FUNCTIONS = {"method_definition", "function_declaration", "function_expression",
             "arrow_function", "generator_function", "generator_function_declaration"}
SCOPES = FUNCTIONS | {"program", "statement_block", "catch_clause", "for_statement", "for_in_statement"}


def ancestors(node):
    while node is not None:
        yield node
        node = node.parent


def binding_names(pattern):
    if pattern is None:
        return []
    if pattern.type in {"identifier", "shorthand_property_identifier_pattern"}:
        return [text(pattern)]
    if pattern.type == "pair_pattern":
        return binding_names(pattern.child_by_field_name("value"))
    if pattern.type in {"assignment_pattern", "object_assignment_pattern"}:
        return binding_names(pattern.child_by_field_name("left"))
    if pattern.type in {"formal_parameters", "array_pattern", "object_pattern", "rest_pattern"}:
        return [name for child in pattern.named_children for name in binding_names(child)]
    return []


def scope_bindings(items):
    bindings = defaultdict(lambda: defaultdict(list))
    for node in items:
        search = node.parent
        if node.type == "variable_declarator":
            pattern = node.child_by_field_name("name")
            scopes = SCOPES if node.parent.type != "variable_declaration" else FUNCTIONS | {"program"}
        elif node.type in FUNCTIONS:
            for field in ("parameter", "parameters"):
                for name in binding_names(node.child_by_field_name(field)):
                    bindings[node][name].append(None)
            pattern = node.child_by_field_name("name")
            if node.type == "function_expression" and pattern is not None:
                bindings[node][text(pattern)].append(None)
                continue
            if node.type not in {"function_declaration", "generator_function_declaration"}:
                continue
            scopes = SCOPES
        elif node.type == "catch_clause":
            for name in binding_names(node.child_by_field_name("parameter")):
                bindings[node][name].append(None)
            continue
        elif node.type == "import_statement":
            clause = next((c for c in node.named_children if c.type == "import_clause"), None)
            if clause is not None:
                for item in walk(clause):
                    if item.type in {"identifier", "shorthand_property_identifier_pattern"}:
                        bindings[node.parent][text(item)].append(None)
            continue
        elif node.type == "class_declaration":
            pattern = node.child_by_field_name("name")
            scopes = SCOPES
        else:
            continue
        scope = next((p for p in ancestors(search) if p.type in scopes), None)
        for name in binding_names(pattern):
            bindings[scope][name].append(node)
    return bindings


def member(node):
    if node is None or node.type != "member_expression":
        return None, None
    return node.child_by_field_name("object"), node.child_by_field_name("property")


def registration_call(callback):
    parent = callback.parent
    # Options objects such as open({onClose: () => ...}) are also explicit
    # registration sites. The receiving routine's runtime behavior is unknown.
    while parent is not None and parent.type in {"pair", "object"}:
        parent = parent.parent
    if parent is not None and parent.type == "arguments" and parent.parent.type == "call_expression":
        return parent.parent
    return None


def enrich_js(layer, sources):
    parser = Parser(Language(tree_sitter_javascript.language()))
    for path, data in sources.items():
        tree = parser.parse(data)
        if tree.root_node.has_error:
            layer.issue("js.parse", "A árvore JavaScript contém erros; o arquivo exige revisão.", path, tree.root_node)
            continue
        enrich_file(layer, path, tree.root_node)


def enrich_file(layer, path, root):
    items = list(walk(root))
    bindings = scope_bindings(items)
    objects = {}
    owners = {}
    qualified = {}
    callers = {}
    mutable = set()

    def binding(site, name):
        for scope in ancestors(site):
            candidates = bindings[scope].get(name)
            if candidates:
                return candidates[0] if len(candidates) == 1 else None
        return None

    for node in items:
        if node.type not in {"assignment_expression", "augmented_assignment_expression", "update_expression",
                             "unary_expression"}:
            continue
        target = node.child_by_field_name("left") or node.child_by_field_name("argument")
        if node.type == "unary_expression" and not text(node).startswith("delete "):
            continue
        receiver, prop = member(target)
        if receiver is None and target is not None and target.type == "subscript_expression":
            receiver = target.child_by_field_name("object")
        if receiver is not None and receiver.type == "this":
            method = next((p for p in ancestors(node.parent)
                           if p.type in FUNCTIONS and p.type != "arrow_function"), None)
            if method is not None and method.type == "method_definition" and method.parent.type == "object":
                mutable.add((method.parent.parent, text(prop) if prop is not None else None))
        elif receiver is not None and receiver.type == "identifier":
            mutable.add((binding(node, text(receiver)), text(prop) if prop is not None else None))

    file_id = None
    named_functions = [n for n in items if n.type in {"function_declaration", "generator_function_declaration"}]
    for node in items:
        if node in named_functions:
            name = text(node.child_by_field_name("name"))
            homonyms = [n for n in named_functions if text(n.child_by_field_name("name")) == name]
            qualified[node] = name if len(homonyms) == 1 else f"{name}#{homonyms.index(node) + 1}"
            if name:
                callers[node] = layer.symbol("js.function", path, node, name + "()", "js_function",
                                             qualified[node])
        if node.type != "object" or node.parent.type != "variable_declarator":
            continue
        declaration = node.parent
        name = declaration.child_by_field_name("name")
        if name is None or name.type != "identifier" or declaration.parent.children[0].type != "const":
            continue
        if any(child.type == "spread_element" or
               (child.child_by_field_name("name") or child.child_by_field_name("key")) is not None and
               (child.child_by_field_name("name") or child.child_by_field_name("key")).type == "computed_property_name"
               for child in node.named_children):
            mutable.add((declaration, None))
        definitions = defaultdict(list)
        for child in node.named_children:
            prop = child.child_by_field_name("name") or child.child_by_field_name("key")
            if prop is None or prop.type != "property_identifier":
                continue
            definitions[text(prop)].append(child)
        for prop, definitions_at_name in definitions.items():
            if len(definitions_at_name) != 1 or definitions_at_name[0].type != "method_definition":
                continue
            method = definitions_at_name[0]
            names = [text(p.child_by_field_name("name")) or p.type for p in ancestors(declaration.parent)
                     if p.type in FUNCTIONS and p.parent is not None]
            display = f"{text(name)}.{prop}"
            # Stable within the lexical owner: ordinal distinguishes identical bindings in separate blocks.
            same_objects = [p for p in items if p.type == "variable_declarator" and
                            text(p.child_by_field_name("name")) == text(name) and
                            p.child_by_field_name("value") is not None and
                            p.child_by_field_name("value").type == "object"]
            key_name = display if len(same_objects) == 1 else (
                f"{'/'.join(reversed(names))}/{display}#{same_objects.index(declaration) + 1}")
            qualified[method] = key_name
            callers[method] = layer.symbol("js.method", path, method, f"{prop}()", "js_method", display,
                                           proof=[layer.evidence(path, name)], stable_name=key_name)
            owners[method] = declaration
            objects.setdefault(declaration, {})[prop] = method
            if file_id is None:
                file_id = layer.file_node("js.method", path, root)
            layer.relation("js.method", path, method, file_id, "contains", callers[method],
                           "O método pertence a um objeto declarado neste arquivo.",
                           proof=[layer.evidence(path, name)])

    ordinals = defaultdict(int)
    callback_parent = {}
    for node in items:
        registration = registration_call(node) if node.type in {"arrow_function", "function_expression"} else None
        if registration is None:
            continue
        owner = next((p for p in ancestors(registration.parent) if p.type in FUNCTIONS), None)
        if owner not in callers:
            continue
        registration_name = text(registration.child_by_field_name("function"))
        group = callers[owner], registration_name
        ordinals[group] += 1
        qualified[node] = f"{qualified[owner]}/callback:{registration_name}:{ordinals[group]}"
        callers[node] = layer.symbol("js.callback", path, node, f"Callback de {qualified[owner]}",
                                     "js_callback", qualified[node], reuse=False)
        callback_parent[node] = owner
        layer.relation("js.callback", path, node, callers[owner], "registers_callback", callers[node],
                       "A função está num argumento ou campo de opções da chamada.",
                       proof=[layer.evidence(path, registration.child_by_field_name("function"))])

    sites = defaultdict(list)
    known_methods = {name for methods in objects.values() for name in methods}
    known_functions = {text(node.child_by_field_name("name")) for node in named_functions}
    for node in items:
        if node.type != "call_expression":
            continue
        function = node.child_by_field_name("function")
        caller = next((p for p in ancestors(node.parent) if p.type in FUNCTIONS), None)
        if caller not in callers and caller is not None:
            continue
        if function is not None and function.type == "identifier":
            name = text(function)
            target = binding(node, name)
            if target in callers:
                sites[line(node), name].append((node, caller, target))
            elif name in known_functions:
                sites[line(node), name].append((node, caller, None))
            continue
        receiver, prop = member(function)
        if receiver is None or prop is None:
            if function is not None and function.type == "subscript_expression":
                base = function.child_by_field_name("object")
                if base is not None and (base.type == "this" or binding(node, text(base)) in objects):
                    layer.issue("js.receiver", "O seletor computado exige confirmação de destino.", path, function)
            continue
        if receiver.type == "this":
            lexical_owner = next((p for p in ancestors(node.parent)
                                  if p.type in FUNCTIONS and p.type != "arrow_function"), None)
            declaration = owners.get(lexical_owner)
        else:
            declaration = binding(node, text(receiver)) if receiver.type == "identifier" else None
        name = text(prop)
        target = objects.get(declaration, {}).get(name)
        resolved = target is not None and (declaration, None) not in mutable and (declaration, name) not in mutable
        sites[line(node), name].append((node, caller, target if resolved else None))
        if not resolved and (name in known_methods or declaration in objects):
            layer.issue("js.receiver", "Receptor, propriedade ou vínculo de this sem destino único.", path, function)

    for (location, name), calls in sites.items():
        for site, caller, target in calls:
            if target is None:
                continue
            src = callers[caller] if caller is not None else layer.file_node("js.receiver", path, root)
            dst = callers[target]
            proof = [layer.evidence(path, target)]
            refs = []
            enclosing = {src}
            owner = caller
            while owner in callback_parent:
                owner = callback_parent[owner]
                enclosing.add(callers[owner])
            if len(calls) == 1:
                for index, edge in layer.sites[path, location, "calls"]:
                    label = layer.nodes.get(edge["target"], {}).get("label")
                    if edge["source"] in enclosing and label == name + "()":
                        refs.append(f"edge:{index}")
                        if (edge["source"], edge["target"]) != (src, dst):
                            layer.suppress("js.receiver", path, site, index, edge,
                                           "O receptor ou o callback identifica endpoints diferentes.", proof=proof)
            reason = ("A declaração da função é visível no escopo léxico."
                      if site.child_by_field_name("function").type == "identifier"
                      else "O receptor está vinculado ao objeto que declara o método.")
            layer.relation("js.receiver", path, site, src, "calls", dst, reason, proof=proof, references=refs)
