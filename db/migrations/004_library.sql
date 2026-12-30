-- =====================================================================
-- 004 LIBRARY: user-owned data. Personal data lives only here (and in
-- reco.recommendation), which keeps GDPR export/erasure to one schema.
-- Business rules (lending!) are enforced as database constraints, so no
-- client can bypass them.
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS library;

CREATE TABLE library.app_user (
    user_id      bigserial PRIMARY KEY,
    handle       text NOT NULL UNIQUE CHECK (handle ~ '^[a-z0-9_]{3,32}$'),
    display_name text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- Content-addressed file store: a file is identified by its SHA-256.
-- The same EPUB uploaded by two people (or twice) is stored once.
CREATE TABLE library.file_blob (
    sha256      char(64) PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    size_bytes  bigint NOT NULL CHECK (size_bytes > 0),
    media_type  text NOT NULL CHECK (media_type IN ('epub','mobi','azw3','pdf')),
    storage_key text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- A user's copy = ownership of one file, linked to an edition once resolved.
CREATE TABLE library.copy (
    copy_id           bigserial PRIMARY KEY,
    owner_id          bigint NOT NULL REFERENCES library.app_user ON DELETE CASCADE,
    sha256            char(64) NOT NULL REFERENCES library.file_blob,
    edition_id        bigint REFERENCES catalog.edition,
    original_filename text NOT NULL,
    match_method      text CHECK (match_method IN ('isbn','fuzzy','created','manual')),
    match_confidence  real CHECK (match_confidence BETWEEN 0 AND 1),
    is_lendable       boolean NOT NULL DEFAULT true,
    uploaded_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, sha256)
);
CREATE INDEX ON library.copy (edition_id);

CREATE TABLE library.reading_entry (
    user_id     bigint NOT NULL REFERENCES library.app_user ON DELETE CASCADE,
    work_id     bigint NOT NULL REFERENCES catalog.work,
    status      text NOT NULL CHECK (status IN ('want_to_read','reading','read')),
    rating      smallint CHECK (rating BETWEEN 1 AND 5),
    notes       text,
    started_on  date,
    finished_on date,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, work_id),
    CHECK (rating IS NULL OR status = 'read'),
    CHECK (finished_on IS NULL OR status = 'read'),
    CHECK (finished_on IS NULL OR started_on IS NULL OR finished_on >= started_on)
);

-- Append-only history of status changes (re-reads, reading pace, audit)
CREATE TABLE library.reading_event (
    event_id    bigserial PRIMARY KEY,
    user_id     bigint NOT NULL REFERENCES library.app_user ON DELETE CASCADE,
    work_id     bigint NOT NULL,
    from_status text,
    to_status   text NOT NULL,
    rating      smallint,
    at          timestamptz NOT NULL DEFAULT now()
);

-- AFTER triggers: with INSERT .. ON CONFLICT DO UPDATE a BEFORE INSERT trigger
-- fires even when the row ends up being updated, so logging happens AFTER.
CREATE FUNCTION library.log_reading_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' OR NEW.status IS DISTINCT FROM OLD.status
       OR NEW.rating IS DISTINCT FROM OLD.rating THEN
        INSERT INTO library.reading_event (user_id, work_id, from_status, to_status, rating)
        VALUES (NEW.user_id, NEW.work_id,
                CASE WHEN TG_OP = 'UPDATE' THEN OLD.status END, NEW.status, NEW.rating);
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER reading_entry_history AFTER INSERT OR UPDATE ON library.reading_entry
FOR EACH ROW EXECUTE FUNCTION library.log_reading_event();

CREATE FUNCTION library.touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TRIGGER reading_entry_touch BEFORE UPDATE ON library.reading_entry
FOR EACH ROW EXECUTE FUNCTION library.touch_updated_at();

CREATE TABLE library.friend_group (
    group_id   bigserial PRIMARY KEY,
    name       text NOT NULL,
    created_by bigint NOT NULL REFERENCES library.app_user,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE library.group_member (
    group_id  bigint NOT NULL REFERENCES library.friend_group ON DELETE CASCADE,
    user_id   bigint NOT NULL REFERENCES library.app_user ON DELETE CASCADE,
    role      text NOT NULL DEFAULT 'member' CHECK (role IN ('owner','member')),
    joined_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, user_id)
);

CREATE TABLE library.loan (
    loan_id     bigserial PRIMARY KEY,
    copy_id     bigint NOT NULL REFERENCES library.copy ON DELETE CASCADE,
    lender_id   bigint NOT NULL REFERENCES library.app_user,
    borrower_id bigint NOT NULL REFERENCES library.app_user,
    group_id    bigint NOT NULL REFERENCES library.friend_group,
    lent_at     timestamptz NOT NULL DEFAULT now(),
    due_at      timestamptz NOT NULL DEFAULT now() + interval '21 days',
    returned_at timestamptz,
    CHECK (lender_id <> borrower_id),
    CHECK (due_at > lent_at),
    CHECK (returned_at IS NULL OR returned_at >= lent_at)
);
-- RULE: one copy lent at a time ("one copy, one reader")
CREATE UNIQUE INDEX loan_one_active_per_copy ON library.loan (copy_id) WHERE returned_at IS NULL;

-- RULE: only the owner lends; only lendable copies; both in the same group
CREATE FUNCTION library.check_loan() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE c library.copy;
BEGIN
    SELECT * INTO c FROM library.copy WHERE copy_id = NEW.copy_id;
    IF c.owner_id <> NEW.lender_id THEN
        RAISE EXCEPTION 'loan rule: only the owner can lend copy %', NEW.copy_id USING ERRCODE = 'check_violation';
    END IF;
    IF NOT c.is_lendable THEN
        RAISE EXCEPTION 'loan rule: copy % is not lendable', NEW.copy_id USING ERRCODE = 'check_violation';
    END IF;
    IF (SELECT count(*) FROM library.group_member
         WHERE group_id = NEW.group_id AND user_id IN (NEW.lender_id, NEW.borrower_id)) < 2 THEN
        RAISE EXCEPTION 'loan rule: lender and borrower must both belong to group %', NEW.group_id
              USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER loan_rules BEFORE INSERT ON library.loan
FOR EACH ROW EXECUTE FUNCTION library.check_loan();

-- Who currently holds a copy (owner, unless lent out)
CREATE VIEW library.v_copy_holder AS
SELECT c.copy_id, c.owner_id, c.edition_id,
       coalesce(l.borrower_id, c.owner_id) AS holder_id,
       l.loan_id IS NOT NULL               AS is_lent_out,
       l.due_at
FROM library.copy c
LEFT JOIN library.loan l ON l.copy_id = c.copy_id AND l.returned_at IS NULL;

-- What each user can browse: copies of everyone they share a group with
CREATE VIEW library.v_visible_copy AS
SELECT DISTINCT viewer.user_id AS viewer_id, h.copy_id, h.owner_id, h.edition_id,
       e.work_id, h.is_lent_out
FROM library.group_member viewer
JOIN library.group_member peer ON peer.group_id = viewer.group_id AND peer.user_id <> viewer.user_id
JOIN library.v_copy_holder h  ON h.owner_id = peer.user_id
LEFT JOIN catalog.edition e   ON e.edition_id = h.edition_id
JOIN library.copy c           ON c.copy_id = h.copy_id AND c.is_lendable;
