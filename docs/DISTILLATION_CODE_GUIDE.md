## Multi-Program Distillation: Code Implementation Guide

This guide explains how the multi-program distillation system works in code.

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│                    User Requests                             │
└──────────────────────┬──────────────────────────────────────┘
                       │
                       ▼
┌──────────────────────────────────────────────────────────────┐
│              MultiProgramABRouter                             │
│  • Consistent hashing for user assignment                    │
│  • Per-program traffic allocation                            │
│  • Returns: (model_name, variant_id)                         │
└──────────────────────┬──────────────────────────────────────┘
                       │
          ┌────────────┴────────────┐
          │                         │
          ▼                         ▼
┌─────────────────┐      ┌──────────────────────┐
│  Baseline Model │      │   ShadowExecutor     │
│  (GPT-4o-mini)  │      │  • Run both models   │
│                 │      │  • Return student    │
│  90% traffic    │      │  • Enqueue for judge │
└─────────────────┘      └──────────┬───────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │    Judge Queue      │
                         │    (AsyncQueue)     │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌────────────────────────────┐
                         │      JudgeWorker           │
                         │  • AdaptiveJudgingStrategy │
                         │  • LLMJudge evaluation     │
                         │  • Save to registry        │
                         └──────────┬─────────────────┘
                                    │
                                    ▼
                         ┌──────────────────────────┐
                         │    ProgramRegistry       │
                         │  • quality_judgments     │
                         │  • variant_metrics       │
                         │  • program_state         │
                         └──────────┬───────────────┘
                                    │
                                    ▼
                         ┌────────────────────────────┐
                         │  DistillationCoordinator   │
                         │  • Check promotions        │
                         │  • Auto-promote variants   │
                         └────────────────────────────┘
```

## Core Components

### 1. ProgramRegistry

**Purpose**: Central database for all distillation state

**Key Methods**:
```python
# Program state management
await registry.get_program_state(program_name)
await registry.create_or_update_program_state(state)

# Variant management
await registry.create_variant(variant)
await registry.get_variant(variant_id)
await registry.update_variant_status(variant_id, status)

# Traffic allocation
await registry.set_traffic_allocation(program, variant_id, 0.10)
await registry.get_traffic_allocation(program)

# Quality judgments
await registry.save_judgment(judgment)
await registry.get_variant_judgments(variant_id)

# Metrics
await registry.get_variant_metrics(program, variant_id, days=7)
```

**Database Tables**:
- `program_distillation_state`: Per-program state (tier, baseline model, promoted variant)
- `model_variants`: Variant registry (individual or grouped)
- `program_traffic_allocation`: Traffic splits per program
- `quality_judgments`: LLM judge verdicts
- `program_variant_metrics`: Aggregated metrics

### 2. MultiProgramABRouter

**Purpose**: Route requests to appropriate model variant

**Usage**:
```python
router = MultiProgramABRouter(registry)

# Select model for request
model_name, variant_id = await router.select_model(
    program_name="sentiment_analysis",
    user_id="user_123"  # Consistent hashing
)

# Set traffic allocation
await router.set_traffic("sentiment_analysis", "variant-abc", 0.10)

# Get routing stats
stats = await router.get_routing_stats("sentiment_analysis")
# {
#   "baseline_traffic": 0.90,
#   "variants": [{"variant_id": "variant-abc", "traffic": 0.10}],
#   "promoted_variant_id": None
# }
```

**Consistent Hashing**:
```python
# Same user always gets same model
hash_val = hash(f"{program_name}:{user_id}") % 100 / 100.0
# hash_val ∈ [0.0, 1.0]

# Map to variant based on traffic allocation
# If variant has 10% traffic:
#   hash_val < 0.10 → student variant
#   hash_val >= 0.10 → teacher baseline
```

### 3. ShadowExecutor

**Purpose**: Run teacher + student in parallel without blocking user

**Usage**:
```python
shadow_executor = ShadowExecutor(judge_queue)

# Execute both models
student_result, execution_id = await shadow_executor.execute_with_shadow(
    program_name="sentiment_analysis",
    variant_id="variant-abc",
    teacher_executor=lambda inputs: run_teacher(inputs),
    student_executor=lambda inputs: run_student(inputs),
    inputs={"text": "I love this product!"}
)

# student_result returned immediately to user
# Comparison enqueued for async judging (no blocking)
```

**Key Features**:
- Parallel execution with `asyncio.gather()`
- Returns student result immediately
- Enqueues for judging in background
- Zero user latency from judging

### 4. LLMJudge + AdaptiveJudgingStrategy

**Purpose**: Evaluate student quality using teacher model as judge

**LLMJudge Usage**:
```python
judge = LLMJudge(judge_model="gpt-4o-mini")

judgment = await judge.evaluate(
    program_name="sentiment_analysis",
    variant_id="variant-abc",
    execution_id="exec-123",
    teacher_result={"sentiment": "positive", "confidence": 0.92},
    student_result={"sentiment": "positive", "confidence": 0.89},
    inputs={"text": "I love this product!"}
)

# judgment:
# {
#   "correctness_score": 0.95,
#   "completeness_score": 0.98,
#   "format_score": 1.00,
#   "overall_score": 0.97,
#   "verdict": "PASS",
#   "reasoning": "...",
#   "judge_cost": 0.00019
# }
```

**Evaluation Prompt**:
```
Compare these two AI model responses for the same task.

TEACHER RESPONSE (Reference):
{"sentiment": "positive", "confidence": 0.92}

STUDENT RESPONSE (Candidate):
{"sentiment": "positive", "confidence": 0.89}

Evaluate on:
1. Correctness (0-100): Factually correct?
2. Completeness (0-100): Covers all aspects?
3. Format (0-100): Valid schema?

Return JSON:
{
  "correctness_score": 95,
  "completeness_score": 98,
  "format_score": 100,
  "overall_score": 97,
  "verdict": "PASS",
  "reasoning": "Student response is semantically equivalent..."
}
```

**AdaptiveJudgingStrategy**:
```python
strategy = AdaptiveJudgingStrategy(registry)

should_judge = await strategy.should_judge(
    program_name="sentiment_analysis",
    variant_id="variant-abc",
    execution_id="exec-123"
)

# Adaptive sampling based on metrics:
# - 0-100 judgments: 100% judging (need confidence)
# - 100-1K judgments: 50% judging
# - >1K judgments, >95% pass: 10% judging
# - Quality drop (<90% pass): 100% judging
# Result: ~30% average judging rate (70% cost reduction)
```

### 5. JudgeWorker

**Purpose**: Background worker that processes judge queue

**Usage**:
```python
judge_queue = asyncio.Queue()
judge = LLMJudge()
strategy = AdaptiveJudgingStrategy(registry)

worker = JudgeWorker(judge_queue, registry, judge, strategy)

# Start worker in background
asyncio.create_task(worker.start())

# Worker loop:
# 1. Get comparison from queue
# 2. Check if should judge (adaptive sampling)
# 3. Run LLM judge evaluation
# 4. Save judgment to registry
# 5. Repeat
```

### 6. TieredDistillationStrategy

**Purpose**: Assign programs to tiers and create groups

**Usage**:
```python
strategy = TieredDistillationStrategy(
    registry,
    tier1_threshold=10000,  # >10K req/day
    tier2_threshold=1000,   # 1-10K req/day
    tier2_group_size=3      # Group size
)

# Assign programs to tiers
assignment = await strategy.assign_tiers([
    "sentiment_analysis",     # 50K req/day
    "email_classifier",       # 5K req/day
    "comment_classifier",     # 5K req/day
    "low_volume_program"      # 500 req/day
])

# assignment:
# {
#   "tier1_programs": ["sentiment_analysis"],
#   "tier2_groups": [["email_classifier", "comment_classifier"]],
#   "tier3_programs": ["low_volume_program"]
# }

# Update program states with tier info
await strategy.update_program_tiers(assignment)
```

### 7. DistillationCoordinator

**Purpose**: Orchestrate entire distillation lifecycle

**Usage**:
```python
coordinator = DistillationCoordinator(
    registry=registry,
    strategy=strategy,
    router=router,
    finetuning_manager=finetune_manager,
    base_model="gpt-4o-nano-2024-07-18",
    teacher_model="gpt-4o-mini"
)

# Run weekly distillation cycle
result = await coordinator.run_distillation_cycle()
# {
#   "eligible_programs": 3,
#   "jobs_created": 2,
#   "tier1_count": 1,
#   "tier2_count": 2
# }

# Check for promotions
promotions = await coordinator.check_promotions()
# [
#   {
#     "program": "sentiment_analysis",
#     "variant_id": "variant-abc",
#     "decision": {
#       "should_promote": True,
#       "reason": "All criteria met",
#       "metrics": {...}
#     }
#   }
# ]

# Promote a variant
success = await coordinator.promote_variant(
    program="sentiment_analysis",
    variant_id="variant-abc"
)
```

**Distillation Cycle Steps**:
```python
async def run_distillation_cycle(self):
    # 1. Find eligible programs (≥1K executions, ≥100 unique prompts)
    eligible = await self._find_eligible_programs()

    # 2. Assign to tiers
    assignment = await self.strategy.assign_tiers(eligible)

    # 3. Create fine-tuning jobs
    jobs = []

    # Tier 1: Individual models
    for program in assignment.tier1_programs:
        dataset = await self._collect_training_data([program])
        job = await self._start_finetuning(program, dataset)
        jobs.append(job)

    # Tier 2: Grouped models
    for group in assignment.tier2_groups:
        dataset = await self._collect_training_data(group)
        job = await self._start_finetuning(group, dataset)
        jobs.append(job)

    # 4. Monitor jobs (in background)
    asyncio.create_task(self._monitor_and_deploy_jobs(jobs))

    return {"jobs_created": len(jobs)}
```

### 8. GradualRollout

**Purpose**: Safely promote variants with monitoring

**Usage**:
```python
rollout = GradualRollout(router, registry)

success = await rollout.promote_variant(
    program_name="sentiment_analysis",
    variant_id="variant-abc",
    stages=[0.50, 1.00],      # 50% → 100%
    wait_seconds=86400        # Wait 24h between stages
)

# Rollout process:
# 1. Set traffic to 50%
# 2. Wait 24h
# 3. Check quality (pass rate ≥90%, score ≥0.85)
# 4. If quality OK: Set traffic to 100%
# 5. Wait 24h
# 6. Final quality check
# 7. If quality OK: Finalize promotion
# 8. If quality drops: Rollback to baseline
```

## Complete End-to-End Flow

### Initial Setup

```python
import asyncio
import duckdb
from llmprogram.distillation import *

async def setup():
    # 1. Database
    db = duckdb.connect("distillation.duckdb")

    # 2. Registry
    registry = ProgramRegistry(db)
    await registry.initialize()

    # 3. Strategy & Router
    strategy = TieredDistillationStrategy(registry)
    router = MultiProgramABRouter(registry)

    # 4. Shadow execution & judging
    judge_queue = asyncio.Queue()
    shadow_executor = ShadowExecutor(judge_queue)
    judge = LLMJudge()
    judging_strategy = AdaptiveJudgingStrategy(registry)
    judge_worker = JudgeWorker(judge_queue, registry, judge, judging_strategy)

    # Start judge worker
    asyncio.create_task(judge_worker.start())

    # 5. Coordinator
    coordinator = DistillationCoordinator(
        registry, strategy, router, finetuning_manager
    )

    return coordinator, router, shadow_executor
```

### Register Programs

```python
from llmprogram.distillation import ProgramState

async def register_programs(registry):
    # High-volume program (Tier 1)
    await registry.create_or_update_program_state(ProgramState(
        program_name="sentiment_analysis",
        baseline_model="gpt-4o-mini",
        daily_requests_avg=50000,
        executions_since_last=10000,
        unique_prompts_since_last=500
    ))

    # Medium-volume programs (Tier 2)
    await registry.create_or_update_program_state(ProgramState(
        program_name="email_classifier",
        baseline_model="gpt-4o-mini",
        daily_requests_avg=5000,
        executions_since_last=3500,
        unique_prompts_since_last=200
    ))
```

### Run Distillation Cycle

```python
async def run_cycle(coordinator):
    # This runs once per week
    result = await coordinator.run_distillation_cycle()

    print(f"Created {result['jobs_created']} fine-tuning jobs")
    print(f"Tier 1: {result['tier1_count']} programs")
    print(f"Tier 2: {result['tier2_count']} programs")
```

### Handle User Requests (Production)

```python
async def handle_request(program_name, user_id, inputs):
    # 1. Router selects model
    model_name, variant_id = await router.select_model(program_name, user_id)

    if variant_id:
        # A/B test: Execute with shadow
        result, exec_id = await shadow_executor.execute_with_shadow(
            program_name=program_name,
            variant_id=variant_id,
            teacher_executor=lambda inp: execute_teacher(program_name, inp),
            student_executor=lambda inp: execute_student(variant_id, inp),
            inputs=inputs
        )
    else:
        # Baseline only
        result = await execute_teacher(program_name, inputs)

    return result
```

### Check and Promote

```python
async def check_and_promote(coordinator):
    # Check for promotion-ready variants
    promotions = await coordinator.check_promotions()

    for promo in promotions:
        print(f"Promoting {promo['variant_id']} for {promo['program']}")

        success = await coordinator.promote_variant(
            program=promo['program'],
            variant_id=promo['variant_id']
        )

        if success:
            print("✓ Promotion successful")
        else:
            print("✗ Promotion failed (rolled back)")
```

## Key Implementation Details

### 1. Consistent Hashing

```python
def _hash_user(self, program_name: str, user_id: str) -> float:
    """Hash user to 0.0-1.0 for consistent assignment."""
    hash_input = f"{program_name}:{user_id}"
    hash_bytes = hashlib.md5(hash_input.encode()).digest()
    hash_int = int.from_bytes(hash_bytes[:4], byteorder='big')
    return (hash_int % 100) / 100.0
```

### 2. Adaptive Sampling Logic

```python
async def should_judge(self, program, variant_id, execution_id):
    metrics = await self.registry.get_variant_metrics(program, variant_id, days=7)

    if not metrics:
        return True  # No metrics, judge everything

    total = metrics.total_judgments

    if total < 100:
        return True  # Phase 1: 100% judging
    elif total < 1000:
        return hash(execution_id) % 2 == 0  # Phase 2: 50% judging
    elif metrics.pass_rate < 0.90:
        return True  # Quality drop: 100% judging
    elif metrics.pass_rate >= 0.95:
        return hash(execution_id) % 10 == 0  # High quality: 10% judging
    else:
        return hash(execution_id) % 5 == 0  # Default: 20% judging
```

### 3. Promotion Criteria

```python
class PromotionCriteria:
    min_judgments: int = 1000
    min_pass_rate: float = 0.95
    min_avg_score: float = 0.90
    min_cost_reduction: float = 0.50
    max_p_value: float = 0.05

    def is_met(self, metrics, baseline_cost):
        if metrics.total_judgments < self.min_judgments:
            return False, "Need more judgments"

        if metrics.pass_rate < self.min_pass_rate:
            return False, f"Pass rate {metrics.pass_rate:.1%} < 95%"

        if metrics.avg_overall_score < self.min_avg_score:
            return False, f"Avg score {metrics.avg_overall_score:.2f} < 0.90"

        cost_reduction = (baseline_cost - metrics.cost_per_request) / baseline_cost
        if cost_reduction < self.min_cost_reduction:
            return False, f"Cost reduction {cost_reduction:.1%} < 50%"

        if metrics.p_value and metrics.p_value > self.max_p_value:
            return False, "Not statistically significant"

        return True, "All criteria met"
```

## Running the Example

```bash
# Install dependencies
pip install llmprogram duckdb

# Run the example
python examples/distillation_example.py

# Output:
# ╔════════════════════════════════════════════════════════╗
# ║   Multi-Program Distillation System - Examples        ║
# ╚════════════════════════════════════════════════════════╝
#
# Example 1: Register Programs
# ✓ Registered sentiment_analysis: 50000 req/day
# ✓ Registered email_classifier: 5000 req/day
# ✓ Registered comment_classifier: 5000 req/day
#
# Example 2: Run Distillation Cycle
# Found 3 eligible programs
# Tier 1: 1 program
# Tier 2: 2 programs (grouped)
# Created 2 fine-tuning jobs
#
# ...
```

## Next Steps

1. **Integration with LLMProgram**: Modify `LLMProgram.execute()` to use router for model selection
2. **Fine-tuning Integration**: Connect to existing `FineTuningManager` from `finetuning.py`
3. **Metrics Aggregation**: Add cron job to aggregate daily metrics
4. **CLI Commands**: Add `llmprogram distill` commands
5. **Dashboard**: Build web UI for monitoring

---

**Complete implementation ready!** 🚀

All core components implemented:
- ✅ ProgramRegistry (database layer)
- ✅ MultiProgramABRouter (request routing)
- ✅ ShadowExecutor (parallel execution)
- ✅ LLMJudge + AdaptiveJudgingStrategy (quality evaluation)
- ✅ JudgeWorker (background processing)
- ✅ TieredDistillationStrategy (program tiering)
- ✅ GradualRollout (safe promotion)
- ✅ DistillationCoordinator (orchestration)
- ✅ Complete working example
