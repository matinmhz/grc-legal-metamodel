"""Turn one extracted data set into every output, so all of them stay identical.

The data set is what Claude returns (see ``schema.EXTRACTION_SCHEMA``). From it this
module builds the sheets of the units workbook, the workbook itself, the YAML file of
the prompt, and the two files the viewer reads (units and labels).
"""

from __future__ import annotations

import io
import re
from collections import OrderedDict

import yaml
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .schema import ATTRIBUTES, CONCEPTS, LAYERS, LABEL_KINDS, RELATIONS, TESTS

# Overlap cell codes, from the prompt's "Overlaps" section.
OVERLAP_CODES = {
    "APPLIES_IF_ALL": "ALL",
    "APPLIES_IF_ANY": "ANY",
    "EXCEPTION_TO": "EXC",
    "ALTERNATIVE_TO": "ALT",
    "CITES": "CIT",
}

# Meanings from the prompt, used when Claude's labels leave a used code out, so the
# viewer can always explain every code it shows.
DEFAULT_MEANINGS = {
    "concepts": {
        "REQUIREMENT": "A rule the company must follow, a condition for it to apply, or an exception to it.",
        "CONTROL_NAMED": "A control mechanism named or described in the law.",
        "CONTROL_DEDUCED": "A control the law does not name, derived from a duty it helps to meet.",
        "RISK": "A risk named in the law, or a fine.",
        "CRITERION": "A factor the law lists for an assessment.",
        "LEGAL_EFFECT": "A legal effect the law attaches to a fact or a violation.",
        "FACT": "A situation or event stated in the law that switches a rule on.",
        "ROLE": "A person or body that is accountable or must be named.",
        "ISSUE": "An event that triggers duties.",
        "EVIDENCE": "A document or record that an auditor can inspect.",
        "DEFINITION": "A legal term the law defines. It orders nothing.",
    },
    "tests": {
        "BOOLEAN": "Yes or no, found from facts such as a date, a number or a document.",
        "PARTLY": "Part is a fact, part needs a judgment.",
        "ASSESSMENT": "The answer needs a judgment.",
        "UNDEFINED": "The law gives no fixed value.",
        "NONE": "Not a test for the company; the unit states a consequence.",
    },
    "relations": {
        "APPLIES_IF_ALL": "The unit applies only if all the To units are true.",
        "APPLIES_IF_ANY": "The unit applies if at least one To unit is true.",
        "EXCEPTION_TO": "If the From unit is true, the To unit does not apply.",
        "ALTERNATIVE_TO": "Another way to meet the same condition; one is enough.",
        "PART_OF": "The From unit is a content element or feature of the To unit.",
        "INPUT_TO": "A factor taken into account in the To unit.",
        "EXAMPLE_OF": "A case the law lists with 'in particular'.",
        "LIMITS": "The From unit narrows or qualifies the To unit.",
        "CITES": "The text of the From unit expressly refers to the To unit.",
        "SANCTIONED_BY": "A breach of the From unit is sanctioned by the To unit (a fine unit).",
        "SERVES": "The From unit serves the To unit.",
        "EVIDENCES": "The From unit evidences the To unit.",
        "LEADS_TO": "The From unit leads to the To unit.",
        "IMPLEMENTS": "An ordinance unit implements the statute unit.",
    },
    "layers": {
        "CORE": "Requirement that stands by itself.",
        "PROPERTY": "Requirement that is a part, example or qualification of another (PART_OF, EXAMPLE_OF, LIMITS).",
        "EXCEPTION": "Requirement that is an exception or alternative to another (EXCEPTION_TO, ALTERNATIVE_TO).",
        "IMPLEMENTATION": "Requirement that implements a unit of another act (IMPLEMENTS).",
        "CONDITION": "Definition, fact, role or event that switches a rule on.",
        "ASSESSMENT": "Risk or criterion used in an assessment.",
        "CONTROL": "Control mechanism, named in the law or deduced.",
        "EVIDENCE": "Record that documents a requirement or a control.",
        "CONSEQUENCE": "Legal effect, or fine.",
    },
    "overlap_codes": {
        "ALL": "Relation APPLIES_IF_ALL: the unit is a condition that must be met.",
        "ANY": "Relation APPLIES_IF_ANY: the unit is one of several alternative conditions.",
        "EXC": "Relation EXCEPTION_TO: the unit is an exception to a rule of the article.",
        "ALT": "Relation ALTERNATIVE_TO: the unit is an alternative to a rule of the article.",
        "CIT": "Relation CITES: a rule of the article refers to the unit.",
    },
}
# Labels kind -> viewer labels group.
KIND_GROUPS = {
    "column": "columns", "concept": "concepts", "test": "tests", "relation": "relations",
    "attribute": "attributes", "level": "levels", "layer": "layers", "scope": "scope",
}
assert set(KIND_GROUPS) == set(LABEL_KINDS)


def _clean(value):
    return value.strip() if isinstance(value, str) else value


def normalize(data: dict) -> dict:
    """Trim strings and drop empty values so every output sees the same data."""
    law = {k: _clean(v) for k, v in data.get("law", {}).items()}
    law["code"] = re.sub(r"[^A-Za-z0-9_]", "", law.get("code") or "LAW").upper() or "LAW"
    out = {"law": law}
    # Rows without these fields cannot be placed anywhere, so they are left out.
    needed = {"levels": ("level",), "units": ("id",), "attributes": ("unit", "attribute", "value"),
              "relations": ("from", "relation", "to"), "labels": ("term", "kind")}
    for key in ("levels", "units", "attributes", "relations", "labels", "review", "limits"):
        rows = []
        for row in data.get(key, []) or []:
            row = {k: _clean(v) for k, v in row.items()}
            row = {k: v for k, v in row.items() if v not in ("", None) or k == "parent"}
            if all(row.get(field) for field in needed.get(key, ())):
                rows.append(row)
        out[key] = rows
    out["reply"] = _clean(data.get("reply") or "")
    return out


# ---- Checks (prompt "Review", step 3) -------------------------------------

def validate(data: dict) -> list[dict]:
    """Return problems found in the data set; each is {"type": ERROR|WARNING, "message"}."""
    problems = []
    def add(kind, message):
        problems.append({"type": kind, "message": message})

    ids = [u["id"] for u in data["units"]]
    seen, dupes = set(), set()
    for unit_id in ids:
        (dupes if unit_id in seen else seen).add(unit_id)
    for unit_id in sorted(dupes):
        add("ERROR", f"Unit ID {unit_id} appears more than once; only the first is kept on approval.")
    levels = {lvl["level"] for lvl in data["levels"]}
    for lvl in data["levels"]:
        if lvl.get("parent") and lvl["parent"] not in levels:
            add("WARNING", f"Level {lvl['level']} has parent {lvl['parent']}, which is not in the level structure.")
    for unit in data["units"]:
        if unit.get("level") not in levels:
            add("WARNING", f"Unit {unit['id']} is in level {unit.get('level')}, which is not in the level structure.")
        for field, allowed in (("concept", CONCEPTS), ("test", TESTS), ("layer", LAYERS)):
            if unit.get(field) not in allowed:
                add("ERROR", f"Unit {unit['id']} has {field} {unit.get(field)}, which is not an allowed value.")
    for rel in data["relations"]:
        for end in ("from", "to"):
            if rel[end] not in seen:
                add("ERROR", f"Relation {rel['from']} {rel['relation']} {rel['to']}: {rel[end]} is not a unit; it is dropped on approval.")
    for attr in data["attributes"]:
        if attr["unit"] not in seen:
            add("WARNING", f"Attribute {attr['attribute']} is set on {attr['unit']}, which is not a unit.")
    if not data["units"]:
        add("ERROR", "No units were extracted.")
    return problems


# ---- Derived data --------------------------------------------------------

def article_of(unit_id: str, code: str) -> str:
    """Article a unit belongs to: LAW-13-2-a -> LAW-13; FACT-13-1 counts under LAW-13."""
    parts = unit_id.split("-")
    prefix = code if parts[0] == "FACT" else parts[0]
    return f"{prefix}-{parts[1]}" if len(parts) > 1 else unit_id


def overlaps(data: dict) -> list[dict]:
    """Units used by rules of two or more articles, computed from the relations."""
    code = data["law"]["code"]
    excluded = set(data["law"].get("overlap_excluded_articles") or [])
    usage: dict[str, OrderedDict] = {}
    for rel in data["relations"]:
        cell = OVERLAP_CODES.get(rel["relation"])
        if not cell:
            continue
        article = article_of(rel["from"], code)
        if article in excluded:
            continue
        cells = usage.setdefault(rel["to"], OrderedDict())
        if cell not in cells.get(article, "").split(", "):
            cells[article] = f"{cells[article]}, {cell}" if article in cells else cell
    order = {u["id"]: i for i, u in enumerate(data["units"])}
    return [
        {"unit": unit, "articles": dict(cells)}
        for unit, cells in sorted(usage.items(), key=lambda item: order.get(item[0], len(order)))
        if len(cells) >= 2
    ]


# ---- Workbook sheets -----------------------------------------------------

def sheets(data: dict) -> "OrderedDict[str, dict]":
    """Workbook sheets as {name: {"columns": [...], "rows": [[...]]}}, in prompt order."""
    result = OrderedDict()
    units = data["units"]
    result["Units"] = {
        "columns": ["Unit", "Provision", "Summary", "Concept", "Test"],
        "rows": [[u["id"], u.get("provision", ""), u.get("summary", ""), u.get("concept", ""), u.get("test", "")] for u in units],
    }
    result["Relations"] = {
        "columns": ["From", "Relation", "To"],
        "rows": [[r["from"], r["relation"], r["to"]] for r in data["relations"]],
    }
    result["Attributes"] = {
        "columns": ["Unit", "Attribute", "Value"],
        "rows": [[a["unit"], a["attribute"], a["value"]] for a in data["attributes"]],
    }
    result["Levels and Layers"] = {
        "columns": ["Unit", "Level", "Layer"],
        "rows": [[u["id"], u.get("level", ""), u.get("layer", "")] for u in units],
    }
    result["Level structure"] = {
        "columns": ["Level", "Number", "Parent level"],
        "rows": [[lvl["level"], lvl.get("number", ""), lvl.get("parent") or ""] for lvl in data["levels"]],
    }
    shared = overlaps(data)
    articles = list(OrderedDict.fromkeys(a for row in shared for a in row["articles"]))
    result["Overlaps"] = {
        "columns": ["Unit", *articles],
        "rows": [[row["unit"], *(row["articles"].get(a, "") for a in articles)] for row in shared],
    }
    law = data["law"]
    scope_rows = []
    if law.get("scope_articles"):
        scope_rows.append(["Articles covered", "scope", ", ".join(law["scope_articles"]), law.get("reference", "")])
    for item in law.get("not_covered") or []:
        scope_rows.append([item.get("provision", ""), "scope", f"Not covered: {item.get('reason', '')}", ""])
    result["Labels"] = {
        "columns": ["Term", "Kind", "Definition", "Source"],
        "rows": [[lab["term"], lab["kind"], lab.get("definition", ""), lab.get("source", "")] for lab in data["labels"]] + scope_rows,
    }
    return result


def review_sheets(data: dict, problems: list[dict]) -> "OrderedDict[str, dict]":
    """Sheets of the separate review workbook: findings (Claude's and the checks') and limits."""
    rows = []
    for i, item in enumerate(data["review"], 1):
        rows.append([i, item.get("units", ""), item.get("provision", ""), item.get("finding", ""), item.get("type", ""),
                     item.get("verdict", ""), item.get("proposed_fix", ""), item.get("status", ""), item.get("source", "")])
    for problem in problems:
        rows.append([len(rows) + 1, "", "", problem["message"], problem["type"] if problem["type"] == "ERROR" else "CONSISTENCY",
                     "Found by the application check", "", "OPEN", "Application check"])
    return OrderedDict([
        ("Review", {"columns": ["No.", "Unit(s)", "Provision", "Finding", "Type", "Verdict", "Proposed fix", "Status", "Source"], "rows": rows}),
        ("Limits", {"columns": ["Area", "Limit", "Effect", "What would reduce it", "Source"],
                    "rows": [[x.get("area", ""), x.get("limit", ""), x.get("effect", ""), x.get("what_would_reduce_it", ""), x.get("source", "")]
                             for x in data["limits"]]}),
    ])


WRAP_COLUMNS = {"Summary", "Definition", "Finding", "Verdict", "Proposed fix", "Limit", "Effect", "What would reduce it"}


def workbook_bytes(book: "OrderedDict[str, dict]") -> bytes:
    """Write sheets with the prompt's style: Arial 10, navy bold header, frozen row, filters."""
    wb = Workbook()
    wb.remove(wb.active)
    font = Font(name="Arial", size=10)
    head_font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="1F3A5F")
    for name, sheet in book.items():
        ws = wb.create_sheet(name[:31])
        ws.append(sheet["columns"])
        for row in sheet["rows"]:
            ws.append(row)
        for cell in ws[1]:
            cell.font, cell.fill = head_font, head_fill
            cell.alignment = Alignment(vertical="top")
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.font = font
                cell.alignment = Alignment(vertical="top", wrap_text=sheet["columns"][cell.column - 1] in WRAP_COLUMNS)
        for index, column in enumerate(sheet["columns"], 1):
            longest = max([len(str(column))] + [len(str(r[index - 1])) for r in sheet["rows"]])
            ws.column_dimensions[get_column_letter(index)].width = 60 if column in WRAP_COLUMNS else min(max(10, longest + 2), 45)
        ws.freeze_panes = "A2"
        if sheet["columns"]:
            ws.auto_filter.ref = ws.dimensions
    stream = io.BytesIO()
    wb.save(stream)
    return stream.getvalue()


# ---- YAML outputs --------------------------------------------------------

class _Dumper(yaml.SafeDumper):
    pass


def _dump(value) -> str:
    return yaml.dump(value, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=120, indent=2)


def prompt_yaml(data: dict) -> str:
    """The YAML file described in the prompt: law, levels, units, relations, overlaps, labels."""
    law = data["law"]
    scope = {k: v for k, v in {
        "articles": law.get("scope_articles"),
        "addressees": law.get("addressees"),
        "not_covered": law.get("not_covered"),
    }.items() if v}
    law_out = {k: law[k] for k in ("code", "title", "reference", "version", "language") if law.get(k)}
    if scope:
        law_out["scope"] = scope
    attrs: dict[str, OrderedDict] = {}
    for a in data["attributes"]:
        attrs.setdefault(a["unit"], OrderedDict()).setdefault(a["attribute"], []).append(a["value"])
    units = []
    for u in data["units"]:
        item = {k: u[k] for k in ("id", "provision", "summary", "concept", "test", "level", "layer") if u.get(k)}
        if u["id"] in attrs:
            item["attributes"] = dict(attrs[u["id"]])
        units.append(item)
    out = {
        "law": law_out,
        "levels": [{"level": lvl["level"], "number": lvl.get("number", ""), "parent": lvl.get("parent") or None} for lvl in data["levels"]],
        "units": units,
        "relations": [{"from": r["from"], "relation": r["relation"], "to": r["to"]} for r in data["relations"]],
        "overlaps": overlaps(data),
        "labels": [{k: lab[k] for k in ("term", "kind", "definition", "source") if lab.get(k)} for lab in data["labels"]],
    }
    return _dump(out)


def viewer_files(data: dict) -> tuple[dict, dict]:
    """The units and labels documents in the shape of data/*_units_*.yaml and *_labels_*.yaml."""
    seen, units = set(), []
    for u in data["units"]:
        if u["id"] in seen:
            continue
        seen.add(u["id"])
        units.append(OrderedDict((k, u[k]) for k in ("id", "provision", "summary", "concept", "test", "level", "layer") if u.get(k)))
    by_id = {u["id"]: u for u in units}
    for a in data["attributes"]:
        unit = by_id.get(a["unit"])
        if unit is None:
            continue
        field = a["attribute"].lower()
        if field not in unit:
            unit[field] = a["value"]
        else:
            existing = unit[field] if isinstance(unit[field], list) else [unit[field]]
            unit[field] = existing + [a["value"]]
    for r in data["relations"]:
        if r["from"] in by_id and r["to"] in by_id:
            targets = by_id[r["from"]].setdefault(r["relation"].lower(), [])
            if r["to"] not in targets:
                targets.append(r["to"])
    levels = [OrderedDict([("level", lvl["level"]), ("number", str(lvl.get("number", "")))] +
                          ([("parent", lvl["parent"])] if lvl.get("parent") else [])) for lvl in data["levels"]]
    known_levels = {lvl["level"] for lvl in levels}
    for unit in units:
        if unit.get("level") and unit["level"] not in known_levels:
            known_levels.add(unit["level"])
            levels.append(OrderedDict([("level", unit["level"]), ("number", "?")]))

    labels: dict[str, OrderedDict] = OrderedDict((g, OrderedDict()) for g in KIND_GROUPS.values())
    for lab in data["labels"]:
        group = KIND_GROUPS.get(lab["kind"])
        if not group:
            continue
        term = lab["term"].upper() if group in ("concepts", "tests", "relations", "attributes", "layers") else lab["term"]
        entry = OrderedDict([("type", lab["kind"].capitalize()), ("meaning", lab.get("definition", ""))])
        if lab.get("source"):
            entry["source"] = lab["source"]
        labels[group][term] = entry
    law = data["law"]
    if law.get("scope_articles"):
        labels["scope"].setdefault("Provisions covered", OrderedDict(
            [("type", "Scope"), ("meaning", ", ".join(law["scope_articles"])), ("source", law.get("reference", "") or law.get("title", ""))]))
    if law.get("not_covered"):
        labels["scope"].setdefault("Provisions not covered", OrderedDict(
            [("type", "Scope"), ("meaning", "; ".join(f"{x.get('provision', '')} ({x.get('reason', '')})" for x in law["not_covered"]))]))

    def ensure(group, code, kind):
        if code and code not in labels[group]:
            labels[group][code] = OrderedDict([("type", kind), ("meaning", DEFAULT_MEANINGS.get(group, {}).get(code, ""))])
    for unit in units:
        ensure("concepts", unit.get("concept"), "Concept")
        ensure("tests", unit.get("test"), "Test")
        ensure("layers", unit.get("layer"), "Layer")
    for relation in RELATIONS:
        if any(relation.lower() in u for u in units):
            ensure("relations", relation, "Relation")
    for attribute in ATTRIBUTES:
        if any(attribute.lower() in u for u in units):
            ensure("attributes", attribute, "Attribute")
    # The viewer lists levels in the labels' order, so follow the level structure.
    level_labels = OrderedDict()
    for lvl in levels:
        level_labels[lvl["level"]] = labels["levels"].get(lvl["level"]) or OrderedDict([("type", "Level"), ("meaning", "")])
    labels["levels"] = level_labels
    if overlaps(data):
        labels["overlap_codes"] = OrderedDict((c, OrderedDict([("type", "Overlap code"), ("meaning", m)])) for c, m in DEFAULT_MEANINGS["overlap_codes"].items())
    labels = OrderedDict((g, e) for g, e in labels.items() if e)

    plain = lambda value: {k: plain(v) for k, v in value.items()} if isinstance(value, dict) else value
    return {"units": [dict(u) for u in units], "levels": [dict(l) for l in levels]}, plain(labels)


def viewer_yaml(data: dict) -> tuple[str, str]:
    units_doc, labels_doc = viewer_files(data)
    header = f"# Generated from {data['law']['code']}_units_v1.xlsx by the Extract Compliance Units feature.\n"
    return header + _dump(units_doc), header + _dump(labels_doc)
