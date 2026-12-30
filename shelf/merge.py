"""Derive canonical column values from field-level assertions.

catalog.v_current_assertion picks, per (entity, field), the value from the
most trusted source (meta.source.trust_rank; a user's manual correction
always wins). This module writes those winners into the entity tables, so
the app reads plain columns while the full provenance stays queryable.
"""
from __future__ import annotations

import json

# entity_type -> (table, key column, {field: (column, sql type)})
FIELDS = {
    "work": ("catalog.work", "work_id", {
        "title": ("title", "text"),
        "original_title": ("original_title", "text"),
        "first_published_year": ("first_published_year", "smallint"),
        "original_language": ("original_language", "text"),
        "description": ("description", "text"),
    }),
    "edition": ("catalog.edition", "edition_id", {
        "title": ("title", "text"), "publisher": ("publisher", "text"), "language": ("language", "text"),
        "num_pages": ("num_pages", "integer"), "pub_year": ("pub_year", "smallint"),
    }),
    "author": ("catalog.author", "author_id", {"name": ("name", "text")}),
}


def apply_canonical(conn, entity_type: str | None = None, entity_id: int | None = None,
                    commit: bool = True) -> int:
    changed = 0
    for etype, (table, key, fields) in FIELDS.items():
        if entity_type and etype != entity_type:
            continue
        for field, (col, typ) in fields.items():
            extra = "AND a.entity_id = %(id)s" if entity_id is not None else ""
            touch = ", updated_at = now()" if etype == "work" else ""
            cur = conn.execute(f"""
                UPDATE {table} t SET {col} = (a.value #>> '{{}}')::{typ} {touch}
                FROM catalog.v_current_assertion a
                WHERE a.entity_type = %(etype)s AND a.field = %(field)s AND a.entity_id = t.{key} {extra}
                  AND t.{col} IS DISTINCT FROM (a.value #>> '{{}}')::{typ}""",
                {"etype": etype, "field": field, "id": entity_id})
            changed += cur.rowcount
    if commit:
        conn.commit()
    return changed


def assert_fields(conn, entity_type: str, entity_id: int, values: dict, source_id: str,
                  batch_id: int | None = None) -> None:
    """Record what a source says about an entity (None values are skipped)."""
    rows = [(entity_type, entity_id, k, json.dumps(v), source_id, batch_id)
            for k, v in values.items() if v not in (None, "", [])]
    with conn.cursor() as cur:
        cur.executemany("""
            INSERT INTO catalog.assertion (entity_type, entity_id, field, value, source_id, batch_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (entity_type, entity_id, field, source_id)
            DO UPDATE SET value = EXCLUDED.value, batch_id = EXCLUDED.batch_id, retrieved_at = now()""", rows)


def add_external_id(conn, entity_type: str, entity_id: int, id_type: str, value: str | None,
                    source_id: str) -> bool:
    """Link an identifier to an entity. Returns False if the id already belongs to another entity."""
    if not value:
        return False
    row = conn.execute("""
        INSERT INTO catalog.external_id (entity_type, entity_id, id_type, value, source_id)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (entity_type, id_type, value) DO UPDATE SET source_id = catalog.external_id.source_id
        RETURNING entity_id""", (entity_type, entity_id, id_type, value, source_id)).fetchone()
    return row["entity_id"] == entity_id


def coerce(entity_type: str, field: str, raw: str) -> str | int:
    """Turn form input into the JSON value a source would assert for this field."""
    if field not in FIELDS[entity_type][2]:
        raise ValueError(f"{entity_type}.{field} is not a curated field")
    typ = FIELDS[entity_type][2][field][1]
    raw = raw.strip()
    if not raw:
        raise ValueError("empty value: remove the correction instead")
    if typ in ("smallint", "integer"):
        return int(raw)
    return raw


def user_correction(conn, entity_type: str, entity_id: int, field: str, raw: str) -> None:
    """A manual correction is just the most trusted source (trust_rank 0): it is
    stored as an assertion, so the values it overrides stay visible and it can
    be withdrawn later."""
    value = coerce(entity_type, field, raw)
    with conn.transaction():
        assert_fields(conn, entity_type, entity_id, {field: value}, "user")
        apply_canonical(conn, entity_type, entity_id, commit=False)


def withdraw_user_correction(conn, entity_type: str, entity_id: int, field: str) -> None:
    """Remove a manual correction; the next most trusted source wins again."""
    with conn.transaction():
        conn.execute("""DELETE FROM catalog.assertion WHERE entity_type = %s AND entity_id = %s
                        AND field = %s AND source_id = 'user'""", (entity_type, entity_id, field))
        apply_canonical(conn, entity_type, entity_id, commit=False)
