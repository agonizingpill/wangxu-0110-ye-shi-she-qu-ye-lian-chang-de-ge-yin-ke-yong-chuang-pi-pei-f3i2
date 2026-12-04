-- Band-level ranking experiment: the original location-heavy ordering (control)
-- against the soundproofing-first ordering (treatment). Assignment is drawn per
-- band and fixed; only searches that return bookable recommendations enroll a band.

CREATE TABLE experiments (
    code TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'running' CHECK(status IN ('running', 'stopped')),
    control_label TEXT NOT NULL DEFAULT 'original ranking',
    treatment_label TEXT NOT NULL DEFAULT 'soundproofing-first ranking',
    salt TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    stopped_at TEXT
);
-- At most one experiment may be accepting new trial searches at a time.
CREATE UNIQUE INDEX one_running_experiment ON experiments(status) WHERE status='running';

-- Fixed per-band lottery result. One row per (experiment, band); the arm never changes.
CREATE TABLE experiment_assignments (
    experiment TEXT NOT NULL REFERENCES experiments(code),
    band TEXT NOT NULL,
    arm TEXT NOT NULL CHECK(arm IN ('control', 'treatment')),
    drawn_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (experiment, band)
);

-- Participation is the first bookable search of a band inside an experiment.
-- The primary key makes "each band counts once" a storage guarantee.
CREATE TABLE experiment_enrollments (
    experiment TEXT NOT NULL REFERENCES experiments(code),
    band TEXT NOT NULL,
    arm TEXT NOT NULL CHECK(arm IN ('control', 'treatment')),
    first_result INTEGER NOT NULL REFERENCES availability_results(id),
    enrolled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (experiment, band)
);

-- Retry receipts for trial searches. A repeated fingerprint (same band and same
-- request) or a reused client token returns the original availability receipt
-- instead of minting a new one and enrolling the band a second time.
CREATE TABLE experiment_search_replays (
    kind TEXT NOT NULL CHECK(kind IN ('fingerprint', 'token')),
    replay_key TEXT NOT NULL,
    experiment TEXT NOT NULL REFERENCES experiments(code),
    band TEXT NOT NULL,
    body_digest TEXT NOT NULL,
    result INTEGER NOT NULL REFERENCES availability_results(id),
    outcome TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (kind, replay_key)
);

-- Snapshot the trial attribution on every receipt produced by a trial search.
-- Reservations and late confirmations join back through this receipt, so the
-- original experiment and arm survive stopping the trial.
ALTER TABLE availability_results ADD COLUMN experiment TEXT REFERENCES experiments(code);
ALTER TABLE availability_results ADD COLUMN band TEXT;
ALTER TABLE availability_results ADD COLUMN arm TEXT CHECK(arm IN ('control', 'treatment'));
