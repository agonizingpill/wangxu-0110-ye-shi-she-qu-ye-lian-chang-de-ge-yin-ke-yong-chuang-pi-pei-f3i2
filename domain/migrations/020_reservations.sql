CREATE TABLE availability_results (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    group_size INTEGER NOT NULL,
    district TEXT NOT NULL,
    lower_minute INTEGER NOT NULL,
    upper_minute INTEGER NOT NULL,
    minimum_duration INTEGER NOT NULL,
    contract TEXT NOT NULL REFERENCES feature_contracts(name),
    epoch INTEGER NOT NULL
);
CREATE TABLE availability_choices (
    result INTEGER NOT NULL REFERENCES availability_results(id),
    opening TEXT NOT NULL REFERENCES openings(code),
    score REAL NOT NULL,
    opening_revision INTEGER NOT NULL,
    room_revision INTEGER NOT NULL,
    reading TEXT NOT NULL REFERENCES sound_readings(code),
    PRIMARY KEY(result, opening)
);
