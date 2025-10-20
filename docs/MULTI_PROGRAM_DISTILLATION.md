# Multi-Program Distillation Architecture

## Overview

Instead of distilling programs one at a time, we orchestrate **automated distillation across a portfolio of programs**, with intelligent tiering, grouping, and resource allocation.

## Key Concepts

### 1. Program Tiers

Programs are automatically assigned to tiers based on volume and ROI:

**Tier 1: High-Volume Programs (>10K req/day)**
- Individual fine-tuned models per program
- Highest ROI due to volume
- Priority for distillation resources
- Example: Main sentiment analysis API

**Tier 2: Medium-Volume Programs (1K-10K req/day)**
- Shared fine-tuned model across 3-5 similar programs
- Good ROI with shared training costs
- Grouped by task similarity (schema, domain)
- Example: Email classifier + Comment classifier + Review classifier

**Tier 3: Low-Volume Programs (<1K req/day)**
- Stay on baseline model (GPT-4o-mini)
- Distillation not cost-effective
- May benefit from Tier 2 grouped models later

### 2. Cross-Program Learning

**Individual Distillation (Tier 1)**:
```
Program A Training Data:
- 10,000 examples from Program A executions
- Fine-tune: gpt-4o-nano → ft:gpt-4o-nano:programA:v1
```

**Grouped Distillation (Tier 2)**:
```
Programs B, C, D Training Data:
- 3,000 examples from Program B
- 2,000 examples from Program C
- 2,500 examples from Program D
- Total: 7,500 examples
- Fine-tune: gpt-4o-nano → ft:gpt-4o-nano:group-classifiers:v1
- All three programs use the same model
```

### 3. Per-Program A/B Testing

Each program has independent A/B testing and promotion:

```
Program A: 100% student (promoted last week)
Program B: 10% student, 90% teacher (testing)
Program C: 100% teacher (not ready yet)
```

Users are consistently assigned per-program:
- User X → Program A → Student model
- User X → Program B → Teacher model (90% bucket)
- User X → Program C → Teacher model

## Architecture Components

### DistillationCoordinator

Orchestrates weekly distillation cycles:

```python
class DistillationCoordinator:
    async def run_weekly_cycle(self):
        """
        1. Scan all programs for eligibility
        2. Assign to tiers based on volume
        3. Create fine-tuning jobs:
           - Tier 1: Individual models
           - Tier 2: Grouped models
        4. Deploy variants for A/B testing (10% traffic)
        5. Monitor quality with LLM judge
        6. Auto-promote when criteria met
        """
```

### ProgramRegistry

Tracks state for all programs:

```python
class ProgramRegistry:
    async def get_program_state(self, program_name: str):
        """
        Returns:
        - baseline_model: str
        - active_variants: List[Variant]
        - promoted_variant: Optional[Variant]
        - traffic_allocation: Dict[str, float]
        - tier: int
        - eligibility: Dict (samples, readiness, etc.)
        """
```

### MultiProgramABRouter

Routes requests with per-program variant selection:

```python
class MultiProgramABRouter:
    async def select_model(self, program_name: str, user_id: str):
        """
        1. Get program's current traffic allocation
        2. Use consistent hashing for user assignment
        3. Return appropriate model for this program + user
        """
```

### CrossProgramLearning

Groups similar programs for shared models:

```python
class CrossProgramLearning:
    async def create_grouped_dataset(self, programs: List[str]):
        """
        1. Collect training data from multiple programs
        2. Add program context to each example
        3. Balance dataset across programs
        4. Return unified training file
        """
```

## Database Schema

### program_distillation_state
```sql
CREATE TABLE program_distillation_state (
    program_name VARCHAR PRIMARY KEY,
    baseline_model VARCHAR NOT NULL,
    promoted_variant_id VARCHAR,

    -- Eligibility
    last_distillation_timestamp TIMESTAMP,
    executions_since_last BIGINT,
    unique_prompts_since_last INTEGER,

    -- Tier assignment
    tier INTEGER,  -- 1, 2, or 3
    tier_group VARCHAR,  -- For tier 2

    -- Stats
    daily_requests_avg INTEGER,
    monthly_cost FLOAT,

    updated_at TIMESTAMP
);
```

### model_variants
```sql
CREATE TABLE model_variants (
    variant_id VARCHAR PRIMARY KEY,
    variant_type VARCHAR,  -- 'individual' or 'grouped'

    -- Individual: single program
    program_name VARCHAR,

    -- Grouped: multiple programs
    program_group JSON,  -- ["prog1", "prog2"]

    -- Model info
    base_model VARCHAR,
    fine_tuned_model VARCHAR,

    -- Training
    training_job_id VARCHAR,
    training_dataset_size INTEGER,
    training_cost FLOAT,
    trained_at TIMESTAMP,

    -- Status
    status VARCHAR,  -- 'training', 'testing', 'promoted', 'retired'
    created_at TIMESTAMP
);
```

### program_traffic_allocation
```sql
CREATE TABLE program_traffic_allocation (
    program_name VARCHAR,
    variant_id VARCHAR,
    traffic_percentage FLOAT,  -- 0.0 to 1.0

    started_at TIMESTAMP,
    updated_at TIMESTAMP,

    PRIMARY KEY (program_name, variant_id)
);
```

### quality_judgments
```sql
CREATE TABLE quality_judgments (
    id VARCHAR PRIMARY KEY,
    execution_id VARCHAR,
    program_name VARCHAR,  -- Added
    variant_id VARCHAR,

    teacher_response TEXT,
    student_response TEXT,

    correctness_score FLOAT,
    completeness_score FLOAT,
    format_score FLOAT,
    overall_score FLOAT,

    verdict VARCHAR,
    reasoning TEXT,

    judge_model VARCHAR,
    judge_cost FLOAT,
    judged_at TIMESTAMP
);
```

### program_variant_metrics
```sql
CREATE TABLE program_variant_metrics (
    program_name VARCHAR,
    variant_id VARCHAR,
    date DATE,

    total_requests INTEGER,
    total_judgments INTEGER,
    pass_count INTEGER,
    fail_count INTEGER,

    avg_overall_score FLOAT,
    avg_correctness FLOAT,
    avg_completeness FLOAT,
    avg_format FLOAT,

    inference_cost FLOAT,
    judge_cost FLOAT,
    total_cost FLOAT,

    PRIMARY KEY (program_name, variant_id, date)
);
```

## Weekly Distillation Cycle

### Week 0: Baseline (All Programs)
```
Program A: GPT-4o-mini, 100K req/day, $150/day
Program B: GPT-4o-mini, 5K req/day, $7.50/day
Program C: GPT-4o-mini, 5K req/day, $7.50/day
Program D: GPT-4o-mini, 500 req/day, $0.75/day

Total: $165.75/day
```

### Week 1: Eligibility Check
```
Eligible Programs (≥1K new executions):
- Program A: ✓ (70K executions, 500 unique prompts)
- Program B: ✓ (3.5K executions, 200 unique prompts)
- Program C: ✓ (3.5K executions, 180 unique prompts)
- Program D: ✗ (350 executions, not enough)

Tier Assignment:
- Tier 1: [Program A] (>10K req/day)
- Tier 2: [Program B, Program C] (similar schemas, 1-10K req/day)
- Tier 3: [Program D] (skip)
```

### Week 2: Fine-Tuning
```
Job 1 (Individual):
- Program: A
- Dataset: 10K examples
- Model: ft:gpt-4o-nano:programA:v1
- Cost: $30

Job 2 (Grouped):
- Programs: B, C
- Dataset: 7K examples (3.5K + 3.5K)
- Model: ft:gpt-4o-nano:group-bc:v1
- Cost: $20

Total Fine-Tuning Cost: $50
```

### Week 3-4: A/B Testing + LLM Judge
```
Program A:
- 10% traffic → ft:programA:v1 (10K req/day)
- 90% traffic → gpt-4o-mini (90K req/day)
- Shadow execute: Teacher + Student in parallel
- Judge: 100% for first 100, then adaptive

Program B:
- 10% traffic → ft:group-bc:v1 (500 req/day)
- 90% traffic → gpt-4o-mini (4.5K req/day)
- Judge: Same adaptive strategy

Program C:
- 10% traffic → ft:group-bc:v1 (500 req/day)
- 90% traffic → gpt-4o-mini (4.5K req/day)
- Judge: Same adaptive strategy

Judge Results (after 1 week):
- Program A: 5,000 judgments, 96% pass rate, 0.92 avg score ✓
- Program B: 250 judgments, 95% pass rate, 0.91 avg score ✓
- Program C: 250 judgments, 94% pass rate, 0.89 avg score ✗
```

### Week 5: Auto-Promotion
```
Program A: PROMOTE ✓
- Criteria met (≥95% pass, ≥0.90 score, ≥50% cost reduction)
- Gradual rollout: 10% → 50% → 100%
- New cost: $30/day (inference) + $45/day (judge 30%) = $75/day
- Savings: $75/day (50%)

Program B: PROMOTE ✓
- Criteria met
- New cost: $1.50/day (inference) + $2.25/day (judge) = $3.75/day
- Savings: $3.75/day (50%)

Program C: HOLD ✗
- Avg score 0.89 < 0.90 threshold
- Continue testing at 10%
- May need more training data or different grouping
```

### Week 6+: Optimized Portfolio
```
Program A: ft:programA:v1, 100K req/day, $75/day (was $150)
Program B: ft:group-bc:v1, 5K req/day, $3.75/day (was $7.50)
Program C: GPT-4o-mini, 5K req/day, $7.50/day (testing continues)
Program D: GPT-4o-mini, 500 req/day, $0.75/day (no change)

Total: $87/day (was $165.75/day)
Daily Savings: $78.75 (47%)
Monthly Savings: $2,362.50
Annual Savings: $28,350

Fine-Tuning Investment: $50 (one-time)
ROI: 567x in first year
```

## CLI Commands

### View Portfolio Status
```bash
llmprogram distill status

# Output:
# Program Portfolio (4 programs)
#
# Tier 1 Programs (1):
#   Program A: ✓ Promoted (ft:programA:v1)
#     - 100K req/day, $75/day, saving $75/day (50%)
#
# Tier 2 Programs (2):
#   Group: classifiers (Programs B, C)
#     - Program B: ✓ Promoted (ft:group-bc:v1), saving $3.75/day
#     - Program C: ⚠ Testing (10% traffic), avg score 0.89
#
# Tier 3 Programs (1):
#   Program D: ⏸ Ineligible (500 req/day)
#
# Total Savings: $78.75/day ($2,362.50/month)
```

### Start Distillation Cycle
```bash
llmprogram distill run

# Output:
# Scanning programs... Found 4 programs
# Checking eligibility... 3 eligible, 1 skipped
#
# Tier 1: 1 program
#   - Program A: 70K new executions ✓
#
# Tier 2: 2 programs
#   - Group: [B, C] (similar schemas detected)
#   - Combined: 7K executions ✓
#
# Starting fine-tuning jobs...
#   - Job 1: Program A (10K examples) → file-abc123
#   - Job 2: Group BC (7K examples) → file-def456
#
# Jobs started. Run 'llmprogram distill jobs' to monitor.
```

### Monitor Fine-Tuning Jobs
```bash
llmprogram distill jobs

# Output:
# Active Jobs (2):
#
# Job 1: ftjob-abc123 (Individual)
#   Program: A
#   Status: running (epoch 2/3)
#   ETA: 15 minutes
#
# Job 2: ftjob-def456 (Grouped)
#   Programs: B, C
#   Status: succeeded
#   Model: ft:gpt-4o-nano:group-bc:v1
#   Ready for deployment
```

### Deploy Variant for Testing
```bash
llmprogram distill deploy ftjob-def456

# Output:
# Deploying variant: ft:gpt-4o-nano:group-bc:v1
# Programs: B, C
#
# Creating variant... variant-789xyz
# Setting traffic: 10%
# Enabling LLM judge...
#
# Deployed! A/B testing started.
# - 10% traffic → ft:group-bc:v1
# - 90% traffic → gpt-4o-mini (baseline)
#
# Monitor: llmprogram distill metrics B
```

### View Program Metrics
```bash
llmprogram distill metrics B

# Output:
# Program B Metrics (Last 7 days)
#
# Variant: ft:group-bc:v1 (10% traffic)
# Status: Testing
#
# Quality (250 judgments):
#   Pass Rate: 95.0% ✓ (≥95%)
#   Avg Score: 0.91 ✓ (≥0.90)
#   Correctness: 0.93
#   Completeness: 0.90
#   Format: 0.99
#
# Cost:
#   Baseline: $7.50/day
#   Student: $1.50/day
#   Judge: $2.25/day (30% sampling)
#   Total: $3.75/day
#   Reduction: 50% ✓ (≥50%)
#
# Promotion Decision: READY ✓
#   All criteria met. Run 'llmprogram distill promote B'
```

### Promote Variant
```bash
llmprogram distill promote B

# Output:
# Promoting variant for Program B
#
# Stage 1: 10% → 50% traffic
#   Updated traffic allocation
#   Waiting 24h for quality monitoring...
#   ✓ Quality stable (95.2% pass rate)
#
# Stage 2: 50% → 100% traffic
#   Updated traffic allocation
#   Waiting 24h for quality monitoring...
#   ✓ Quality stable (95.5% pass rate)
#
# Promotion complete! Program B now using ft:group-bc:v1
# Savings: $3.75/day ($112.50/month)
```

## Cost Analysis

### Realistic Portfolio Example

**Startup with 10 programs**:
```
Tier 1 (2 programs): 50K + 30K req/day = 80K req/day
  Baseline: $120/day
  Optimized: $60/day (50% savings)

Tier 2 (5 programs, 2 groups): 5K each = 25K req/day
  Group 1: 3 programs (15K req/day)
  Group 2: 2 programs (10K req/day)
  Baseline: $37.50/day
  Optimized: $18.75/day (50% savings)

Tier 3 (3 programs): 500 each = 1.5K req/day
  Baseline: $2.25/day
  Optimized: $2.25/day (no change)

Total:
  Before: $159.75/day = $4,792.50/month
  After: $81/day = $2,430/month
  Monthly Savings: $2,362.50
  Annual Savings: $28,350

Fine-Tuning Investment: $100 (2 individual + 2 grouped)
ROI: 283x in first year
```

**Enterprise with 100 programs**:
```
Tier 1 (10 programs): Avg 50K req/day = 500K total
  Savings: $375/day

Tier 2 (40 programs, 10 groups): Avg 3K req/day = 120K total
  Savings: $90/day

Tier 3 (50 programs): Avg 300 req/day = 15K total
  Savings: $0/day

Total:
  Monthly Savings: $13,950
  Annual Savings: $167,400

Fine-Tuning Investment: $500 (10 individual + 10 grouped)
ROI: 334x in first year
```

## Advantages of Multi-Program Approach

### 1. Automatic Resource Allocation
- High-value programs get individual models
- Medium-value programs share models (cost-effective)
- Low-value programs skip distillation (avoid waste)

### 2. Cross-Program Learning
- Tier 2 groups benefit from combined training data
- 7K examples (3 programs) > 2K examples (1 program)
- Better quality with shared costs

### 3. Independent Promotion
- Each program promotes when ready
- No "all or nothing" rollout
- Failed variants don't block others

### 4. Portfolio Optimization
- Focus resources on high-ROI programs
- Continuous improvement across portfolio
- Clear metrics per program and overall

### 5. Realistic ROI
- Small startup: $28K/year savings
- Medium startup: $100K/year savings
- Enterprise: $500K+/year savings

## Implementation Phases

### Phase 1: Core Infrastructure (Week 1-2)
- [ ] Database schema for multi-program tracking
- [ ] ProgramRegistry
- [ ] DistillationCoordinator
- [ ] ShadowExecutor + LLMJudge (from previous design)

### Phase 2: Tiering & Grouping (Week 3)
- [ ] TieredDistillationStrategy
- [ ] CrossProgramLearning
- [ ] Program similarity detection
- [ ] Grouped dataset creation

### Phase 3: Multi-Program A/B (Week 4)
- [ ] MultiProgramABRouter
- [ ] Per-program traffic allocation
- [ ] Per-program quality tracking
- [ ] Independent promotion engine

### Phase 4: CLI & Monitoring (Week 5)
- [ ] CLI commands (status, run, jobs, deploy, metrics, promote)
- [ ] Portfolio dashboard
- [ ] Cost analysis tools
- [ ] Alerting system

### Phase 5: Production Rollout (Week 6)
- [ ] Testing with 3-5 programs
- [ ] Documentation
- [ ] Runbooks
- [ ] Full deployment

## Success Metrics

### MVP Success (Week 6)
- [ ] 3+ programs distilled (1 individual, 2 grouped)
- [ ] Auto-promotion works for all tiers
- [ ] Cost reduction ≥40% on distilled programs
- [ ] Judge accuracy ≥90%

### Production Success (Month 3)
- [ ] 10+ programs distilled
- [ ] $10K+/month total savings
- [ ] <1% false promotion rate
- [ ] 100% autonomous operation

---

**Ready to implement this multi-program architecture!** 🚀

This design scales from 1 program (base case) to 100+ programs with intelligent tiering, grouping, and cost optimization.
