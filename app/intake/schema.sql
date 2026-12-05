BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS drafts (
    diagram_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    layout TEXT NOT NULL,
    PRIMARY KEY (diagram_id, revision)
);

CREATE TABLE IF NOT EXISTS editions (
    edition_id INTEGER PRIMARY KEY,
    diagram_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    previous_id INTEGER REFERENCES editions(edition_id),
    FOREIGN KEY (diagram_id, revision) REFERENCES drafts(diagram_id, revision)
);
CREATE INDEX IF NOT EXISTS editions_by_diagram ON editions(diagram_id, edition_id);

CREATE TABLE IF NOT EXISTS edition_pages (
    page_id INTEGER PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
    page_key TEXT NOT NULL,
    page_order INTEGER NOT NULL CHECK (page_order > 0),
    printed TEXT NOT NULL,
    UNIQUE (edition_id, page_key),
    UNIQUE (edition_id, page_order)
);

CREATE TABLE IF NOT EXISTS formal_cards (
    diagram_id TEXT NOT NULL,
    card_id TEXT NOT NULL,
    text TEXT NOT NULL,
    active INTEGER NOT NULL CHECK (active IN (0, 1)),
    page_key TEXT,
    rect TEXT,
    page_order INTEGER,
    PRIMARY KEY (diagram_id, card_id),
    CHECK (
        (active = 1 AND page_key IS NOT NULL AND rect IS NOT NULL AND page_order IS NOT NULL)
        OR (active = 0 AND page_key IS NULL AND rect IS NULL AND page_order IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS requests (
    request_id TEXT PRIMARY KEY NOT NULL,
    diagram_id TEXT NOT NULL,
    page_id INTEGER NOT NULL REFERENCES edition_pages(page_id),
    rect TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS receipts (
    receipt_id INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE REFERENCES requests(request_id),
    accepted_edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
    signed_at INTEGER NOT NULL,
    members TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS receipts_by_time ON receipts(signed_at, receipt_id);

CREATE TABLE IF NOT EXISTS review_items (
    item_id INTEGER PRIMARY KEY,
    receipt_id INTEGER NOT NULL REFERENCES receipts(receipt_id),
    card_id TEXT NOT NULL,
    page_order INTEGER NOT NULL CHECK (page_order > 0),
    conclusion TEXT,
    UNIQUE (receipt_id, card_id),
    UNIQUE (receipt_id, page_order)
);

CREATE TABLE IF NOT EXISTS errata_approvals (
    approval_id TEXT PRIMARY KEY NOT NULL,
    item_id INTEGER NOT NULL,
    page_id INTEGER NOT NULL,
    base_edition_id INTEGER NOT NULL,
    replacement_text TEXT NOT NULL,
    diagram_id TEXT NOT NULL,
    card_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('approved', 'revoked', 'adopted')),
    adoption_id TEXT
);

CREATE TABLE IF NOT EXISTS errata_adoptions (
    adoption_id TEXT PRIMARY KEY NOT NULL,
    diagram_id TEXT NOT NULL,
    approval_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'committed', 'rejected')),
    edition_id INTEGER REFERENCES editions(edition_id),
    response TEXT
);

CREATE TABLE IF NOT EXISTS errata_editions (
    edition_id INTEGER PRIMARY KEY REFERENCES editions(edition_id),
    adoption_id TEXT NOT NULL,
    approval_id TEXT NOT NULL UNIQUE,
    item_id INTEGER NOT NULL,
    page_id INTEGER NOT NULL,
    card_id TEXT NOT NULL,
    diagram_id TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shifts (
    shift_id TEXT PRIMARY KEY NOT NULL,
    diagram_ids TEXT NOT NULL,
    starts_at INTEGER NOT NULL,
    ends_at INTEGER NOT NULL CHECK (ends_at > starts_at)
);

CREATE TABLE IF NOT EXISTS handovers (
    handover_id INTEGER PRIMARY KEY,
    shift_id TEXT NOT NULL REFERENCES shifts(shift_id),
    snapshot TEXT NOT NULL
);

COMMIT;
