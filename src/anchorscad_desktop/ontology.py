"""Turn broader-name links into groups of existing, selectable mesh instances."""
from collections import defaultdict
from itertools import count
import re


def natural(name):
    return tuple((len(word), word) if word.isdecimal() else word.casefold()
                 for word in re.split(r'(\d+)', name))


def component_label(scene, ref):
    info = (scene.annotations or {}).get('components', {}).get(ref, {})
    return str(info.get('label') or ref)


def component_details(scene, selected):
    refs = {p.component for p in scene.parts if p.component and p.path in selected}
    if not refs:
        return ''
    if len(refs) > 1:
        return f'{len(refs)} components selected\n' + ', '.join(sorted(refs, key=natural))
    ref, = refs
    data = (scene.annotations or {}).get('components', {}).get(ref, {}).get('data')
    label = component_label(scene, ref)
    lines = [label if label.startswith(ref) else f'{ref} · {label}']
    if isinstance(data, dict):
        for key, value in data.items():
            if key == 'pins' and isinstance(value, list) and all(isinstance(p, dict) for p in value):
                for pin in value:
                    lines.append(f"Pin {pin.get('pin', '')}   {pin.get('net') or '—'}")
            else:
                lines.append(f'{key.replace("_", " ").capitalize()}   {value}')
    return '\n'.join(lines)


def groups(scene):
    """Yield parent-first rows. Shared categories and nets target the same paths."""
    members = defaultdict(set)
    children = defaultdict(set)
    parents = defaultdict(set)
    colours = {}
    unknown = []
    for part in scene.parts:
        if part.component:
            members[part.component].add(part.path)
            colours[part.component] = part.material.colour
        else:
            unknown.append(part)
    ontology = (scene.annotations or {}).get('ontology') or {}
    edges = ontology.get('edges')
    for edge in edges if isinstance(edges, (list, tuple)) else ():
        if (isinstance(edge, (list, tuple)) and len(edge) == 2
                and all(isinstance(n, str) and n for n in edge)):
            child, parent = edge
            parents[child].add(parent)
            children[parent].add(child)

    # Walk upwards once per component. Ignore dangling names and stop cycles.
    refs = set(members)
    for ref in refs:
        todo = list(parents[ref])
        seen = {ref}
        while todo:
            name = todo.pop()
            if name not in seen:
                seen.add(name)
                members[name].update(members[ref])
                todo.extend(parents[name])

    roots = sorted((name for name in members if not parents[name]), key=natural)
    covered = set().union(*(members[n] for n in roots))
    # A cyclic or incomplete graph must not make any geometry inaccessible.
    roots.extend(sorted((ref for ref in refs if not members[ref] <= covered), key=natural))
    nets = [name for name in roots if name.startswith('net/')]
    expanded = set()

    def rows(names, parent):
        # A component can belong to several groups. Show it under each one,
        # but only expand a shared subgraph once to keep the tree bounded.
        pending = [(name, parent) for name in reversed(names)]
        while pending:
            name, owner = pending.pop()
            key = ('ontology', next(indices))
            title = name[4:] if owner == ('nets',) else component_label(scene, name)
            yield key, owner, title, frozenset(members[name]), colours.get(name, '')
            if name in expanded or name in refs:
                continue
            expanded.add(name)
            pending.extend((c, key) for c in sorted(children[name], key=natural, reverse=True)
                           if c in members)

    indices = count()
    yield from rows([name for name in roots if not name.startswith('net/')], None)
    if nets:
        key = ('nets',)
        yield key, None, 'Nets', frozenset().union(*(members[n] for n in nets)), ''
        yield from rows(nets, key)
    for part in unknown:
        yield ('part', part.path), None, part.labels[-1], frozenset([part.path]), part.material.colour


def configure_tree(widget, spec, reset):
    """Keep repeated net memberships from scrolling a click to a distant alias."""
    if spec.mode != 2:
        return
    if reset:
        widget.tree.collapseAll()
        for item in spec.rows:
            if item.parent is None and item.key != ('nets',):
                widget.rows[item.key].setExpanded(True)
    tree = widget.tree
    selected = [widget.rows[item.key] for item in spec.rows if item.selected]
    if not selected:
        return
    for row in selected:
        row.setSelected(True)
    viewport = tree.viewport().rect()
    if any(tree.visualItemRect(row).intersects(viewport) for row in selected):
        return
    current = tree.currentItem()
    if current is not None and current.isSelected():
        tree.scrollToItem(current)
    else:
        tree.scrollToItem(next((row for row in selected if not row.childCount()), selected[0]))
