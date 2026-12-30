-- =====================================================================
-- 006 Indexes for the web console's lineage and quality views.
-- =====================================================================
-- "Which catalogue assertions came from batch N?" (batch page)
CREATE INDEX IF NOT EXISTS assertion_batch_idx ON catalog.assertion (batch_id) WHERE batch_id IS NOT NULL;
-- Latest run and per-check history (quality page)
CREATE INDEX IF NOT EXISTS quality_result_time_idx ON meta.quality_result (measured_at DESC);
-- Per-batch counts on the medium-sized staging tables (interactions and reviews are skipped)
CREATE INDEX IF NOT EXISTS gr_book_batch_idx ON staging.gr_book (batch_id);
CREATE INDEX IF NOT EXISTS gr_author_batch_idx ON staging.gr_author (batch_id);
CREATE INDEX IF NOT EXISTS gr_work_batch_idx ON staging.gr_work (batch_id);
CREATE INDEX IF NOT EXISTS gr_genre_batch_idx ON staging.gr_genre (batch_id);
