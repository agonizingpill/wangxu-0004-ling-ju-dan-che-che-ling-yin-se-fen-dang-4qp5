CREATE TABLE teaching_kits (
    code text PRIMARY KEY,
    run_id bigint NOT NULL REFERENCES tone_runs(id),
    receiving_shop text NOT NULL,
    packed_by bigint NOT NULL REFERENCES users(id),
    sealed_at timestamptz,
    sealed_by bigint REFERENCES users(id),
    CHECK ((sealed_at IS NULL) = (sealed_by IS NULL)),
    UNIQUE (code, run_id)
);
CREATE TABLE kit_bells (
    kit_code text NOT NULL,
    run_id bigint NOT NULL,
    serial text PRIMARY KEY,
    side text NOT NULL CHECK (side IN ('lead', 'echo')),
    UNIQUE (kit_code, side),
    FOREIGN KEY (kit_code, run_id) REFERENCES teaching_kits(code, run_id),
    FOREIGN KEY (run_id, serial) REFERENCES tone_grades(run_id, serial)
);
