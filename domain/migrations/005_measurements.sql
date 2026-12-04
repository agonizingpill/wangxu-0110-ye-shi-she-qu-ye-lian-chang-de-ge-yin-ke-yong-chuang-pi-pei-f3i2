CREATE TABLE sound_readings (
    code TEXT PRIMARY KEY,
    room TEXT NOT NULL REFERENCES rooms(code),
    layout TEXT NOT NULL CHECK(layout IN ('basic', 'spectral')),
    day TEXT NOT NULL,
    inspector TEXT NOT NULL,
    source_level REAL NOT NULL,
    indoor_level REAL,
    adjoining_level REAL NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending', 'verified', 'retired')),
    checksum TEXT NOT NULL UNIQUE,
    verified_by TEXT
);
