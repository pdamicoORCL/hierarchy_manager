"""Optional browser checks. Install Playwright and its Chromium browser first.

Run: python tests/browser_smoke.py
Or:  python tests/browser_smoke.py --chromium /path/to/chromium
The server and database are temporary; no saved project data is modified.
"""
import argparse
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import create_app, db


class QuietHandler(WSGIRequestHandler):
    def log(self, *args, **kwargs):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--chromium', default=None)
    parser.add_argument('--screenshot', default=None)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        app = create_app({'SQLALCHEMY_DATABASE_URI': 'sqlite:///' + str(Path(temp, 'ui.db')),
                          'APP_PASSWORD': '', 'SECRET_KEY': 'ui-test-only'})
        result = app.test_cli_runner().invoke(args=['init-db'])
        assert result.exit_code == 0, result.output
        server = make_server('127.0.0.1', 0, app, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=args.chromium, headless=True,
                                            args=['--no-sandbox', '--disable-dev-shm-usage',
                                                  '--no-zygote', '--single-process',
                                                  '--use-gl=angle', '--use-angle=swiftshader'])
                page = browser.new_page(viewport={'width':1440, 'height':1080})
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_port}')
                expect(page.locator('#total-count')).to_have_text('36')
                expect(page.locator('#connection-count')).to_have_text('32')
                expect(page.locator('#root-count')).to_have_text('4')
                page.locator('#expand-btn').click()
                page.get_by_role('button', name='Select Boston Branch', exact=True).click()
                page.locator('#detail-form input[name="code"]').fill('BOS-DEMO')
                page.locator('#detail-form input[name="name"]').fill('Boston Service Center')
                page.locator('#detail-form select[name="parent_id"]').select_option('')
                page.get_by_role('button', name='Update draft', exact=True).click()
                expect(page.locator('#root-count')).to_have_text('5')
                page.locator('#save-btn').click()
                expect(page.locator('#revision')).to_have_text('Revision 2')
                page.reload()
                page.locator('#expand-btn').click()
                page.get_by_role('button', name='Select Boston Service Center', exact=True).click()
                expect(page.locator('#detail-form input[name="code"]')).to_have_value('BOS-DEMO')
                expect(page.locator('#detail-form select[name="parent_id"]')).to_have_value('')

                def import_file(path, mode='replace'):
                    page.locator('#import-btn').click()
                    page.locator('#file-input').set_input_files(str(path))
                    page.locator('#import-mode').select_option(mode)
                    page.locator('#preview-import-btn').click()

                example = ROOT / 'data/parent_child_example.csv'
                import_file(example)
                expect(page.locator('#import-dialog')).not_to_be_visible()
                expect(page.locator('#total-count')).to_have_text('8')
                expect(page.locator('#level-count')).to_have_text('5 levels')
                page.locator('#expand-btn').click()
                page.get_by_role('button', name='Select Boston Service Team A', exact=True).click()
                expect(page.locator('#details .type-label')).to_contain_text('Level 5')
                page.locator('#detail-form input[name="code"]').fill('TEAM-Z')
                page.locator('#detail-form input[name="name"]').fill('Boston Dispatch Team')
                page.get_by_role('button', name='Update draft', exact=True).click()
                page.get_by_role('button', name='Select New England', exact=True).click()
                page.locator('#detail-form select[name="parent_id"]').select_option('300')
                page.get_by_role('button', name='Update draft', exact=True).click()
                page.get_by_role('button', name='Select Boston Dispatch Team', exact=True).click()
                expect(page.locator('#details .path')).to_contain_text('Example Company › West › New England › Boston › Boston Dispatch Team')
                # A root cannot be moved under any of its descendants.
                page.get_by_role('button', name='Select Example Company', exact=True).click()
                expect(page.locator('#detail-form select[name="parent_id"] option')).to_have_count(1)
                # Move an arbitrary-depth leaf to root and back using drag and drop.
                page.locator('.tree-row[data-id="212"]').drag_to(page.locator('#root-drop'))
                expect(page.locator('#root-count')).to_have_text('2')
                page.locator('.tree-row[data-id="212"]').drag_to(page.locator('.tree-row[data-id="211"]'))
                expect(page.locator('#root-count')).to_have_text('1')
                expect(page.locator('#connection-count')).to_have_text('7')
                page.locator('#save-btn').click()
                expect(page.locator('#revision')).to_have_text('Revision 3')
                if args.screenshot:
                    page.screenshot(path=args.screenshot, full_page=True)
                # Add a child with a leading-zero ID, then delete it from the draft.
                page.get_by_role('button', name='Select Boston', exact=True).click()
                page.get_by_role('button', name='＋ Add child', exact=True).click()
                page.locator('#node-form input[name="id"]').fill('00042')
                page.locator('#node-form input[name="code"]').fill('OPS')
                page.locator('#node-form input[name="name"]').fill('Operations')
                page.get_by_role('button', name='Add to draft', exact=True).click()
                expect(page.locator('#total-count')).to_have_text('9')
                expect(page.locator('#details .id-label')).to_have_text('ID: 00042')
                page.get_by_role('button', name='Delete node', exact=True).click()
                page.locator('#confirm-ok').click()
                expect(page.locator('#total-count')).to_have_text('8')
                expect(page.locator('#save-btn')).to_be_disabled()
                page.locator('#search').fill('TEAM-Z')
                expect(page.locator('.node-select')).to_have_count(5)
                page.locator('#search').fill('')
                # The exported CSV has the exact six headings and edited descriptions.
                page.locator('#export-btn').click()
                with page.expect_download() as event:
                    page.locator('#download-csv').click()
                exported = Path(event.value.path()).read_text()
                reader = csv.DictReader(io.StringIO(exported))
                assert reader.fieldnames == ['parent_id','child_id','parent_code','parent_name','child_code','child_name']
                assert next(r for r in reader if r['child_id']=='212')['child_code']=='TEAM-Z'
                page.locator('#export-btn').click()
                with page.expect_download() as event:
                    page.locator('#download-json').click()
                assert json.loads(Path(event.value.path()).read_text())['schema'] == 2
                # Import failures leave both the draft and the database unchanged.
                bad = Path(temp, 'invalid.csv')
                bad.write_text('parent_id,child_id,parent_code,parent_name,child_code,child_name\nA,C,A,Alpha,C,Child\nB,C,B,Beta,C,Child\n')
                import_file(bad)
                expect(page.locator('#toast')).to_contain_text('more than one parent')
                expect(page.locator('#total-count')).to_have_text('8')
                page.locator('#import-dialog .close-dialog').first.click()
                # TSV previews are staged; discard returns to the saved hierarchy.
                tsv = Path(temp, 'example.tsv')
                out = io.StringIO(); writer = csv.writer(out, delimiter='\t')
                writer.writerows(csv.reader(io.StringIO(exported.replace('Example Company','Changed Company'))))
                tsv.write_text(out.getvalue())
                import_file(tsv)
                expect(page.locator('#import-dialog')).not_to_be_visible()
                page.locator('#expand-btn').click()
                expect(page.get_by_role('button', name='Select Changed Company', exact=True)).to_be_visible()
                with app.test_client() as client:
                    persisted = client.get('/api/state').json
                    assert next(n for n in persisted['nodes'] if n['id']=='100')['name']=='Example Company'
                page.locator('#discard-btn').click(); page.locator('#confirm-ok').click()
                expect(page.get_by_role('button', name='Select Example Company', exact=True)).to_be_visible()
                page.locator('#nav-history').click()
                expect(page.locator('.history-event')).to_have_count(2)
                expect(page.locator('#history-list')).to_contain_text('BOS-DEMO')
                page.locator('#back-btn').click()
                # New hierarchy replaces only the draft, with cancel/discard recovery.
                page.locator('#new-btn').click()
                expect(page.locator('#new-hierarchy-mode')).to_have_value('root')
                page.locator('#new-hierarchy-form input[name="id"]').fill('ROOT-NEW')
                page.locator('#new-hierarchy-form input[name="code"]').fill('NEW')
                page.locator('#new-hierarchy-form input[name="name"]').fill('New Company')
                page.locator('#create-hierarchy-btn').click()
                expect(page.locator('#confirm-dialog')).to_be_visible()
                page.locator('#confirm-cancel').click()
                expect(page.locator('#new-hierarchy-dialog')).to_be_visible()
                expect(page.locator('#new-hierarchy-form input[name="name"]')).to_have_value('New Company')
                expect(page.locator('#total-count')).to_have_text('8')
                page.locator('#create-hierarchy-btn').click(); page.locator('#confirm-ok').click()
                expect(page.locator('#total-count')).to_have_text('1')
                expect(page.locator('#root-count')).to_have_text('1')
                expect(page.locator('#connection-count')).to_have_text('0')
                expect(page.locator('#details h2')).to_have_text('New Company')
                with app.test_client() as client:
                    assert len(client.get('/api/state').json['nodes']) == 8
                page.locator('#discard-btn').click(); page.locator('#confirm-ok').click()
                expect(page.locator('#total-count')).to_have_text('8')
                # A new root and its manually added child can be saved and reloaded.
                page.locator('#new-btn').click()
                page.locator('#new-hierarchy-form input[name="id"]').fill('ROOT-NEW')
                page.locator('#new-hierarchy-form input[name="code"]').fill('NEW')
                page.locator('#new-hierarchy-form input[name="name"]').fill('New Company')
                page.locator('#create-hierarchy-btn').click(); page.locator('#confirm-ok').click()
                page.get_by_role('button', name='＋ Add child', exact=True).click()
                page.locator('#node-form input[name="id"]').fill('CHILD-NEW')
                page.locator('#node-form input[name="code"]').fill('CHILD')
                page.locator('#node-form input[name="name"]').fill('New Division')
                page.get_by_role('button', name='Add to draft', exact=True).click()
                page.locator('#save-btn').click()
                expect(page.locator('#revision')).to_have_text('Revision 4')
                page.reload()
                expect(page.locator('#total-count')).to_have_text('2')
                expect(page.locator('#connection-count')).to_have_text('1')
                page.locator('#expand-btn').click()
                expect(page.get_by_role('button', name='Select New Division', exact=True)).to_be_visible()
                # Empty mode hides/disables root fields and can be discarded or saved.
                page.locator('#new-btn').click()
                page.locator('#new-hierarchy-mode').select_option('empty')
                expect(page.locator('#new-root-fields')).not_to_be_visible()
                expect(page.locator('#new-hierarchy-form input[name="id"]')).to_be_disabled()
                page.locator('#create-hierarchy-btn').click(); page.locator('#confirm-ok').click()
                expect(page.locator('#total-count')).to_have_text('0')
                with app.test_client() as client:
                    assert len(client.get('/api/state').json['nodes']) == 2
                page.locator('#discard-btn').click(); page.locator('#confirm-ok').click()
                expect(page.locator('#total-count')).to_have_text('2')
                page.locator('#new-btn').click()
                page.locator('#new-hierarchy-mode').select_option('empty')
                page.locator('#create-hierarchy-btn').click(); page.locator('#confirm-ok').click()
                page.locator('#save-btn').click()
                expect(page.locator('#revision')).to_have_text('Revision 5')
                assert app.test_cli_runner().invoke(args=['init-db']).exit_code == 0
                page.reload()
                expect(page.locator('#total-count')).to_have_text('0')
                expect(page.locator('#save-btn')).to_be_disabled()
                # When already empty, creating a root needs no replacement confirmation.
                page.locator('#new-btn').click()
                expect(page.locator('#new-hierarchy-mode')).to_have_value('root')
                expect(page.locator('#new-hierarchy-form input[name="id"]')).to_be_enabled()
                page.locator('#new-hierarchy-form input[name="id"]').fill('0001')
                page.locator('#new-hierarchy-form input[name="name"]').fill('Fresh Root')
                page.locator('#create-hierarchy-btn').click()
                expect(page.locator('#confirm-dialog')).not_to_be_visible()
                expect(page.locator('#total-count')).to_have_text('1')
                expect(page.locator('#details .id-label')).to_have_text('ID: 0001')
                # Even with an empty saved baseline, overwriting an unsaved root warns.
                page.locator('#new-btn').click()
                page.locator('#new-hierarchy-mode').select_option('empty')
                page.locator('#create-hierarchy-btn').click()
                expect(page.locator('#confirm-dialog')).to_be_visible()
                page.locator('#confirm-cancel').click()
                page.locator('#new-hierarchy-dialog .close-dialog').first.click()
                expect(page.locator('#total-count')).to_have_text('1')
                page.set_viewport_size({'width':390,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                expect(page.locator('#new-btn')).to_be_visible()
                assert not errors, errors
                browser.close()
            print('Browser checks passed: existing editing/import/export features; New hierarchy root/empty options, replacement confirmation/cancel, discard recovery, manual child creation, save/reload, empty persistence, unsaved-draft protection, and mobile layout.')
        finally:
            server.shutdown()
            with app.app_context():
                db.session.remove()
                db.engine.dispose()


if __name__ == '__main__':
    main()
