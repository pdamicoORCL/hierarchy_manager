import csv
import io
from pathlib import Path

import pytest

from app import Hierarchy, create_app, db
from domain import FIELDS, export_csv, import_csv, validate

DATA = Path(__file__).parents[1] / 'data'


def csv_text(*rows):
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(FIELDS)
    writer.writerows(rows)
    return out.getvalue()


@pytest.fixture
def application(tmp_path):
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-only',
                      'APP_PASSWORD': 'test-password', 'APP_USERNAME': 'admin',
                      'SQLALCHEMY_DATABASE_URI': 'sqlite:///' + str(tmp_path / 'test.db')})
    result = app.test_cli_runner().invoke(args=['init-db'])
    assert result.exit_code == 0, result.output
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def login(app):
    client = app.test_client()
    client.get('/login')
    with client.session_transaction() as s:
        csrf = s['csrf']
    assert client.post('/login', data={'username': 'admin', 'password': 'test-password',
                                      'csrf': csrf}).status_code == 302
    with client.session_transaction() as s:
        headers = {'X-CSRF-Token': s['csrf']}
    return client, headers


def test_auth_and_csrf(application):
    client = application.test_client()
    assert client.get('/api/state').status_code == 401
    assert client.get('/api/example.csv').status_code == 401
    assert client.get('/health').status_code == 200
    client, headers = login(application)
    state = client.get('/api/state').json
    assert client.put('/api/state', json=state).status_code == 403
    assert client.put('/api/state', json=state, headers=headers).status_code == 200
    assert client.post('/logout', headers=headers).status_code == 302
    assert client.get('/api/state').status_code == 401


def test_move_persistence_history_and_conflict(application):
    client, headers = login(application)
    stale_client, stale_headers = login(application)
    state = client.get('/api/state').json
    original = stale_client.get('/api/state').json
    assert len(state['nodes']) == 36
    boston = next(n for n in state['nodes'] if n['id'] == 'RT-BR-BOS-001')
    boston['parent_id'] = 'RT-REG-MATL'
    boston['code'] = 'BOS-NEW'
    response = client.put('/api/state', json=state, headers=headers)
    assert response.status_code == 200
    assert response.json['revision'] == 2
    assert stale_client.put('/api/state', json=original, headers=stale_headers).status_code == 409
    refreshed = stale_client.get('/api/state').json
    saved = next(n for n in refreshed['nodes'] if n['id'] == boston['id'])
    assert (saved['parent_id'], saved['code']) == ('RT-REG-MATL', 'BOS-NEW')
    history = client.get('/api/history').json['events']
    assert len(history) == 1
    assert history[0]['actor'] == 'admin'
    assert history[0]['changes'][0]['before']['parent_id'] == 'RT-REG-NENG'
    assert history[0]['changes'][0]['after']['parent_id'] == 'RT-REG-MATL'
    assert application.test_cli_runner().invoke(args=['init-db']).exit_code == 0
    assert client.get('/api/state').json['revision'] == 2


def test_cycle_and_missing_parent_do_not_save(application):
    client, headers = login(application)
    state = client.get('/api/state').json
    market = next(n for n in state['nodes'] if n['id'] == 'RT-MKT-NE')
    market['parent_id'] = 'RT-BR-BOS-001'
    response = client.put('/api/state', json=state, headers=headers)
    assert response.status_code == 400
    assert 'cycle' in response.json['error']
    assert client.get('/api/state').json['revision'] == 1
    assert client.get('/api/history').json['events'] == []
    state = client.get('/api/state').json
    state['nodes'] = [n for n in state['nodes'] if n['id'] != 'RT-REG-NENG']
    assert client.put('/api/state', json=state, headers=headers).status_code == 400


def test_import_preview_replace_export_exact_headers(application):
    client, headers = login(application)
    state = client.get('/api/state').json
    result = client.post('/api/import', json={'nodes': state['nodes'], 'csv':
                         (DATA / 'parent_child_example.csv').read_text(), 'mode': 'replace'}, headers=headers)
    assert result.status_code == 200
    assert len(result.json['nodes']) == 8
    assert len(client.get('/api/state').json['nodes']) == 36  # preview is not a save
    exported = client.post('/api/export', json={'nodes': result.json['nodes'], 'format': 'json'}, headers=headers)
    assert exported.json['schema'] == 2
    assert len(exported.json['nodes']) == 8
    csv_result = client.post('/api/export', json={'nodes': result.json['nodes'], 'format': 'csv'}, headers=headers)
    reader = csv.DictReader(io.StringIO(csv_result.data.decode()))
    assert reader.fieldnames == FIELDS
    assert len(list(reader)) == 8
    assert client.get('/api/example.csv').status_code == 200


def test_generic_depth_and_text_ids():
    # The same node occurs as both child and parent, with the file in reverse order.
    text = csv_text(['002', '003', 'B', 'Division', 'C', 'Branch'],
                    ['003', '004', 'C', 'Branch', 'D', 'Team'],
                    ['001', '002', 'A', 'Company', 'B', 'Division'])
    nodes = import_csv(text, [])
    assert [n['id'] for n in nodes] == ['001', '002', '003', '004']
    assert nodes[0]['parent_id'] is None
    assert nodes[1]['parent_id'] == '001'
    assert nodes[2]['parent_id'] == '002'
    assert nodes[3]['parent_id'] == '003'
    assert nodes[0]['code'] == 'A'
    assert import_csv(export_csv(nodes), []) == nodes


def test_root_and_isolated_nodes_roundtrip():
    nodes = import_csv(csv_text(['', 'R', '', '', 'ROOT', 'Root'],
                                ['R', 'C', 'ROOT', 'Root', 'CHILD', 'Child'],
                                ['ISOLATED', '', 'ISO', 'Isolated', '', '']), [])
    assert len(nodes) == 3
    assert import_csv(export_csv(nodes), []) == nodes
    rows = list(csv.DictReader(io.StringIO(export_csv(nodes))))
    assert {r['child_id'] for r in rows if not r['parent_id']} == {'R', 'ISOLATED'}


def test_duplicate_edge_is_idempotent():
    row = ['P', 'C', 'PC', 'Parent', 'CC', 'Child']
    assert len(import_csv(csv_text(row, row), [])) == 2


@pytest.mark.parametrize('rows,reason', [
    ([['A','C','A','Parent A','C','Child'], ['B','C','B','Parent B','C','Child']], 'more than one parent'),
    ([['A','B','A','Alpha','B','Beta'], ['B','A','B','Beta','A','Alpha']], 'cycle'),
    ([['A','A','A','Alpha','A','Alpha']], 'own parent'),
    ([['A','B','A','Alpha','B','Beta'], ['B','C','OTHER','Beta','C','Gamma']], 'conflicting code'),
    ([['A','B','A','Alpha','B','Beta'], ['B','C','B','Different','C','Gamma']], 'conflicting name'),
    ([['A','B','A','Alpha','B','Beta'], ['','B','','','B','Beta']], 'conflicting root'),
    ([['','B','A','','B','Beta']], 'parent_id is required'),
    ([['A','','A','Alpha','','Unexpected']], 'child_id is required'),
])
def test_invalid_csv_rejected(rows, reason):
    with pytest.raises(ValueError, match=reason):
        import_csv(csv_text(*rows), [])


def test_merge_preserves_unmentioned_parent_and_metadata():
    existing = import_csv(csv_text(['A','B','A','Alpha','B','Beta'],
                                   ['','Z','','','Z','Unrelated']), [])
    existing[1]['reltio_id'] = 'entities/123'
    added = csv_text(['B','C','B','Beta','C','Gamma'])
    merged = import_csv(added, existing)
    assert len(merged) == 4
    assert next(n for n in merged if n['id'] == 'B')['parent_id'] == 'A'
    assert next(n for n in merged if n['id'] == 'B')['reltio_id'] == 'entities/123'
    replaced = import_csv(added, existing, mode='replace')
    assert len(replaced) == 2
    assert next(n for n in replaced if n['id'] == 'B')['parent_id'] is None


def test_merge_allows_explicit_reparenting_and_root_promotion():
    existing = import_csv(csv_text(['A','C','A','Alpha','C','Child'],
                                   ['','B','','','B','Beta']), [])
    moved = import_csv(csv_text(['B','C','B','Beta','C','Child']), existing)
    assert next(n for n in moved if n['id'] == 'C')['parent_id'] == 'B'
    promoted = import_csv(csv_text(['','C','','','C','Child']), moved)
    assert next(n for n in promoted if n['id'] == 'C')['parent_id'] is None


def test_sparse_metadata_and_tsv_bom():
    text = '\ufeffparent_id\tchild_id\tparent_code\tparent_name\tchild_code\tchild_name\n'
    text += 'A\tB\t\t\tB\tBeta\n\tA\t\t\tA\tAlpha\n'
    nodes = import_csv(text, [])
    assert nodes[0]['code'] == 'A'
    assert nodes[1]['parent_id'] == 'A'


def test_quoted_names_and_duplicate_codes_are_supported():
    text = csv_text(['01','02','SAME','Company, Inc.','SAME','Branch "Two"'])
    nodes = import_csv(text, [])
    assert nodes[0]['code'] == nodes[1]['code'] == 'SAME'
    assert nodes[0]['name'] == 'Company, Inc.'
    assert import_csv(export_csv(nodes), []) == nodes


@pytest.mark.parametrize('text', [
    'parent_id,child_id,parent_code,parent_name,child_code,child_name\nA,B,A,Alpha,B\n',
    'parent_id,child_id,parent_code,parent_name,child_code,child_name\nA,B,A,Alpha,B,Beta,EXTRA\n',
    'parent_id,child_id,parent_code,parent_name,child_code,child_name\n',
    'MarketID,MarketName,RegionID,RegionName,BranchID,BranchName\n',
    'parent_id,child_id,parent_code,parent_name,child_code,child_code\n',
])
def test_malformed_csv_rejected(text):
    with pytest.raises(ValueError):
        import_csv(text, [])


def test_deep_tree_has_no_recursion_limit():
    # Reverse traversal forces validation to follow a chain beyond Python's recursion limit.
    nodes = [dict(id=str(i).zfill(5), code=str(i), name=f'Level {i}',
                  parent_id=str(i+1).zfill(5) if i < 1999 else None) for i in range(2000)]
    clean = validate(nodes)
    assert import_csv(export_csv(clean), []) == clean


def test_legacy_database_is_preserved_and_editable(application):
    legacy = [dict(id='MARKET-1', name='Original Market', kind='Market', parent_id=None,
                   city='', state='', country='', reltio_id=''),
              dict(id='REGION-1', name='Original Region', kind='Region', parent_id='MARKET-1',
                   city='', state='', country='', reltio_id=''),
              dict(id='BRANCH-1', name='Original Branch', kind='Branch', parent_id='REGION-1',
                   city='Boston', state='MA', country='US', reltio_id='')]
    with application.app_context():
        current = db.session.get(Hierarchy, 1)
        current.nodes = legacy
        current.revision = 7
        db.session.commit()
    result = application.test_cli_runner().invoke(args=['init-db'])
    assert 'preserved' in result.output
    client, headers = login(application)
    state = client.get('/api/state').json
    assert state['revision'] == 7
    assert next(n for n in state['nodes'] if n['id'] == 'BRANCH-1')['code'] == 'BRANCH-1'
    # A read or no-op save does not modify the old document or invent an audit revision.
    assert client.put('/api/state', json=state, headers=headers).json['revision'] == 7
    with application.app_context():
        assert db.session.get(Hierarchy, 1).nodes == legacy
    branch = next(n for n in state['nodes'] if n['id'] == 'BRANCH-1')
    branch.update(code='BOS', parent_id='MARKET-1')  # fixed levels no longer constrain moves
    saved = client.put('/api/state', json=state, headers=headers)
    assert saved.status_code == 200
    assert saved.json['revision'] == 8
    assert next(n for n in saved.json['nodes'] if n['id'] == 'BRANCH-1')['city'] == 'Boston'


def test_empty_saved_hierarchy_is_not_reseeded(application):
    client, headers = login(application)
    state = client.get('/api/state').json
    state['nodes'] = []
    assert client.put('/api/state', json=state, headers=headers).status_code == 200
    assert application.test_cli_runner().invoke(args=['init-db']).exit_code == 0
    assert client.get('/api/state').json['nodes'] == []
