"""Generic single-parent forests and six-column parent-child CSV/TSV mapping.

IDs define identity; codes and names describe nodes independently of their role
in a row. Iterative traversal supports deep trees without recursion limits.
"""
import csv
import io
import re

FIELDS = ['parent_id', 'child_id', 'parent_code', 'parent_name', 'child_code', 'child_name']
LEGACY_FIELDS = {'kind', 'city', 'state', 'country'}
NODE_FIELDS = {'id', 'code', 'name', 'parent_id', 'reltio_id'} | LEGACY_FIELDS
MAX_NODES = 10000


def _text(value, field, required=False):
    if not isinstance(value, str) or len(value) > 200:
        raise ValueError(f'{field} must be text with at most 200 characters.')
    if re.search(r'[\x00-\x1f\x7f]', value):
        raise ValueError(f'{field} cannot contain control characters.')
    value = value.strip()
    if required and not value:
        raise ValueError(f'{field} is required.')
    return value


def validate(nodes):
    if not isinstance(nodes, list) or len(nodes) > MAX_NODES:
        raise ValueError(f'Provide a list with at most {MAX_NODES:,} nodes.')
    found = {}
    for raw in nodes:
        if not isinstance(raw, dict) or set(raw) - NODE_FIELDS:
            raise ValueError('Each node must contain only supported fields.')
        node_id = _text(raw.get('id', ''), 'Node ID', required=True)
        parent = raw.get('parent_id')
        if parent is not None:
            parent = _text(parent, 'Parent ID') or None
        n = dict(id=node_id, name=_text(raw.get('name', ''), 'Node name', required=True),
                 code=_text(raw.get('code', node_id if 'kind' in raw else ''), 'Node code'),
                 parent_id=parent, reltio_id=_text(raw.get('reltio_id', ''), 'Reltio ID'))
        # Version 1 metadata remains in the database/JSON, without enforcing levels.
        for key in LEGACY_FIELDS & raw.keys():
            n[key] = _text(raw[key], key)
        if node_id in found:
            raise ValueError(f'Duplicate ID: {node_id}')
        found[node_id] = n
    for n in found.values():
        if n['parent_id'] is not None and n['parent_id'] not in found:
            raise ValueError(f'Parent {n["parent_id"]} for {n["id"]} does not exist.')
        if n['parent_id'] == n['id']:
            raise ValueError(f'A node cannot be its own parent: {n["id"]}.')
    done = set()
    for node_id in found:
        path = set()
        current = node_id
        while current is not None and current not in done:
            if current in path:
                raise ValueError(f'The hierarchy contains a cycle involving {current}.')
            path.add(current)
            current = found[current]['parent_id']
        done.update(path)
    return sorted(found.values(), key=lambda n: n['id'])


def import_csv(text, existing, mode='merge'):
    """Stage a validated merge/replacement, with no dependency on row order.

    A blank parent with a populated child explicitly declares a root. A node
    appearing only as a parent is a root in replace mode; in merge mode its
    existing parent is preserved. Duplicate identical edges are idempotent.
    """
    if mode not in ('merge', 'replace'):
        raise ValueError('Import mode must be merge or replace.')
    existing = validate(existing)
    old = {n['id']: n for n in existing}
    text = text.lstrip('\ufeff')
    first_line = text.splitlines()[0] if text.splitlines() else ''
    delimiter = '\t' if '\t' in first_line and ',' not in first_line else ','
    reader = csv.DictReader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True)
    header = [name.strip() for name in (reader.fieldnames or [])]
    if len(header) != len(FIELDS) or set(header) != set(FIELDS):
        raise ValueError('Expected these six headers: ' + ', '.join(FIELDS))
    reader.fieldnames = header
    metadata = {}
    assignments = {}

    def remember(prefix, row, line):
        node_id = _text(row[prefix + '_id'], f'Row {line} {prefix}_id')
        code = _text(row[prefix + '_code'], f'Row {line} {prefix}_code')
        name = _text(row[prefix + '_name'], f'Row {line} {prefix}_name')
        if not node_id:
            if code or name:
                raise ValueError(f'Row {line}: {prefix}_id is required when code or name is supplied.')
            return None
        current = metadata.setdefault(node_id, {})
        for key, value in [('code', code), ('name', name)]:
            if value and current.get(key) and current[key] != value:
                raise ValueError(f'Row {line}: conflicting {key} for ID {node_id}.')
            if value:
                current[key] = value
        return node_id

    for number, row in enumerate(reader, 1):
        line = reader.line_num
        if number > MAX_NODES * 2:
            raise ValueError(f'Import supports at most {MAX_NODES * 2:,} rows.')
        if None in row or any(row[k] is None for k in FIELDS):
            raise ValueError(f'CSV row {line} has the wrong number of columns.')
        if not any(row[k].strip() for k in FIELDS):
            continue
        parent = remember('parent', row, line)
        child = remember('child', row, line)
        if child is not None:
            if child in assignments and assignments[child] != parent:
                raise ValueError(f'Row {line}: child {child} has more than one parent or conflicting root declarations.')
            assignments[child] = parent
        if len(metadata) > MAX_NODES:
            raise ValueError(f'Import supports at most {MAX_NODES:,} nodes.')
    if not metadata:
        raise ValueError('The file contains no hierarchy nodes.')
    result = {n['id']: dict(n) for n in existing} if mode == 'merge' else {}
    for node_id, fields in metadata.items():
        previous = old.get(node_id, {})
        node = {**previous, **fields, 'id': node_id}
        node['parent_id'] = assignments.get(node_id, previous.get('parent_id') if mode == 'merge' else None)
        result[node_id] = node
    return validate(list(result.values()))


def export_csv(nodes):
    """One row per node: an explicit root row, or its single incoming edge."""
    nodes = validate(nodes)
    found = {n['id']: n for n in nodes}
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=FIELDS)
    writer.writeheader()
    for n in nodes:
        parent = found.get(n['parent_id'])
        row = dict(parent_id=parent['id'] if parent else '', child_id=n['id'],
                   parent_code=parent['code'] if parent else '', parent_name=parent['name'] if parent else '',
                   child_code=n['code'], child_name=n['name'])
        # Neutralize spreadsheet formulas in descriptive cells. Keep IDs exact.
        for key in ('parent_code', 'parent_name', 'child_code', 'child_name'):
            if row[key].lstrip().startswith(('=', '+', '-', '@')):
                row[key] = "'" + row[key]
        writer.writerow(row)
    return output.getvalue()


def diff(before, after):
    old, new = ({n['id']: n for n in nodes} for nodes in (before, after))
    changes = []
    for node_id in sorted(old.keys() | new.keys()):
        a, b = old.get(node_id), new.get(node_id)
        if a == b:
            continue
        changes.append({'id': node_id, 'action': 'added' if not a else 'removed' if not b else 'updated',
                        'before': a, 'after': b})
    return changes
