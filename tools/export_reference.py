"""Export a static, read-only reference for the pinned protocol. No server or device."""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "protocol"
SPEC = ROOT / "docs" / "openapi.json"

if not (PROTOCOL / "reference.py").is_file():
    raise SystemExit("Missing protocol reference. Run git submodule update --init --recursive")
sys.path.insert(0, str(PROTOCOL))
try:
    import reference as ref
finally:
    sys.path.pop(0)


def record(**fields):
    return {"type": "object", "additionalProperties": False,
            "required": list(fields), "properties": fields}


def array(items):
    return {"type": "array", "minItems": 1, "items": items}


def component(name):
    return {"$ref": "#/components/schemas/" + name}


def reply_schema():
    """Inline the protocol's acyclic local definitions so the OAS needs no external files."""
    doc = ref.schema("reply")
    defs = doc.pop("$defs")
    doc.pop("$schema")

    def expand(item):
        if isinstance(item, list):
            return [expand(v) for v in item]
        if isinstance(item, dict):
            if "$ref" in item:
                return expand(defs[item["$ref"].removeprefix("#/$defs/")])
            return {k: expand(v) for k, v in item.items()}
        return item

    return expand(doc)


def openapi():
    string = {"type": "string"}
    positive = {"type": "integer", "minimum": 1}
    base = {"type": "string", "const": ref.BASE}
    op_name = {"type": "string", "enum": list(ref.OPERATIONS)}
    case_id = {"type": "string", "minLength": 1, "not": {"pattern": "[^A-Za-z0-9_-]"}}
    kind = {"type": "string", "enum": ["event", "reply"]}

    def read(operation_id, summary, response, parameter=None):
        result = {
            "operationId": operation_id, "summary": summary,
            "responses": {
                "200": {"description": "Static reference document",
                        "content": {"application/json": {"schema": component(response)}}},
            },
        }
        if parameter:
            name, shape = parameter
            result["parameters"] = [{"name": name, "in": "path", "required": True, "schema": shape}]
            result["responses"]["404"] = {"description": "No such reference document"}
        return {"get": result}

    schemas = {
        "Catalog": record(
            format={"type": "string", "const": ref.FORMAT}, base=base,
            operations=array(op_name),
            cases=array(record(id=case_id, description=string, events=positive)),
        ),
        "Operation": record(
            base=base, op=op_name, role=string,
            fields={"type": "object", "additionalProperties": string},
            example=record(case=case_id, step={**positive, "description": "One-based step number"}),
        ),
        "Trace": record(
            base=base, id=case_id, description=string,
            steps=array(record(
                line={**string, "description": "Original line without LF. May intentionally contain invalid JSON."},
                expected=component("Reply"),
            )),
        ),
        "Reply": reply_schema(),
        "SchemaDocument": {
            "type": "object", "required": ["$schema", "title"],
            "properties": {"$schema": {"const": ref.DRAFT}, "title": string},
            "additionalProperties": True,
        },
    }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Weftlark offline reference",
            "version": "1.0.0",
            "description": f"Read-only static documents for Weftlark {ref.BASE} base traces. "
                           "Examples contain no live state, authority or device operations.",
        },
        "servers": [{"url": ".", "description": "Directory containing the exported openapi.json"}],
        "paths": {
            "/catalog.json": read("getCatalog", "List base operations and trace IDs", "Catalog"),
            "/operations/{name}.json": read(
                "getOperation", "Look up role, fields and an example", "Operation", ("name", op_name)),
            "/cases/{id}.json": read(
                "getCase", "Read original lines and expected replies", "Trace", ("id", case_id)),
            "/schemas/{kind}.json": read(
                "getSchema", "Read a Draft 2020-12 structural schema", "SchemaDocument", ("kind", kind)),
        },
        "components": {"schemas": schemas},
    }


def check():
    ref.check()
    if not SPEC.is_file() or SPEC.read_bytes() != ref.encode(openapi()).encode():
        raise ValueError("Stale docs/openapi.json. Run python3 -B tools/export_reference.py --write")


def export(directory):
    """Only write known documents to a fresh directory. Never expose the checkout."""
    check()
    operations, cases = ref.examples()
    for name in (*operations, *cases):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError(f"unsupported path component {name!r}")
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "LICENSE").write_bytes((PROTOCOL / "LICENSE").read_bytes())
    (directory / "openapi.json").write_bytes(SPEC.read_bytes())
    (directory / "catalog.json").write_bytes((ref.ROOT / "catalog.json").read_bytes())
    schemas = directory / "schemas"
    schemas.mkdir()
    for kind in ("event", "reply"):
        (schemas / f"{kind}.json").write_bytes((ref.ROOT / f"{kind}.schema.json").read_bytes())
    for folder, entries in (("operations", operations), ("cases", cases)):
        path = directory / folder
        path.mkdir()
        for key, value in entries.items():
            (path / f"{key}.json").write_bytes(ref.encode(value).encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--output", type=Path, metavar="NEW_DIRECTORY", help="export the complete bundle")
    group.add_argument("--check", action="store_true", help="detect drift in both repositories")
    group.add_argument("--write", action="store_true", help="refresh docs/openapi.json")
    args = parser.parse_args()
    try:
        if args.write:
            ref.check()
            SPEC.write_bytes(ref.encode(openapi()).encode())
        elif args.check:
            check()
        else:
            export(args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
