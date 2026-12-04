CREATE TABLE commitments (
    reference TEXT PRIMARY KEY,
    result INTEGER NOT NULL REFERENCES availability_results(id),
    opening TEXT NOT NULL REFERENCES openings(code),
    group_name TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('held', 'confirmed', 'released')),
    acknowledgement TEXT,
    release_note TEXT
);
CREATE UNIQUE INDEX one_night_slot ON commitments(opening) WHERE state IN ('held','confirmed');
CREATE TABLE commitment_history (
    id INTEGER PRIMARY KEY,
    commitment TEXT NOT NULL REFERENCES commitments(reference),
    event TEXT NOT NULL,
    witness TEXT,
    role TEXT NOT NULL
);
