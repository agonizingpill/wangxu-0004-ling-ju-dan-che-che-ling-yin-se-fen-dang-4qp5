CREATE TABLE bell_batches (
    code text PRIMARY KEY,
    sponsor text NOT NULL,
    recorded_on date NOT NULL,
    lane text NOT NULL CHECK (lane IN ('reference', 'production')),
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'sealed'))
);
CREATE TABLE bells (
    serial text PRIMARY KEY,
    batch_code text NOT NULL REFERENCES bell_batches(code),
    striker text NOT NULL CHECK (striker IN ('spring', 'thumb')),
    material text NOT NULL CHECK (material IN ('aluminium', 'brass', 'steel'))
);
CREATE TABLE bell_readings (
    serial text REFERENCES bells(serial),
    position text NOT NULL CHECK (position IN ('bench', 'corridor')),
    pitch_hz real NOT NULL CHECK (pitch_hz BETWEEN 300 AND 9000),
    sustain_ms real NOT NULL CHECK (sustain_ms BETWEEN 10 AND 3000),
    level_db real NOT NULL CHECK (level_db BETWEEN 20 AND 115),
    PRIMARY KEY (serial, position)
);
