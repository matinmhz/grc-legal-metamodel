"""JSON schema of the data set Claude returns, built from the prompt's allowed values.

Structured outputs guarantee the reply matches this schema, so codes outside the
prompt's lists cannot come back. Every object needs ``additionalProperties: false``,
which is why attributes are rows (unit, attribute, value) as on the Attributes sheet.
"""

CONCEPTS = ["REQUIREMENT", "CONTROL_NAMED", "CONTROL_DEDUCED", "RISK", "CRITERION",
            "LEGAL_EFFECT", "FACT", "ROLE", "ISSUE", "EVIDENCE", "DEFINITION"]
TESTS = ["BOOLEAN", "PARTLY", "ASSESSMENT", "UNDEFINED", "NONE"]
LAYERS = ["CORE", "PROPERTY", "EXCEPTION", "IMPLEMENTATION", "CONDITION",
          "ASSESSMENT", "CONTROL", "EVIDENCE", "CONSEQUENCE"]
RELATIONS = ["APPLIES_IF_ALL", "APPLIES_IF_ANY", "EXCEPTION_TO", "ALTERNATIVE_TO", "PART_OF",
             "INPUT_TO", "EXAMPLE_OF", "LIMITS", "CITES", "SANCTIONED_BY",
             "SERVES", "EVIDENCES", "LEADS_TO", "IMPLEMENTS"]
ATTRIBUTES = ["ADDRESSEE", "DEADLINE", "DEADLINE_START", "THRESHOLD", "MAX_AMOUNT", "FORM",
              "TRIGGER", "RETENTION_MIN", "RETENTION_START", "REFERENCE_DATE", "FAULT", "PROSECUTION"]
LABEL_KINDS = ["column", "concept", "test", "relation", "attribute", "level", "layer", "scope"]
REVIEW_TYPES = ["ERROR", "GAP", "CONSISTENCY", "OPEN"]


def _obj(properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties) if required is None else required,
        "additionalProperties": False,
    }


STR = {"type": "string"}
STR_LIST = {"type": "array", "items": STR}

EXTRACTION_SCHEMA = _obj({
    "law": _obj({
        "code": {"type": "string", "description": "Prefix used in every unit ID, e.g. FADP."},
        "title": STR,
        "reference": STR,
        "version": STR,
        "language": STR,
        "scope_articles": STR_LIST,
        "addressees": STR_LIST,
        "not_covered": {"type": "array", "items": _obj({"provision": STR, "reason": STR})},
        "overlap_excluded_articles": {
            "type": "array", "items": STR,
            "description": "Article keys (CODE-number, e.g. LAW-2) of the scope and definitions articles, "
                           "whose uses are not counted in Overlaps.",
        },
    }),
    "levels": {"type": "array", "items": _obj({
        "level": STR,
        "number": STR,
        "parent": {"anyOf": [STR, {"type": "null"}]},
    })},
    "units": {"type": "array", "items": _obj({
        "id": STR,
        "provision": STR,
        "summary": STR,
        "concept": {"type": "string", "enum": CONCEPTS},
        "test": {"type": "string", "enum": TESTS},
        "level": STR,
        "layer": {"type": "string", "enum": LAYERS},
    })},
    "attributes": {"type": "array", "items": _obj({
        "unit": STR,
        "attribute": {"type": "string", "enum": ATTRIBUTES},
        "value": STR,
    })},
    "relations": {"type": "array", "items": _obj({
        "from": STR,
        "relation": {"type": "string", "enum": RELATIONS},
        "to": STR,
    })},
    "labels": {"type": "array", "items": _obj({
        "term": STR,
        "kind": {"type": "string", "enum": LABEL_KINDS},
        "definition": STR,
        "source": STR,
    })},
    "review": {"type": "array", "items": _obj({
        "units": STR,
        "provision": STR,
        "finding": STR,
        "type": {"type": "string", "enum": REVIEW_TYPES},
        "verdict": STR,
        "proposed_fix": STR,
        "status": {"type": "string", "enum": ["APPLIED", "OPEN"]},
        "source": STR,
    })},
    "limits": {"type": "array", "items": _obj({
        "area": STR,
        "limit": STR,
        "effect": STR,
        "what_would_reduce_it": STR,
        "source": STR,
    })},
    "reply": {
        "type": "string",
        "description": "The short reply to the user: what was done, corrected, needs a decision, and the limits.",
    },
})
