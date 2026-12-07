# GRC legal metamodel

Local web explorer for two laws:

| Law | Units | Labels |
| --- | --- | --- |
| FADP / DSG and OPDo | `data/FADP_units_v26.yaml` | `data/FADP_labels_v3.yaml` |
| GDPR | `data/GDPR_units_v6.yaml` | `data/GDPR_labels_v3.yaml` |

The YAML files are left unchanged and read with `yaml.safe_load`. Each law has
two files: its units, and a labels file that explains the codes they use.

## Run the web app

The app reads the selected law's units and labels files when
`/api/model?law=FADP` or `/api/model?law=GDPR` is requested. To run
it in an environment with the project dependencies installed:

```sh
python -m uvicorn metamodel.app:app --host 0.0.0.0 --port 8000 --reload
```

Open **http://localhost:8000**. In VS Code, forward port **8000** if prompted.
To use the provided development container instead, install Docker Desktop and
the **Dev Containers** extension, open this folder, and run
**Dev Containers: Reopen in Container**. The container installs dependencies
from `pyproject.toml`.

## Explore the model

- **Law** is the first control. Choose **FADP / DSG** or **GDPR**; the diagram,
  table and every filter switch to that law's files. The choice is kept in the
  URL (`?law=GDPR`), so a refresh or a shared link opens the same law.
- The **Level**, **Layer**, **Concept** and **Test** filters list the codes from
  the law's labels file, in that file's order, with the number of units for each.
  Selecting a code shows its meaning from the labels file below the controls.
  A level includes its sub-levels, so choosing a chapter such as
  `SCOPE_OF_APPLICATION` shows the units of all its sections; the count next to
  each level includes them too. **Reset all filters** (after **Next**) puts the
  view, units per page, every filter, the search and the zoom back to their
  defaults; only the chosen law stays. It is greyed out when there is nothing
  to reset. Searches ignore leading and trailing spaces.
- Use **−**, **+** and **Fit** above the diagram to zoom between 25% and 300%;
  at a zoom above the box size, scroll the diagram area. The zoom is kept while
  you page through units.
- The **Labels** panel to the right of the diagram lists every category of
  the law's labels file (concepts, tests, relations, attributes, levels, layers,
  scope, overlap codes and more). Click a category to open or close it, search
  labels, or use **Open all/Close all**. **Show these units** on a level, layer,
  concept or test shows only those units (other filters are cleared first).
- Click a diagram unit or a table row to show that unit's labels at the top of
  the panel, each with its meaning. Its categories open and its entries are
  highlighted, and clicking a label jumps to it in the list. **Hide labels** (or
  ×) closes the panel so the diagram can use the full width; **Show labels**
  opens it again. The browser remembers your choice. On narrow screens the panel
  moves below the diagram.
- **Level hierarchy** displays the law's chapter hierarchy (29 levels for FADP,
  26 for GDPR) as a
  Mermaid diagram. It is shown at 50% width to fit more of the hierarchy in
  view; scroll the diagram area to move through it. Hover over or keyboard-focus
  a level to see its number, parent, meaning, matching-unit count, and up to eight
  matching units. Counts include sub-levels. Click a level to show its units in
  the **Units and relations** view.
- **Units and relations** groups matching units by `layer`. Choose 12, 24, or
  36 units per page and use **Previous/Next** to browse; edges are drawn only
  when both endpoints are on the current page. Box colors correspond to the
  layer legend, which updates with the page.
- Combine the filters, or search unit ID, provision, or summary. Hover over or
  keyboard-focus a diagram unit to preview its attributes and the label meaning
  of its level, layer, concept and test. Expand the
  unit's table row to inspect the full record.
- **Download Mermaid** saves the source for the currently selected diagram.
  **Download PNG** saves the currently displayed diagram as a 2× resolution
  image. Refresh the browser after editing the YAML to load the updated data.

Mermaid is loaded from jsDelivr, so browser internet access is required for
diagrams. The API and table are served locally; if Mermaid cannot load, the
unit table and Mermaid source text remain available.

## Extract Compliance Units

**Extract Compliance Units** (top right of the explorer, or
**http://localhost:8000/extract**) turns a new legal text into a model you can
explore like FADP and GDPR.

1. **Credentials.** Either sign in once with `ant auth login`, or copy
   `.env.example` to `.env` and set `ANTHROPIC_API_KEY=...`. `.env` is in
   `.gitignore`. Both are read on every run, so no restart is needed. The Claude
   API is billed to the Console organization, so it needs credits there.
2. **Extract.** Give the model a name, paste the legal text and your
   instructions (scope, addressees, language, …), or upload a PDF or text file.
   Claude (`claude-sonnet-5-5` by default) gets the whole of `data/Prompt_norm_to_excel_v2.md`
   as its instructions. It must answer in a fixed JSON format that allows only the
   prompt's codes. A whole law can take several minutes; reloading the page keeps
   the run.
3. **Check.** The result is shown as the workbook's sheets (Units, Relations,
   Attributes, Levels and Layers, Level structure, Overlaps, Labels, plus Review
   and Limits), with Claude's notes and the application's own checks (duplicate
   IDs, relations to missing units, unknown levels). Download the Excel workbook,
   the YAML file and the review workbook. All of them are built from the same
   answer, so they always match. Overlaps are computed from the relations.
4. **Approve.** The model is saved to `data/custom/<NAME>/` (the viewer files
   `units.yaml` and `labels.yaml`, the workbook, the YAML and the review) and opens
   in the explorer. It is listed under **My models** in the **Law** list, with the
   same filters, diagram and labels. **Delete this model** removes it.

Unapproved drafts are kept in `data/custom/.drafts/` (ignored by git) until you
approve or discard them. Optional settings in `.env`: `EXTRACT_MODEL` (`claude-sonnet-5-5` by default;
`claude-opus-5-5` is more careful and twice the price, `claude-haiku-5-5` is the
cheapest and weakest),
`EXTRACT_EFFORT` (default `high`) and `EXTRACT_MAX_TOKENS` (default 128000).

## Packages and isolation

- Python 3.12 runs in a Debian-based development container.
- `fastapi` serves the web UI and JSON model; `uvicorn[standard]` runs the server.
- `PyYAML` reads the source data.
- `anthropic` calls Claude for Extract Compliance Units; `openpyxl` writes the
  workbooks; `python-dotenv` reads `.env`; `python-multipart` receives uploads.
- The `dev` extra adds `pytest` and `httpx` for API checks.
- Mermaid **11.4.1** is a JavaScript library loaded in the browser from jsDelivr;
  it is not a Python package. This initial viewer needs no Node.js installation.
  Browser internet access is required for diagrams; the API and table are local.

Dependencies install inside Docker. The repository is mounted into the
container so source changes persist on the host. Dependency ranges are declared
in TOML; exact transitive versions are not locked yet. After changing dependencies,
run **Dev Containers: Rebuild Container**.

## Checks

Inside the container:

```sh
python -m pytest
```

## Interpretation

This is an explorer of the supplied model, not a legal reasoning engine. Edges
show explicit reference fields, including `applies_if_all`, `applies_if_any`,
`exception_to`, and `implements`. Relation types remain distinct; the UI does
not evaluate their legal logic. The global applicability gate mentioned in the
YAML comment (and the labels' `Gate` relation) is not expanded into synthetic
edges. The table contains all
matching units, including those outside the current diagram page. Unresolved
reference IDs, if present, remain in the API data.

## License

This project is licensed under the [MIT License](./LICENSE).
