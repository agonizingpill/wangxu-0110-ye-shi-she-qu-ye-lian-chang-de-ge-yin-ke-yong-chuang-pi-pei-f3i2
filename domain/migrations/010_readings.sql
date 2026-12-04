CREATE TABLE feature_contracts (
    name TEXT PRIMARY KEY,
    layout TEXT NOT NULL CHECK(layout IN ('basic', 'spectral')),
    max_age_days INTEGER NOT NULL CHECK(max_age_days > 0),
    minimum_loss REAL NOT NULL CHECK(minimum_loss > 0),
    status TEXT NOT NULL CHECK(status IN ('draft', 'active', 'retired')),
    permits_basic INTEGER NOT NULL CHECK(permits_basic IN (0, 1)),
    epoch INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX one_active_sound_contract ON feature_contracts(status) WHERE status='active';
CREATE TABLE feature_bindings (
    contract TEXT NOT NULL REFERENCES feature_contracts(name),
    room TEXT NOT NULL REFERENCES rooms(code),
    reading TEXT NOT NULL REFERENCES sound_readings(code),
    bound_epoch INTEGER NOT NULL,
    PRIMARY KEY(contract, room)
);
CREATE TABLE acoustic_review_queue (
    opening TEXT NOT NULL REFERENCES openings(code),
    epoch INTEGER NOT NULL,
    reason TEXT NOT NULL,
    processed INTEGER NOT NULL DEFAULT 0 CHECK(processed IN(0, 1)),
    PRIMARY KEY(opening, epoch)
);
