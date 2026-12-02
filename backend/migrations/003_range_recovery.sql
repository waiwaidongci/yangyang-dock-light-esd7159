CREATE TABLE range_recoveries (
    id uuid PRIMARY KEY,
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    created_by uuid NOT NULL REFERENCES users(id),
    meters jsonb NOT NULL CHECK (jsonb_typeof(meters) = 'array'),
    parameters jsonb NOT NULL,
    combinations jsonb NOT NULL CHECK (jsonb_typeof(combinations) = 'array'),
    all_pass boolean NOT NULL,
    eligible_lamps jsonb NOT NULL CHECK (jsonb_typeof(eligible_lamps) = 'array'),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','approved','rejected')),
    review_note text,
    reviewed_by uuid REFERENCES users(id),
    reviewed_at timestamptz,
    finalized_combination integer CHECK (finalized_combination >= 0),
    recovered_dataset_id uuid REFERENCES datasets(id),
    recovered_run_id uuid REFERENCES runs(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((state='pending') = (review_note IS NULL AND reviewed_by IS NULL AND reviewed_at IS NULL)),
    CHECK ((finalized_combination IS NULL) = (recovered_dataset_id IS NULL AND recovered_run_id IS NULL))
);
CREATE TABLE sign_outs (
    id uuid PRIMARY KEY,
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    lamp_id text NOT NULL,
    source text NOT NULL CHECK (source IN ('early','handoff')),
    recovery_id uuid REFERENCES range_recoveries(id),
    run_id uuid REFERENCES runs(id),
    evidence jsonb NOT NULL,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (dataset_id, lamp_id)
);
ALTER TABLE datasets ADD COLUMN source_recovery_id uuid REFERENCES range_recoveries(id);
CREATE INDEX recoveries_dataset ON range_recoveries (dataset_id, created_at DESC, id DESC);
CREATE INDEX sign_outs_dataset ON sign_outs (dataset_id, created_at, id);
