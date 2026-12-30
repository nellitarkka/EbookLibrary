"""Data-quality checks across layers. Results are stored in
meta.quality_result so quality can be tracked over loads/time.

Each check is (name, layer, SQL returning one number, threshold, direction):
direction 'max' -> value must be <= threshold, 'min' -> value must be >= threshold.
Percentages are 0..100.
"""
from __future__ import annotations

import uuid

PCT = "round(100.0 * {num} / nullif({den}, 0), 2)"

CHECKS = [
    # --- staging: what did the source give us? -----------------------------------------
    ("book_isbn_valid_pct", "staging",
     PCT.format(num="count(*) FILTER (WHERE isbn_status IN ('valid13','valid10'))", den="count(*)")
     + " FROM staging.gr_book", 30, "min", "share of editions with a usable ISBN"),
    ("book_isbn_invalid_count", "staging",
     "count(*) FROM staging.gr_book WHERE isbn_status = 'invalid'", 0, "max",
     "ISBN present but failing checksum"),
    ("book_without_work_count", "staging",
     "count(*) FROM staging.gr_book WHERE work_id IS NULL", 0, "max", "editions that cannot be grouped"),
    ("book_description_missing_pct", "staging",
     PCT.format(num="count(*) FILTER (WHERE description IS NULL)", den="count(*)") + " FROM staging.gr_book",
     50, "max", "editions without description (hurts embeddings)"),
    ("author_reference_missing_count", "staging",
     """count(DISTINCT (a->>'author_id')) FROM staging.gr_book b,
        jsonb_array_elements(coalesce(b.authors,'[]')) a
        WHERE NOT EXISTS (SELECT 1 FROM staging.gr_author x WHERE x.author_id = (a->>'author_id')::bigint)""",
     0, "max", "author ids referenced by books but absent from authors file"),
    ("interaction_unknown_book_pct", "staging",
     PCT.format(num="count(*) FILTER (WHERE b.book_id IS NULL)", den="count(*)")
     + " FROM staging.gr_interaction i LEFT JOIN staging.gr_book b USING (book_id)",
     0, "max", "interactions pointing at books not loaded"),
    ("rejected_records_last_batches", "staging",
     "coalesce(sum(rows_rejected), 0) FROM meta.load_batch WHERE started_at > now() - interval '1 day'",
     0, "max", "parse failures in the last 24h"),
    # --- catalog: is the canonical model consistent? ------------------------------------
    ("isbn_collision_count", "catalog",
     """count(*) FROM (SELECT isbn13 FROM staging.gr_book WHERE isbn13 IS NOT NULL
                        GROUP BY isbn13 HAVING count(*) > 1) d""",
     0, "max", "same ISBN on several source editions (only first is linked)"),
    ("work_without_edition_count", "catalog",
     "count(*) FROM catalog.work w WHERE NOT EXISTS (SELECT 1 FROM catalog.edition e WHERE e.work_id = w.work_id)",
     0, "max", "works with no edition (e.g. work listed but books not loaded)"),
    ("work_without_author_pct", "catalog",
     PCT.format(num="count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM catalog.work_author wa WHERE wa.work_id = w.work_id))",
                den="count(*)") + " FROM catalog.work w", 5, "max", "works missing authors"),
    ("work_description_pct", "catalog",
     PCT.format(num="count(description)", den="count(*)") + " FROM catalog.work", 60, "min",
     "works with a description"),
    ("work_genre_pct", "catalog",
     PCT.format(num="count(*) FILTER (WHERE EXISTS (SELECT 1 FROM catalog.work_subject ws WHERE ws.work_id = w.work_id))",
                den="count(*)") + " FROM catalog.work w", 60, "min", "works with at least one subject"),
    ("field_conflict_count", "catalog", "count(*) FROM catalog.v_conflict", None, "info",
     "fields where sources disagree (for curation)"),
    ("possible_duplicate_work_count", "catalog",
     """count(*) FROM (SELECT w.title_key, wa.author_id FROM catalog.work w
                        JOIN catalog.work_author wa USING (work_id)
                        GROUP BY 1, 2 HAVING count(DISTINCT w.work_id) > 1) d""",
     0, "max", "same normalised title + same author on different works"),
    # --- library: business rules ------------------------------------------------------
    ("copy_unresolved_count", "library", "count(*) FROM library.copy WHERE edition_id IS NULL", 0, "max",
     "uploaded files not linked to an edition"),
    ("copy_low_confidence_count", "library",
     "count(*) FROM library.copy WHERE match_method = 'fuzzy' AND match_confidence < 0.85", 0, "max",
     "fuzzy matches a user should confirm"),
    ("loan_overdue_count", "library",
     "count(*) FROM library.loan WHERE returned_at IS NULL AND due_at < now()", None, "info", "overdue loans"),
    # --- reco: is derived data up to date? ----------------------------------------------
    ("embedding_stale_count", "reco", "count(*) FROM reco.v_stale_embedding", 0, "max",
     "documents changed since last embedding"),
]


def run(conn) -> list[dict]:
    run_id = uuid.uuid4()
    results = []
    for name, layer, sql, threshold, direction, detail in CHECKS:
        value = conn.execute(f"SELECT {sql}").fetchone()
        value = list(value.values())[0]
        if value is None:
            passed = True
        elif direction == "max":
            passed = value <= threshold
        elif direction == "min":
            passed = value >= threshold
        else:
            passed = True
        conn.execute("""INSERT INTO meta.quality_result (run_id, check_name, layer, value, threshold, passed, detail)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)""", (run_id, name, layer, value, threshold, passed, detail))
        results.append({"check": name, "layer": layer, "value": value, "threshold": threshold,
                        "direction": direction, "passed": passed, "detail": detail})
    conn.commit()
    return results


def to_markdown(results: list[dict]) -> str:
    lines = ["| layer | check | value | rule | ok | meaning |", "|---|---|---:|---|:-:|---|"]
    for r in results:
        rule = "info" if r["direction"] == "info" else f"{'≤' if r['direction'] == 'max' else '≥'} {r['threshold']}"
        lines.append(f"| {r['layer']} | `{r['check']}` | {r['value'] if r['value'] is not None else '–'} | {rule} "
                     f"| {'✅' if r['passed'] else '❌'} | {r['detail']} |")
    return "\n".join(lines)
