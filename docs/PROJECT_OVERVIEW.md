# LMDistill - Project Overview

## What is LMDistill?

LMDistill is a **standalone Python package** for autonomous LLM model distillation with multi-program portfolio management. It reduces LLM costs by 50-80% through automated fine-tuning, quality evaluation, and safe deployment.

### Key Innovation

Unlike traditional single-model distillation, LMDistill orchestrates distillation across your **entire program portfolio** (10-100+ programs) with intelligent tiering to maximize ROI.

---

## Architecture Principles

### 1. Standalone Service

LMDistill works as a **separate service** that integrates with your LLM application through a simple interface:

```python
# Your application provides: program_name, inputs, and execution results
# LMDistill handles: distillation, A/B testing, quality evaluation, promotion

from lmdistill import ShadowExecutor

# Execute with A/B testing
result, metadata = await shadow_executor.execute_with_shadow(
    program_name="sentiment_analysis",
    variant_id="variant-123",
    teacher_executor=your_teacher_model_call,
    student_executor=your_student_model_call,
    inputs={"text": "Product review..."},
)
```

### 2. Integration Points

**Minimal integration required:**

1. **Request/Response Collection** - Your app provides request/response pairs
2. **Model Selection** - LMDistill tells you which model to use (baseline or variant)
3. **Shadow Execution** - Run both teacher and student in parallel
4. **Background Judging** - LMDistill evaluates quality asynchronously

### 3. Database Schema

LMDistill maintains its own database (DuckDB by default) with 5 tables:

- `program_distillation_state` - Program configurations and tier assignments
- `model_variants` - Fine-tuned model variants (individual/grouped)
- `program_traffic_allocation` - Per-program A/B traffic splits
- `quality_judgments` - LLM-as-Judge evaluation results
- `program_variant_metrics` - Aggregated daily performance metrics

---

## Core Components

### 1. ProgramRegistry

Central registry for all distillation state:

```python
registry = ProgramRegistry("lmdistill.duckdb")
await registry.initialize()

# Register a program
await registry.create_or_update_program_state(ProgramState(
    program_name="sentiment_analysis",
    baseline_model="gpt-4o-mini",
    daily_requests=15000,
))

# Get program state
program = await registry.get_program_state("sentiment_analysis")
```

### 2. DistillationCoordinator

Orchestrates weekly distillation cycles:

```python
coordinator = DistillationCoordinator(
    registry=registry,
    teacher_model="gpt-4o-mini",
    base_student_model="gpt-4o-nano-2024-07-18",
)

# Run weekly cycle
result = await coordinator.run_distillation_cycle()

# Check for auto-promotion
promotions = await coordinator.check_promotions()
```

### 3. ShadowExecutor

Runs teacher and student in parallel with zero latency:

```python
shadow_executor = ShadowExecutor(
    registry=registry,
    judge=LLMJudge(model="gpt-4o-mini"),
)

# Execute with shadow
result, metadata = await shadow_executor.execute_with_shadow(
    program_name="sentiment_analysis",
    variant_id="variant-123",
    teacher_executor=teacher_call,
    student_executor=student_call,
    inputs=inputs,
)
```

### 4. LLMJudge

Teacher model evaluates student quality:

```python
judge = LLMJudge(model="gpt-4o-mini", temperature=0.1)

judgment = await judge.evaluate(
    program_name="sentiment_analysis",
    inputs={"text": "..."},
    teacher_output={"sentiment": "positive"},
    student_output={"sentiment": "positive"},
)

# Returns structured QualityJudgment with scores and verdict
```

### 5. TieredDistillationStrategy

Intelligent program grouping:

```python
strategy = TieredDistillationStrategy(registry=registry)

assignment = await strategy.assign_tiers([
    "program1",  # 15K req/day → Tier 1 (individual model)
    "program2",  # 5K req/day → Tier 2 (grouped model)
    "program3",  # 500 req/day → Tier 3 (skip distillation)
])
```

### 6. MultiProgramABRouter

Consistent user assignment for clean A/B tests:

```python
router = MultiProgramABRouter(registry=registry)

# Same user always gets same variant
model, variant_id = await router.select_model(
    program_name="sentiment_analysis",
    user_id="user-123",  # Hashed for consistent assignment
)
```

### 7. GradualRollout

Safe promotion with automatic rollback:

```python
rollout = GradualRollout(router=router, registry=registry)

# Gradual promotion: 10% → 50% → 100%
success = await rollout.promote_variant(
    program_name="sentiment_analysis",
    variant_id="variant-123",
    stages=[0.10, 0.50, 1.00],
    wait_seconds=86400,  # 24 hours between stages
)
```

---

## Weekly Distillation Cycle

### 1. Eligibility Check

```python
# Find programs eligible for distillation
eligible = await coordinator._find_eligible_programs()

# Criteria:
# - ≥1,000 total executions
# - ≥100 unique prompts
```

### 2. Tier Assignment

```python
# Assign to tiers based on volume
assignment = await strategy.assign_tiers(eligible)

# Tier 1: >10K req/day → Individual fine-tuned models
# Tier 2: 1-10K req/day → Grouped fine-tuned models
# Tier 3: <1K req/day → Skip (not cost-effective)
```

### 3. Fine-Tuning Job Creation

```python
# Create fine-tuning jobs
jobs = await coordinator._create_finetuning_jobs(assignment)

# For Tier 1: One job per program
# For Tier 2: One job per group (similar programs)
```

### 4. Deployment at 10% Traffic

```python
# Deploy variant with 10% traffic
await router.set_traffic(
    program_name="sentiment_analysis",
    variant_id="variant-123",
    traffic=0.10,
)
```

### 5. LLM Judge Evaluation

```python
# Adaptive sampling strategy
if total_judgments < 100:
    sample_rate = 1.0  # 100% early
elif total_judgments < 1000:
    sample_rate = 0.5  # 50% building
elif pass_rate >= 0.95:
    sample_rate = 0.1  # 10% confident
else:
    sample_rate = 1.0  # 100% if quality drops
```

### 6. Auto-Promotion

```python
# Check promotion criteria
promotions = await coordinator.check_promotions()

# Criteria:
# - ≥1,000 judgments collected
# - ≥95% pass rate
# - ≥0.90 average score
# - ≥50% cost reduction
# - p < 0.05 (statistically significant)

# Gradual rollout if criteria met
for promo in promotions:
    await coordinator.promote_variant(promo['program'], promo['variant_id'])
```

---

## Integration Example

### Full Integration with Your LLM App

```python
import asyncio
from lmdistill import (
    ProgramRegistry,
    DistillationCoordinator,
    ShadowExecutor,
    LLMJudge,
    MultiProgramABRouter,
)

# 1. Setup (once at startup)
registry = ProgramRegistry("lmdistill.duckdb")
await registry.initialize()

router = MultiProgramABRouter(registry=registry)
shadow_executor = ShadowExecutor(
    registry=registry,
    judge=LLMJudge(model="gpt-4o-mini"),
)

# 2. Handle user requests
async def handle_user_request(program_name: str, user_id: str, inputs: dict):
    # Select model (baseline or variant)
    model_name, variant_id = await router.select_model(
        program_name=program_name,
        user_id=user_id,
    )

    if variant_id:
        # Execute with shadow (A/B testing)
        result, metadata = await shadow_executor.execute_with_shadow(
            program_name=program_name,
            variant_id=variant_id,
            teacher_executor=lambda inp: your_teacher_model_call(inp),
            student_executor=lambda inp: your_student_model_call(inp, model_name),
            inputs=inputs,
        )
    else:
        # Just baseline model
        result = await your_teacher_model_call(inputs)

    return result

# 3. Run weekly distillation cycle (cron job)
async def weekly_distillation():
    coordinator = DistillationCoordinator(
        registry=registry,
        teacher_model="gpt-4o-mini",
        base_student_model="gpt-4o-nano-2024-07-18",
    )

    # Run cycle
    await coordinator.run_distillation_cycle()

    # Check for auto-promotion
    promotions = await coordinator.check_promotions()
    for promo in promotions:
        await coordinator.promote_variant(promo['program'], promo['variant_id'])
```

---

## Cost Savings Breakdown

### Example: 10-Program Portfolio

**Before LMDistill:**
- All programs use GPT-4o-mini ($0.0015/request)
- Total: 106K requests/day
- Cost: $159.75/day = $4,792/month

**After LMDistill:**
- High-volume programs → GPT-4o-nano fine-tuned ($0.0003/request)
- Medium-volume programs → Grouped fine-tuned model ($0.0003/request)
- Low-volume programs → Stay on GPT-4o-mini
- Judge cost (30% adaptive sampling): $0.00045/request

**Breakdown:**
- Student executions: 90K × $0.0003 = $27/day
- Judge evaluations: 27K × $0.0015 = $40.50/day
- Baseline (low volume): 16K × $0.0015 = $24/day
- **Total: $91.50/day = $2,745/month**

**Savings: $2,047/month ($24,564/year)**

---

## CLI Commands

```bash
# Check status
lmdistill status

# Register program
lmdistill register sentiment_analysis \
    --model gpt-4o-mini \
    --daily-requests 15000

# Run distillation cycle
lmdistill run

# Check jobs
lmdistill jobs --status training

# View metrics
lmdistill metrics sentiment_analysis --days 7

# Promote variant
lmdistill promote sentiment_analysis variant-123

# Rollback
lmdistill rollback sentiment_analysis

# Export metrics
lmdistill export --format csv --output metrics.csv
```

---

## Configuration

**`lmdistill.yaml`**:

```yaml
distillation:
  db_path: "lmdistill.duckdb"
  teacher_model: "gpt-4o-mini"
  base_student_model: "gpt-4o-nano-2024-07-18"

  tiering:
    tier1_threshold: 10000
    tier2_threshold: 1000

  judge:
    model: "gpt-4o-mini"
    temperature: 0.1
    adaptive_sampling: true

  promotion:
    min_judgments: 1000
    min_pass_rate: 0.95
    min_avg_score: 0.90
    min_cost_reduction: 0.50
```

---

## Next Steps

1. **Install**: `pip install lmdistill`
2. **Setup**: Register your programs
3. **Integrate**: Add shadow execution to your app
4. **Run**: Execute weekly distillation cycles
5. **Monitor**: Track metrics and promotions
6. **Save**: Enjoy 50-80% cost reduction!

See [README.md](../README.md) for detailed getting started guide.
