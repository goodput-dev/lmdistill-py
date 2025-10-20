"""Database schema for multi-program distillation system."""

DISTILLATION_SCHEMA_SQL = """
-- Program distillation registry
CREATE TABLE IF NOT EXISTS program_distillation_state (
    program_name VARCHAR PRIMARY KEY,
    baseline_model VARCHAR NOT NULL,
    promoted_variant_id VARCHAR,

    -- Eligibility tracking
    last_distillation_timestamp TIMESTAMP,
    executions_since_last BIGINT DEFAULT 0,
    unique_prompts_since_last INTEGER DEFAULT 0,

    -- Tier assignment
    tier INTEGER,  -- 1, 2, or 3
    tier_group VARCHAR,  -- For tier 2 grouped programs

    -- Stats
    daily_requests_avg INTEGER,
    monthly_cost FLOAT,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Model variants (can be shared across programs in tier 2)
CREATE TABLE IF NOT EXISTS model_variants (
    variant_id VARCHAR PRIMARY KEY,
    variant_type VARCHAR NOT NULL,  -- 'individual' or 'grouped'

    -- For individual variants
    program_name VARCHAR,

    -- For grouped variants
    program_group JSON,  -- ["program1", "program2", ...]

    -- Model info
    base_model VARCHAR NOT NULL,  -- 'gpt-4o-nano-2024-07-18'
    fine_tuned_model VARCHAR,  -- 'ft:gpt-4o-nano:...'

    -- Training info
    training_job_id VARCHAR,
    training_dataset_size INTEGER,
    training_cost FLOAT,
    trained_at TIMESTAMP,

    -- Deployment status
    status VARCHAR NOT NULL,  -- 'training', 'testing', 'promoted', 'retired'

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Per-program traffic allocation
CREATE TABLE IF NOT EXISTS program_traffic_allocation (
    program_name VARCHAR NOT NULL,
    variant_id VARCHAR NOT NULL,
    traffic_percentage FLOAT NOT NULL,  -- 0.0 to 1.0

    started_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),

    PRIMARY KEY (program_name, variant_id)
);

-- Quality judgments from LLM judge
CREATE TABLE IF NOT EXISTS quality_judgments (
    id VARCHAR PRIMARY KEY,
    execution_id VARCHAR NOT NULL,
    program_name VARCHAR NOT NULL,
    variant_id VARCHAR NOT NULL,

    -- Responses
    teacher_response TEXT,
    student_response TEXT,

    -- Scores (0-1)
    correctness_score FLOAT,
    completeness_score FLOAT,
    format_score FLOAT,
    overall_score FLOAT,

    -- Verdict
    verdict VARCHAR NOT NULL,  -- 'pass' or 'fail'
    reasoning TEXT,

    -- Judge metadata
    judge_model VARCHAR NOT NULL,
    judge_cost FLOAT,
    judge_latency_ms FLOAT,

    judged_at TIMESTAMP DEFAULT NOW()
);

-- Aggregated metrics per program + variant
CREATE TABLE IF NOT EXISTS program_variant_metrics (
    program_name VARCHAR NOT NULL,
    variant_id VARCHAR NOT NULL,
    date DATE NOT NULL,

    -- Request counts
    total_requests INTEGER DEFAULT 0,
    total_judgments INTEGER DEFAULT 0,
    pass_count INTEGER DEFAULT 0,
    fail_count INTEGER DEFAULT 0,

    -- Quality scores
    avg_overall_score FLOAT,
    avg_correctness FLOAT,
    avg_completeness FLOAT,
    avg_format FLOAT,

    -- Costs
    inference_cost FLOAT DEFAULT 0,
    judge_cost FLOAT DEFAULT 0,
    total_cost FLOAT DEFAULT 0,

    -- Statistical significance
    p_value FLOAT,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),

    PRIMARY KEY (program_name, variant_id, date)
);

-- Indexes for common queries
CREATE INDEX IF NOT EXISTS idx_quality_judgments_variant
    ON quality_judgments(variant_id, judged_at);

CREATE INDEX IF NOT EXISTS idx_quality_judgments_program
    ON quality_judgments(program_name, judged_at);

CREATE INDEX IF NOT EXISTS idx_program_variant_metrics_date
    ON program_variant_metrics(date DESC);

CREATE INDEX IF NOT EXISTS idx_model_variants_status
    ON model_variants(status);
"""


def get_schema_sql() -> str:
    """Get the full schema SQL for distillation tables."""
    return DISTILLATION_SCHEMA_SQL
