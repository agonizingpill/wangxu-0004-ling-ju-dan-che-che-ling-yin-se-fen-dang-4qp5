-- 车铃验档：同一枚铃换时段录测会形成新的录测组（测次）。
-- 每组含台架、走廊各一次；原封档录测由服务幂等落成 source='original' 的组，照存不改。

CREATE TABLE bell_test_groups (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    serial text NOT NULL REFERENCES bells(serial),
    seq integer NOT NULL,
    source text NOT NULL DEFAULT 'supplement' CHECK (source IN ('original', 'supplement')),
    note text,
    received_at timestamptz NOT NULL DEFAULT now(),
    created_by bigint REFERENCES users(id),
    UNIQUE (serial, seq)
);
CREATE INDEX bell_test_groups_serial_seq ON bell_test_groups(serial, seq DESC, id DESC);

CREATE TABLE bell_test_group_readings (
    group_id bigint NOT NULL REFERENCES bell_test_groups(id) ON DELETE CASCADE,
    position text NOT NULL CHECK (position IN ('bench', 'corridor')),
    pitch_hz real NOT NULL CHECK (pitch_hz BETWEEN 300 AND 9000),
    sustain_ms real NOT NULL CHECK (sustain_ms BETWEEN 10 AND 3000),
    level_db real NOT NULL CHECK (level_db BETWEEN 20 AND 115),
    PRIMARY KEY (group_id, position)
);

-- 验档单：一次「补测 + 验档」提交对应一行。
-- 处理（含中断恢复）时始终按当时已收下的最新两组重新判档，不使用提交时的快照。
CREATE TABLE bell_verifications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    serial text NOT NULL REFERENCES bells(serial),
    reference_code text NOT NULL REFERENCES bell_batches(code),
    job_id bigint REFERENCES jobs(id),
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'pending', 'issued', 'revoked', 'failed')),
    reason text,
    band smallint CHECK (band IS NULL OR band BETWEEN 1 AND 3),
    group_a_id bigint REFERENCES bell_test_groups(id),
    group_b_id bigint REFERENCES bell_test_groups(id),
    band_a smallint CHECK (band_a IS NULL OR band_a BETWEEN 1 AND 3),
    band_b smallint CHECK (band_b IS NULL OR band_b BETWEEN 1 AND 3),
    detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    requested_by bigint REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    processed_at timestamptz,
    issued_at timestamptz,
    revoked_at timestamptz,
    revoke_reason text
);
CREATE INDEX bell_verifications_serial_id ON bell_verifications(serial, id DESC);
CREATE INDEX bell_verifications_queued ON bell_verifications(id) WHERE status = 'queued';
