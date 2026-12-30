| layer | check | value | rule | ok | meaning |
|---|---|---:|---|:-:|---|
| staging | `book_isbn_valid_pct` | 75.00 | ≥ 30 | ✅ | share of editions with a usable ISBN |
| staging | `book_isbn_invalid_count` | 1 | ≤ 0 | ❌ | ISBN present but failing checksum |
| staging | `book_without_work_count` | 1 | ≤ 0 | ❌ | editions that cannot be grouped |
| staging | `book_description_missing_pct` | 37.50 | ≤ 50 | ✅ | editions without description (hurts embeddings) |
| staging | `author_reference_missing_count` | 1 | ≤ 0 | ❌ | author ids referenced by books but absent from authors file |
| staging | `interaction_unknown_book_pct` | 0.00 | ≤ 0 | ✅ | interactions pointing at books not loaded |
| staging | `rejected_records_last_batches` | 2 | ≤ 0 | ❌ | parse failures in the last 24h |
| catalog | `isbn_collision_count` | 1 | ≤ 0 | ❌ | same ISBN on several source editions (only first is linked) |
| catalog | `work_without_edition_count` | 0 | ≤ 0 | ✅ | works with no edition (e.g. work listed but books not loaded) |
| catalog | `work_without_author_pct` | 0.00 | ≤ 5 | ✅ | works missing authors |
| catalog | `work_description_pct` | 100.00 | ≥ 60 | ✅ | works with a description |
| catalog | `work_genre_pct` | 100.00 | ≥ 60 | ✅ | works with at least one subject |
| catalog | `field_conflict_count` | 0 | info | ✅ | fields where sources disagree (for curation) |
| catalog | `possible_duplicate_work_count` | 0 | ≤ 0 | ✅ | same normalised title + same author on different works |
| library | `copy_unresolved_count` | 0 | ≤ 0 | ✅ | uploaded files not linked to an edition |
| library | `copy_low_confidence_count` | 0 | ≤ 0 | ✅ | fuzzy matches a user should confirm |
| library | `loan_overdue_count` | 0 | info | ✅ | overdue loans |
| reco | `embedding_stale_count` | 0 | ≤ 0 | ✅ | documents changed since last embedding |
