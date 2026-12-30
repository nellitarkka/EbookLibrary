-- =====================================================================
-- 008 BOOKCASES: user-designed bookcases (Shelf Studio). The arrangement
-- is presentation data owned by the user, stored as one validated JSON
-- document per bookcase (see shelf/web/bookcase.py for the schema).
-- =====================================================================
CREATE TABLE library.bookcase (
    bookcase_id bigserial PRIMARY KEY,
    user_id     bigint NOT NULL REFERENCES library.app_user ON DELETE CASCADE,
    name        text NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
    position    integer NOT NULL DEFAULT 0,
    layout      jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON library.bookcase (user_id, position);

-- Books the studio has already handled for a user (placed, or taken off on
-- purpose). Only books outside this set are auto-added to a bookcase.
CREATE TABLE library.bookcase_seen (
    user_id bigint NOT NULL REFERENCES library.app_user ON DELETE CASCADE,
    work_id bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    PRIMARY KEY (user_id, work_id)
);
