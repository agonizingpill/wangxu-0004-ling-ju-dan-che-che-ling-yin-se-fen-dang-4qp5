CREATE TABLE tone_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reference_code text NOT NULL REFERENCES bell_batches(code),
    production_code text NOT NULL REFERENCES bell_batches(code),
    job_id bigint NOT NULL UNIQUE REFERENCES jobs(id),
    requested_by bigint NOT NULL REFERENCES users(id),
    requested_at timestamptz NOT NULL DEFAULT now(),
    CHECK (reference_code <> production_code),
    UNIQUE (reference_code, production_code)
);
CREATE TABLE tone_grades (
    run_id bigint NOT NULL REFERENCES tone_runs(id),
    serial text NOT NULL REFERENCES bells(serial),
    band smallint NOT NULL CHECK (band BETWEEN 1 AND 3),
    pitch_hz real NOT NULL,
    sustain_ms real NOT NULL,
    drop_db real NOT NULL,
    distance real NOT NULL CHECK (distance >= 0),
    PRIMARY KEY (run_id, serial)
);
