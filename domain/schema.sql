CREATE TABLE rooms (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    district TEXT NOT NULL,
    capacity INTEGER NOT NULL CHECK(capacity BETWEEN 1 AND 40),
    night_allowed INTEGER NOT NULL CHECK(night_allowed IN (0, 1)),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0, 1)),
    revision INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE openings (
    code TEXT PRIMARY KEY,
    room TEXT NOT NULL REFERENCES rooms(code),
    day TEXT NOT NULL,
    starts INTEGER NOT NULL CHECK(starts >= 0),
    ends INTEGER NOT NULL CHECK(ends <= 1440 AND ends > starts),
    revision INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'blocked'))
);
CREATE INDEX room_openings_day ON openings(day, room, starts);
CREATE TABLE interruptions (
    id INTEGER PRIMARY KEY,
    room TEXT NOT NULL REFERENCES rooms(code),
    opening TEXT NOT NULL REFERENCES openings(code),
    detail TEXT NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('closed', 'reopened')),
    revision INTEGER NOT NULL
);
