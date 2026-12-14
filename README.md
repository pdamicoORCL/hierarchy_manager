# Hierarchy Studio — parent-child edition

A Flask application for browsing and editing a **single-parent hierarchy with any number of levels**, using these six headings:

| parent_id | child_id | parent_code | parent_name | child_code | child_name |
| --- | --- | --- | --- | --- | --- |
| 100 | 200 | CORP | Example Company | NE | Northeast |
| 200 | 210 | NE | Northeast | NENG | New England |
| 210 | 211 | NENG | New England | BOS | Boston |
| 211 | 212 | BOS | Boston | TEAM-A | Boston Service Team A |

The application saves to its own database. Reltio Advanced / Materialized hierarchy integration remains a future extension; this version does not call Reltio.

## Upgrade your running copy

1. Stop Flask with **Ctrl+C** in its terminal.
2. Extract this ZIP and copy the updated application files into your existing `hierarchy_manager` folder. Overwrite `app.py`, `domain.py`, `templates`, `static`, `data`, `tests`, the dependency files, and this README.
3. **Keep your existing `instance` folder, `.venv` folder, and environment settings.** The ZIP contains neither your database nor a virtual environment. Your saved hierarchy and history stay in the existing database. Do not replace the whole project by deleting your old folder first.
4. Restart from the same project folder. In Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m flask --app app run
```

Open **http://127.0.0.1:5000** and refresh the browser. You should see **Nodes, Connections, and Root nodes**, replacing the old Market/Region/Branch totals.

There is no database schema change and no required migration. Existing version 1 nodes automatically expose a Code initially equal to their ID. Old kind/address metadata remains in the database and JSON exports; it does not constrain the new hierarchy or appear in the six-column CSV. Existing history and revision numbers are retained. You can still run `init-db` safely: it preserves an initialized database, including one deliberately saved empty.

To switch to your own data, choose **Import file → Replace current hierarchy in draft**, select your CSV or TSV, then **Preview import**. Review the tree and click **Save changes** when ready. **Discard draft** returns to your last saved hierarchy.

## Import rules

- **IDs identify nodes.** All IDs are text, so `001` and `1` are distinct. Use the same ID whenever a node appears as a parent or child. ID fields allow printable text up to 200 characters; surrounding whitespace is trimmed. No numeric conversion occurs.
- **Codes and names are separate fields.** Codes need not be unique and may be blank. Each node needs a name, supplied at least once in the file or retained from the existing database. A node's code/name are shared wherever it appears. Conflicting nonblank codes or names for the same ID in one file are rejected. Blank descriptions in repeated rows do not erase populated descriptions.
- **One parent per child.** A node may have many children and may itself be a child. It can therefore occur in either role in different rows. More than one parent for the same child in a file is rejected. Duplicate identical connections are accepted once.
- **Row order does not matter.** Roots are inferred from nodes that appear only as parents. To explicitly declare a root (including an isolated node), leave all `parent_*` fields blank and put the root's ID, code, and name in the `child_*` fields. A row with a populated parent and no child can declare a standalone node too; see merge behavior below.
- **CSV and TSV are supported.** Headers are case-sensitive, may be in any order, and must contain exactly these six names. A UTF-8 BOM and whitespace around header names are accepted. Quote CSV values that contain commas or quotes. File contents are read as UTF-8 by the browser.
- **Cycles and missing parents are rejected.** A node cannot be its own parent or be moved under one of its descendants. Server validation also applies to saves, not just imports.
- The POC limit is **10,000 nodes**, **20,000 input rows**, and a file smaller than **4 MiB**. The overall HTTP request limit is 5 MiB, including the existing draft; very large merges may hit that limit earlier. These are application limits, not Reltio limits.

An explicit root row looks like:

```csv
parent_id,child_id,parent_code,parent_name,child_code,child_name
,100,,,CORP,Example Company
100,200,CORP,Example Company,NE,Northeast
```

### Replace versus merge

**Replace current hierarchy in draft** loads only the nodes and connections in the file. Parent-only nodes become roots. Existing metadata for IDs that also appear in the file is retained unless a nonblank imported value replaces it. The previous hierarchy remains in the database until you save.

**Merge into draft by ID** preserves nodes absent from the file. Each child row assigns that child's parent, replacing its existing parent if different. An explicit blank-parent row promotes the child to root. If an existing node appears only as a parent in the file, its existing parent is preserved; this lets you add a subtree without disconnecting it. A new node appearing only as a parent becomes a root. Use Replace when the file describes the complete desired hierarchy.

Files included in `data/`:

- `sample.csv`: the previous Rentokil Terminix demonstration converted to these six headings (36 nodes and 32 connections, with four roots). This is sample data, not an asserted company organization chart.
- `parent_child_example.csv`: a small independent example with eight nodes and five levels, also downloadable from the import dialog.

## Use the editor

- Choose **New hierarchy** to build from scratch. **Start with a root node** asks for its ID, optional code, and name; **Start empty** creates an empty draft so you can add roots manually. If there is an existing hierarchy or draft, confirmation is required before replacing the draft. Nothing is written until **Save changes**, and **Discard draft** returns to the last save. This application manages one saved hierarchy per workspace; export the old hierarchy first if you want a separate copy.
- Expand/collapse branches and search by **name, code, or ID**.
- Use **Sort by** above the tree to choose **Code** (default), **Name**, or **ID**, in ascending or descending order. Roots and each parent's children are sorted separately, so the hierarchy stays intact. Numeric parts sort naturally (`BR2` before `BR10`); blank codes stay last. Equal values use name, then ID as tie-breakers. Your choice is remembered in this browser when local storage is available. Sorting is a display preference and does not change saved data or CSV export order.
- Select a node to edit its code/name or select its parent. The immutable ID is displayed above the form. **No parent (root level)** promotes a node to root.
- Click **Update draft** after field edits. **Save changes** commits the whole draft; **Discard draft** resets it.
- Add a node at the root, or use **Add child** on any existing node. There are no fixed Market/Region/Branch restrictions.
- Drag any node onto its new parent, or onto the root drop area to promote it. All descendants move with their parent. A parent selector offers the same operation without dragging and excludes invalid descendants.
- Delete leaf nodes. Move or delete children first before deleting their parent.
- View the last 100 saved revisions in **Change history**. The database retains all recorded revisions. Existing application revisions are not Reltio hierarchy versions.
- Hierarchy depth has no fixed business limit. At very deep levels, visual indentation is capped to keep rows usable; level labels and the full path still show actual depth. Large fully expanded trees or very long dropdowns may be slower; this is a POC rather than a virtualized large-graph editor.

### Export

**Parent-child CSV** uses exactly the same six headings and emits one row per node: a blank-parent row for each root and a parent-child row for each other node. Codes and names are taken from the current node records, so renaming a parent updates all its appearances in the export. A normal CSV export can be reimported in Replace mode to recreate the structure, including isolated roots.

CSV includes only the six requested columns. Descriptive cells beginning with spreadsheet formula characters are prefixed with an apostrophe for spreadsheet use; these unusual descriptions change text on a CSV round trip. Structural IDs are exported unchanged; import ID columns as text in spreadsheets to preserve them. **JSON backup** preserves every node field, including Reltio ID placeholders and old kind/address metadata. JSON import is not implemented.

Exports and import previews include your current draft. Neither action saves it. A stale browser cannot silently overwrite a newer save: it receives a conflict message. Export the draft, reload, and reconcile against the latest hierarchy.

## Fresh local installation

Requires Python 3.12 or later. Run inside the extracted `hierarchy_manager` folder.

Windows PowerShell (activation is not required):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app init-db
.\.venv\Scripts\python.exe -m flask --app app run
```

Linux/macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m flask --app app init-db
.venv/bin/python -m flask --app app run
```

Keep the server terminal open and visit **http://127.0.0.1:5000**. Flask does not automatically open the browser. SQLite is used locally in `instance/hierarchy.db`. Authentication is optional on localhost: set `APP_USERNAME`, `APP_PASSWORD`, and a stable random `SECRET_KEY` to enable it. `.env.example` lists the variables but is not automatically loaded.

## Render deployment

The existing Flask/Gunicorn/PostgreSQL setup remains compatible. To update an existing Render deployment, commit the changed files to its linked repository and deploy as usual. Keep `DATABASE_URL`, `SECRET_KEY`, `APP_USERNAME`, and `APP_PASSWORD` unchanged unless intentionally changing settings.

For a new installation, put this folder's **contents** at the Git repository root, connect it through **New → Blueprint**, and review `render.yaml` before creating resources. The Blueprint defines a **paid web service and paid PostgreSQL database**. Render supplies `DATABASE_URL`, generates `SECRET_KEY`, and asks for `APP_PASSWORD`. The default username is `admin`. No service is deployed by extracting this package.

| Setting | Value |
| --- | --- |
| Build command | `pip install -r requirements.txt` |
| Start command | `flask --app app init-db && gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 2 app:app` |
| Health check | `/health` |
| Database | PostgreSQL internal connection URL in `DATABASE_URL` |
| Login | `APP_USERNAME` and `APP_PASSWORD` |
| Session signing | Long, random, stable `SECRET_KEY` |

Set Root Directory if the app is in a repository subfolder. On Render, the app refuses to start without `DATABASE_URL`, `SECRET_KEY`, and `APP_PASSWORD`; session cookies use HTTPS. No browser CDN or JavaScript build step is required.

## Architecture and API

`domain.py` handles normalization, validation, and CSV/TSV mapping with iterative cycle detection. `app.py` stores the nodes as a JSON document through SQLAlchemy and commits a conditional revision update plus audit record in one transaction. Existing tables remain unchanged. Future actual table/schema changes should use a migration tool such as Alembic.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/state` | Current normalized nodes and revision |
| `PUT /api/state` | Save `{nodes, revision}` with conflict checking |
| `POST /api/import` | Preview `{csv, nodes, mode}`; `mode` is `merge` (API default) or `replace` |
| `POST /api/export` | Download `{nodes, format}` as `csv` or `json` |
| `GET /api/example.csv` | Download the six-column example |
| `GET /api/history` | Last 100 change records |
| `GET /health` | Database/initialization readiness |

JSON node fields: `id`, `code`, `name`, `parent_id` (null for roots), and `reltio_id` (reserved). Legacy `kind`, `city`, `state`, and `country` are accepted and preserved when present. JSON exports use schema version 2.

Mutations require the session CSRF token in `X-CSRF-Token`. The POC uses one configured shared login, so audit records identify that login, not individual people. A larger multiuser rollout should add SSO, user roles, and login rate limiting.

For a future Reltio adapter, map these IDs to actual entity IDs/crosswalks and hierarchy instances. Codes are descriptive, not entity identity. Moves require connection changes, while names/codes may require entity updates. Keep OAuth credentials on the Flask server. Reltio integration, effective-date/version management, and detecting out-of-app Reltio changes are not implemented.

Documentation:

- [Advanced Hierarchy Management APIs](https://docs.reltio.com/en/developer-resources/advanced-hierarchy-management-apis/advanced-hierarchy-management-apis)
- [Deploy Flask on Render](https://render.com/docs/deploy-flask)
- [Render Blueprint reference](https://render.com/docs/blueprint-spec)

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Tests cover authentication/CSRF, persisted moves and audit values, conflicts, six-column exports, replace/merge previews, reversed row order, leading-zero IDs, duplicate edges and codes, roots, metadata conflicts, quoted values, TSV/BOM, missing columns, cycles, trees deeper than Python's recursion limit, and upgrade compatibility with a version 1 database. Automated tests use SQLite; PostgreSQL on Render still needs deployment validation.

The optional browser test uses a temporary database and local server, without touching your saved hierarchy. Install its extra dependencies and run it with:

```powershell
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe tests/browser_smoke.py
```

It checks field edits, code search, root promotion, persistence, replacing a hierarchy, TSV imports, moving a subtree, cycle exclusion in the parent selector, drag and drop, add/delete, exact export headers, invalid import handling, discard, history, New hierarchy options and confirmation/cancel recovery, building a root and child from scratch, saving an empty hierarchy, and mobile layout. A custom browser path can be supplied with `--chromium`.
