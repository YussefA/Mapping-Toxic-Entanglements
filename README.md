# Mapping Toxic Entanglements: kepone map

A public map of kepone (chlordecone) itineraries, built from the project's Google Sheet.

**Map:** `https://<owner>.github.io/<repo-name>/` *(replace with the real link after setup)*

## How it works

```
Página1 tab  →  GitHub workflow  →  Neo4j graph  →  public map (GitHub Pages)
(researchers)    (click Run)        (knowledge base)  (anyone with the link)
```

1. Researchers add rows to the **Página1** tab of the Google Sheet.
2. Someone clicks **Run workflow** on this repository's **Actions** tab. It also runs by itself every night.
3. The workflow reads the sheet and checks every row. It looks up any new place names and adds them to the **Places** tab, updates the Neo4j graph, and publishes the map.
4. A few minutes later the map link shows the new data.

If something in the sheet needs fixing, the run stops, names the row, and leaves the public map unchanged.

**For everyday use, read the team guide.** This README covers the one-time setup.

## What's in this folder

| Path | What it is |
|---|---|
| `config.json` | Which Google Sheet and tabs to read. Edit this if the sheet changes. |
| `scripts/publish.py` | The whole pipeline: sheet → checks → places → graph → map files |
| `scripts/pagina1.py` | Reads Página1's columns and date styles |
| `scripts/places.py` | Looks up place names (OpenStreetMap) and remembers them in the Places tab |
| `scripts/graph.py` | Keeps the Neo4j graph in step with the sheet |
| `scripts/map_files.py` | Builds the public map data and blocks private fields |
| `scripts/validate_sheet.py`, `scripts/mte_column_guide.csv` | Allowed values and checks for each column |
| `frontend/index.html` | The map page (MapLibre) |
| `files/` | PDFs that may be published (see `files/README.md`) |
| `.github/workflows/publish-map.yml` | The "Publish map" workflow |

## One-time setup

Do this once, from the accounts that will own the project long-term (the PI's or a shared lab account), not a personal student account.

### 1. Put this folder on GitHub

1. Sign in to GitHub with the project's account. A GitHub organization is best, because several people can manage it.
2. Click **+ → New repository**. Name it (e.g. `kepone-map`) and choose **Public**. GitHub Pages is free only for public repositories. Nothing private is in this code: no passwords, no sheet data.
3. On the new repository's page, click **uploading an existing file**. Drag in **everything inside** this folder.
   - **On a Mac:** the `.github` folder is hidden. In Finder, press **Cmd + Shift + .** to show hidden files, then drag it in too. Without it there's no workflow.
4. Click **Commit changes**.

### 2. Let GitHub read the sheet (Google service account)

A service account is a robot Google account that the workflow uses to read the sheet.

1. Go to <https://console.cloud.google.com>, sign in, and create a new project (e.g. `mte-map`). **No billing account is needed. Don't add one.**
2. Open **APIs & Services → Library**, search for **Google Sheets API**, and click **Enable**.
3. Open **APIs & Services → Credentials → Create credentials → Service account**. Name it `mte-map` and click **Done** (skip the optional steps).
4. Click the new service account, then **Keys → Add key → Create new key → JSON**. A `.json` file downloads.
   - If Google says key creation is disabled, your organization blocks it. Create the Cloud project with a non-university Google account instead.
5. Open the `.json` file in TextEdit and copy the `client_email` value (it looks like `mte-map@….iam.gserviceaccount.com`).
6. In the Google Sheet, click **Share** and paste that email. Give it **Editor** access, because it needs to add rows to the Places tab. Untick "Notify people".

Keep the `.json` file private. It is a password. Don't email it or put it in the repository.

### 3. Add the passwords to GitHub

In the repository: **Settings → Secrets and variables → Actions → New repository secret**. Add these four:

| Name | Value |
|---|---|
| `GOOGLE_SERVICE_ACCOUNT_JSON` | The **entire contents** of the `.json` key file (open it, select all, copy, paste) |
| `NEO4J_URI` | From the Neo4j Aura console, e.g. `neo4j+s://xxxxxxxx.databases.neo4j.io` |
| `NEO4J_USERNAME` | Usually `neo4j` |
| `NEO4J_PASSWORD` | The Aura database password |

Once the `.json` file is saved as a secret, you can delete your downloaded copy.

The Neo4j secrets are optional. Without them, or if the database is paused, the map is still built straight from the sheet, and the run shows a warning that the graph wasn't updated.

### 4. Turn on GitHub Pages

**Settings → Pages → Build and deployment → Source: GitHub Actions.**

### 5. First run

1. Open the **Actions** tab. If GitHub asks, click **I understand my workflows, go ahead and enable them**.
2. Click **Publish map → Run workflow → Run workflow**.
3. Wait for the green check (2–4 minutes). Click the run: the summary shows the map link.
4. Paste the map link at the top of this README and in a cell at the top of the sheet.

### 6. Hand it over

- **Repository:** Settings → Collaborators (or the organization's members). Give the team **Write** access, which is what they need to click Run workflow.
- **Google Sheet:** share it with the team. Make sure the PI or the lab account is the **owner**.
- **Neo4j Aura:** the database should belong to the project account, or share the login through a password manager.
- **Old tools in the sheet:** the tabs `Data (template)`, `Suggestions` and `Lists`, and the "MTE" menu under Extensions → Apps Script, belong to an earlier version and aren't used any more. Delete them or hide them to avoid confusion.

## Good to know

- **The nightly run** keeps the map up to date and the free Neo4j database awake. GitHub pauses scheduled runs in a repository with no changes for 60 days, and it sends an email when it does. Click **Enable workflow** on the Actions tab to resume.
- **If Neo4j is paused** (the free tier pauses when unused), open <https://console.neo4j.io> and click **Resume**. The graph can always be rebuilt from the sheet.
- **Place lookups** use OpenStreetMap's free Nominatim service. Each new place is looked up once and saved in the Places tab.
- **Privacy:** only whitelisted fields are published. Notes and "entered by" are never published, and a run fails rather than publish them. Página1 has no "Contains PII" column, so every row is treated as a public record. Only public records belong in Página1. Documents with personal information go through the separate local scrubber first.

## Trying it on your own computer (optional)

```
pip install -r requirements.txt
python scripts/publish.py --csv Pagina1.csv --no-graph
python -m http.server -d site 8000
```

Then open <http://localhost:8000>. `Pagina1.csv` is the Página1 tab downloaded as CSV. New places are saved in `places.csv`.
