# Distillation System Integration Plan

## Overview

This document details how to integrate the multi-program distillation system into the existing LLMProgram codebase.

## Current Architecture Analysis

### Existing Components

**1. LLMProgram.py** (Core execution engine)
- `__call__(**kwargs)`: Main execution method
- Semantic cache integration (via agent)
- Logging to agent collector
- Metrics tracking
- User ID tracking (currently 'unknown')

**2. FineTuning System** (llmprogram/finetuning.py)
- `FineTuningManager`: Multi-provider abstraction
- `OpenAIFineTuningProvider`, `TogetherAIFineTuningProvider`: Provider implementations
- `DatasetValidator`: Dataset validation
- `FineTuningWorkflow`: End-to-end workflow orchestration

**3. Agent System** (llmprogram/agent/)
- `CollectorClient`: Fire-and-forget logging
- `RPCClient`: Semantic cache queries
- `ConsistentHashRouter`: Agent node routing
- DuckDB/S3 storage backends

**4. Configuration** (llmprogram/config.py)
- `EnvironmentConfig`: ~/.llmprogram/config.yaml
- Agent settings, cache settings, storage settings

**5. CLI** (llmprogram/cli.py)
- Uses `argparse` (not Click)
- Commands: run, analytics, dataset, finetune, web

## Integration Points

### 1. LLMProgram.py Integration

**Current Flow**:
```python
async def __call__(self, **kwargs):
    1. Generate execution_id
    2. Validate input
    3. Render template
    4. Check semantic cache → return if hit
    5. Call OpenAI API
    6. Validate output
    7. Log to agent
    8. Return result
```

**New Flow with Distillation**:
```python
async def __call__(self, user_id: Optional[str] = None, **kwargs):
    1. Generate execution_id
    2. Validate input
    3. Render template
    4. Check semantic cache → return if hit

    # NEW: Distillation router
    5. Select model via MultiProgramABRouter
       - If variant_id → Shadow execution (teacher + student)
       - Else → Baseline execution (teacher only)

    6. Execute selected model(s)
    7. Validate output
    8. Log to agent (with variant_id if applicable)
    9. Return result (student if shadow, teacher otherwise)
```

**Changes Needed**:

```python
# llmprogram/LLMProgram.py

class LLMProgram:
    def __init__(self, ...):
        # ... existing code ...

        # NEW: Distillation integration
        self.distillation_router: Optional[MultiProgramABRouter] = None
        self.shadow_executor: Optional[ShadowExecutor] = None
        self._distillation_enabled = False

    async def _init_agent_clients(self):
        # ... existing code ...

        # NEW: Initialize distillation components if enabled
        if self.env_config and self.env_config.is_distillation_enabled():
            await self._init_distillation()

    async def _init_distillation(self):
        """Initialize distillation components."""
        from llmprogram.distillation import (
            ProgramRegistry,
            MultiProgramABRouter,
            ShadowExecutor
        )

        # Get distillation database (separate from main agent DB)
        distill_db_path = self.env_config.get_distillation_db_path()
        import duckdb
        distill_db = duckdb.connect(distill_db_path)

        # Initialize registry and router
        registry = ProgramRegistry(distill_db)
        await registry.initialize()

        self.distillation_router = MultiProgramABRouter(registry)

        # Shadow executor needs judge queue
        # In production, this would be a shared queue (Redis)
        # For now, use in-memory queue
        judge_queue = asyncio.Queue()
        self.shadow_executor = ShadowExecutor(judge_queue)

        self._distillation_enabled = True
        logger.info("Distillation integration initialized")

    async def __call__(self, user_id: Optional[str] = None, **kwargs):
        """Execute the LLM program with the given inputs.

        Args:
            user_id: Optional user ID for consistent A/B assignment
            **kwargs: Input parameters
        """
        try:
            start_time = time.time()
            execution_id = str(uuid.uuid4())

            # Store user_id for logging
            effective_user_id = user_id or kwargs.get('user_id', 'unknown')

            # Validate input
            self._validate_input(kwargs)

            # Render template
            user_prompt = self._render_template(**kwargs)

            # Check semantic cache
            cached_result = await self._check_semantic_cache(
                execution_id, user_prompt, start_time, kwargs
            )
            if cached_result is not None:
                return cached_result

            # NEW: Check if distillation is enabled
            variant_id = None
            model_name = self.config['model']['name']

            if self._distillation_enabled and self.distillation_router:
                # Select model via router
                selected_model, variant_id = await self.distillation_router.select_model(
                    program_name=self.program_name,
                    user_id=effective_user_id
                )
                model_name = selected_model
                logger.debug(
                    f"Distillation router selected: model={model_name}, "
                    f"variant={variant_id or 'baseline'}"
                )

            # Prepare messages
            messages = [
                {"role": "system", "content": self.config['system_prompt']},
                {"role": "user", "content": user_prompt}
            ]

            # NEW: Execute with shadow if variant selected
            if variant_id and self.shadow_executor:
                result, response_metadata = await self._execute_with_shadow(
                    variant_id=variant_id,
                    messages=messages,
                    execution_id=execution_id
                )
            else:
                # Execute normally (baseline)
                result, response_metadata = await self._execute_baseline(
                    model_name=model_name,
                    messages=messages
                )

            # Validate output
            self._validate_output(result)

            # Update metrics
            execution_time = time.time() - start_time
            self._update_metrics(response_metadata, execution_time)

            # Log to agent (with variant_id if applicable)
            if self.agent_collector:
                asyncio.create_task(self._log_to_agent(
                    execution_id=execution_id,
                    kwargs=kwargs,
                    result=result,
                    user_prompt=user_prompt,
                    response_metadata=response_metadata,
                    execution_time=execution_time,
                    success=True,
                    user_id=effective_user_id,
                    variant_id=variant_id  # NEW: Include variant ID
                ))

            return result

        except Exception as e:
            logger.error(f"Program execution failed: {e}", exc_info=True)
            # ... existing error handling ...

    async def _execute_with_shadow(
        self,
        variant_id: str,
        messages: List[Dict],
        execution_id: str
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        """Execute with shadow (teacher + student in parallel)."""

        # Define executors for teacher and student
        async def teacher_executor(inputs):
            """Execute teacher model."""
            response = await self.client.chat.completions.create(
                model=self.config['model']['name'],  # Teacher model
                messages=messages,
                temperature=self.config['model']['temperature'],
                max_tokens=self.config['model']['max_tokens'],
                response_format={"type": self.config['model']['response_format']}
            )
            result = json.loads(response.choices[0].message.content)
            metadata = self._extract_response_metadata(response)
            return {'result': result, 'metadata': metadata}

        async def student_executor(inputs):
            """Execute student model (variant)."""
            # Get variant model name from router/registry
            # For now, this would be the fine-tuned model name
            # e.g., "ft:gpt-4o-nano:org:id:xxx"

            # TODO: Get actual student model name from registry
            student_model = "gpt-4o-nano-2024-07-18"  # Placeholder

            response = await self.client.chat.completions.create(
                model=student_model,
                messages=messages,
                temperature=self.config['model']['temperature'],
                max_tokens=self.config['model']['max_tokens'],
                response_format={"type": self.config['model']['response_format']}
            )
            result = json.loads(response.choices[0].message.content)
            metadata = self._extract_response_metadata(response)
            return {'result': result, 'metadata': metadata}

        # Shadow execution
        student_output, _ = await self.shadow_executor.execute_with_shadow(
            program_name=self.program_name,
            variant_id=variant_id,
            teacher_executor=teacher_executor,
            student_executor=student_executor,
            inputs={},  # Already in messages
            execution_id=execution_id
        )

        # Return student result
        return student_output['result'], student_output['metadata']

    async def _execute_baseline(
        self,
        model_name: str,
        messages: List[Dict]
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        """Execute baseline model (no shadow)."""
        response = await self.client.chat.completions.create(
            model=model_name,
            messages=messages,
            temperature=self.config['model']['temperature'],
            max_tokens=self.config['model']['max_tokens'],
            response_format={"type": self.config['model']['response_format']}
        )

        result = json.loads(response.choices[0].message.content)
        metadata = self._extract_response_metadata(response)

        return result, metadata

    def _extract_response_metadata(self, response) -> Dict[str, Any]:
        """Extract metadata from OpenAI response."""
        metadata = {}
        if hasattr(response, 'usage'):
            metadata['usage'] = {
                'completion_tokens': response.usage.completion_tokens,
                'prompt_tokens': response.usage.prompt_tokens,
                'total_tokens': response.usage.total_tokens
            }
        return metadata
```

### 2. Configuration Integration

**Add to config.py**:

```python
# llmprogram/config.py

class EnvironmentConfig:
    def _set_defaults(self):
        self.config = {
            # ... existing config ...

            # NEW: Distillation configuration
            'distillation': {
                'enabled': False,
                'db_path': 'llmprogram_distillation.duckdb',

                # Model configuration
                'teacher_model': 'gpt-4o-mini',
                'base_student_model': 'gpt-4o-nano-2024-07-18',

                # Tiering
                'tier1_threshold': 10000,  # req/day
                'tier2_threshold': 1000,
                'tier2_group_size': 3,

                # Eligibility
                'min_executions': 1000,
                'min_unique_prompts': 100,

                # LLM Judge
                'judge': {
                    'model': 'gpt-4o-mini',
                    'temperature': 0.1,
                    'queue_type': 'memory',  # 'memory' or 'redis'
                    'redis_url': None,
                    'workers': 4
                },

                # Adaptive sampling
                'sampling': {
                    'early_phase_samples': 100,
                    'confidence_phase_samples': 1000,
                    'high_confidence_rate': 0.10
                },

                # Promotion criteria
                'promotion': {
                    'min_judgments': 1000,
                    'min_pass_rate': 0.95,
                    'min_avg_score': 0.90,
                    'min_cost_reduction': 0.50,
                    'max_p_value': 0.05
                },

                # Gradual rollout
                'rollout': {
                    'stages': [0.10, 0.50, 1.00],
                    'stage_wait_hours': 24
                }
            }
        }

    def is_distillation_enabled(self) -> bool:
        """Check if distillation is enabled."""
        return self.config.get('distillation', {}).get('enabled', False)

    def get_distillation_db_path(self) -> str:
        """Get distillation database path."""
        return self.config.get('distillation', {}).get(
            'db_path',
            'llmprogram_distillation.duckdb'
        )

    def get_distillation_config(self) -> Dict[str, Any]:
        """Get full distillation configuration."""
        return self.config.get('distillation', {})
```

### 3. Fine-Tuning Integration

**Connect to DistillationCoordinator**:

```python
# llmprogram/distillation/coordinator.py

class DistillationCoordinator:
    def __init__(
        self,
        registry: ProgramRegistry,
        strategy: TieredDistillationStrategy,
        router: MultiProgramABRouter,
        finetuning_manager: 'FineTuningManager',  # <-- Existing manager
        ...
    ):
        self.finetuning_manager = finetuning_manager
        # ... rest of init ...

    async def _create_individual_job(self, program: str) -> Optional[Dict]:
        """Create fine-tuning job using existing FineTuningManager."""

        # Collect training data
        dataset = await self._collect_training_data([program])

        if len(dataset) < 100:
            return None

        # Create variant
        variant_id = f"variant-{program}-{uuid.uuid4().hex[:8]}"
        variant = Variant(...)
        await self.registry.create_variant(variant)

        # Prepare training file
        training_file_path = await self._prepare_training_file(dataset, program)

        # Create fine-tuning job via FineTuningManager
        from llmprogram.finetuning import (
            FineTuningProvider,
            FineTuningMethod,
            DatasetConfig,
            ModelConfig
        )

        dataset_config = DatasetConfig(file_path=training_file_path)
        model_config = ModelConfig(
            base_model=self.base_model,
            provider=FineTuningProvider.OPENAI,
            method=FineTuningMethod.SFT
        )

        # Start fine-tuning job
        job = await self.finetuning_manager.create_job(
            provider=FineTuningProvider.OPENAI,
            model_config=model_config,
            dataset_config=dataset_config
        )

        # Store job info in variant
        variant.training_job_id = job.job_id
        await self.registry.create_variant(variant)

        return {
            "variant_id": variant_id,
            "program_name": program,
            "fine_tuning_job": job,
            "dataset_size": len(dataset)
        }
```

### 4. Metrics Collection

**Add daily aggregation task**:

```python
# llmprogram/distillation/metrics_aggregator.py

import asyncio
from datetime import date, datetime
from typing import List
import logging

from .registry import ProgramRegistry
from .models import VariantMetrics

logger = logging.getLogger(__name__)


class MetricsAggregator:
    """Aggregate daily metrics for variants."""

    def __init__(self, registry: ProgramRegistry):
        self.registry = registry

    async def aggregate_daily(self, target_date: date = None) -> None:
        """
        Aggregate metrics for a specific date.

        Args:
            target_date: Date to aggregate (default: yesterday)
        """
        if not target_date:
            target_date = date.today() - timedelta(days=1)

        logger.info(f"Aggregating metrics for {target_date}")

        # Get all programs
        programs = await self.registry.get_all_programs()

        for program in programs:
            # Get active variants
            variants = await self.registry.get_active_variants_for_program(program)

            for variant in variants:
                try:
                    # Aggregate judgments for this day
                    metrics = await self._compute_daily_metrics(
                        program,
                        variant.variant_id,
                        target_date
                    )

                    if metrics:
                        await self.registry.update_variant_metrics(metrics)
                        logger.info(
                            f"Aggregated metrics for {program}/{variant.variant_id}: "
                            f"{metrics.total_judgments} judgments, "
                            f"{metrics.pass_rate:.1%} pass rate"
                        )

                except Exception as e:
                    logger.error(
                        f"Failed to aggregate metrics for {program}/{variant.variant_id}: {e}"
                    )

    async def _compute_daily_metrics(
        self,
        program_name: str,
        variant_id: str,
        target_date: date
    ) -> Optional[VariantMetrics]:
        """Compute aggregated metrics from judgments."""
        # This would query quality_judgments table
        # and compute aggregates

        # Placeholder implementation
        judgments = await self.registry.get_variant_judgments(
            variant_id,
            limit=None  # Get all for this day
        )

        if not judgments:
            return None

        # Filter by date
        day_judgments = [
            j for j in judgments
            if j.judged_at.date() == target_date
        ]

        if not day_judgments:
            return None

        # Compute aggregates
        total_judgments = len(day_judgments)
        pass_count = sum(1 for j in day_judgments if j.verdict.value == 'pass')
        fail_count = total_judgments - pass_count

        avg_overall = sum(j.overall_score for j in day_judgments) / total_judgments
        avg_correctness = sum(j.correctness_score for j in day_judgments) / total_judgments
        avg_completeness = sum(j.completeness_score for j in day_judgments) / total_judgments
        avg_format = sum(j.format_score for j in day_judgments) / total_judgments

        judge_cost = sum(j.judge_cost for j in day_judgments)

        return VariantMetrics(
            program_name=program_name,
            variant_id=variant_id,
            date=target_date,
            total_judgments=total_judgments,
            pass_count=pass_count,
            fail_count=fail_count,
            avg_overall_score=avg_overall,
            avg_correctness=avg_correctness,
            avg_completeness=avg_completeness,
            avg_format=avg_format,
            judge_cost=judge_cost
        )


# Daily cron job
async def run_daily_aggregation():
    """Run daily metrics aggregation (cron job)."""
    import duckdb

    db = duckdb.connect("llmprogram_distillation.duckdb")
    registry = ProgramRegistry(db)
    await registry.initialize()

    aggregator = MetricsAggregator(registry)
    await aggregator.aggregate_daily()
```

### 5. CLI Commands

**Add distillation commands**:

```python
# llmprogram/cli.py

# Add distillation subparser
subparsers = parser.add_subparsers(dest='command', help='Available commands')

# ... existing subparsers ...

# NEW: Distillation commands
distill_parser = subparsers.add_parser('distill', help='Distillation management')
distill_subparsers = distill_parser.add_subparsers(dest='distill_command')

# distill status
status_parser = distill_subparsers.add_parser('status', help='Show portfolio status')
status_parser.add_argument('--program', help='Show status for specific program')

# distill run
run_parser = distill_subparsers.add_parser('run', help='Run distillation cycle')
run_parser.add_argument('--dry-run', action='store_true', help='Show what would be done')

# distill metrics
metrics_parser = distill_subparsers.add_parser('metrics', help='Show variant metrics')
metrics_parser.add_argument('program', help='Program name')
metrics_parser.add_argument('--variant', help='Variant ID')
metrics_parser.add_argument('--days', type=int, default=7, help='Days to look back')

# distill promote
promote_parser = distill_subparsers.add_parser('promote', help='Promote a variant')
promote_parser.add_argument('program', help='Program name')
promote_parser.add_argument('variant_id', help='Variant ID to promote')
promote_parser.add_argument('--force', action='store_true', help='Skip checks')

# distill register
register_parser = distill_subparsers.add_parser('register', help='Register a program')
register_parser.add_argument('program', help='Program name')
register_parser.add_argument('--baseline-model', default='gpt-4o-mini')
register_parser.add_argument('--daily-requests', type=int, required=True)


# Implementation functions
async def distill_status_command(args):
    """Show portfolio status."""
    import duckdb
    from llmprogram.distillation import ProgramRegistry

    db = duckdb.connect("llmprogram_distillation.duckdb")
    registry = ProgramRegistry(db)
    await registry.initialize()

    if args.program:
        # Show specific program
        state = await registry.get_program_state(args.program)
        if not state:
            print(f"Program '{args.program}' not found")
            return

        print(f"\nProgram: {args.program}")
        print(f"  Tier: {state.tier or 'Unassigned'}")
        print(f"  Baseline: {state.baseline_model}")
        print(f"  Daily requests: {state.daily_requests_avg:,}")
        print(f"  Promoted variant: {state.promoted_variant_id or 'None'}")

        # Show variants
        variants = await registry.get_active_variants_for_program(args.program)
        if variants:
            print(f"\n  Active Variants:")
            for v in variants:
                print(f"    - {v.variant_id}: {v.status.value}")

    else:
        # Show all programs
        programs = await registry.get_all_programs()

        print(f"\nProgram Portfolio ({len(programs)} programs)")
        print("=" * 60)

        for program in programs:
            state = await registry.get_program_state(program)
            if state:
                status = "✓" if state.promoted_variant_id else " "
                print(f"{status} {program:30} Tier {state.tier or '?'}  "
                      f"{state.daily_requests_avg:>6,} req/day")


async def distill_run_command(args):
    """Run distillation cycle."""
    from llmprogram.distillation import (
        ProgramRegistry, TieredDistillationStrategy,
        MultiProgramABRouter, DistillationCoordinator
    )
    from llmprogram.finetuning import FineTuningManager
    import duckdb

    db = duckdb.connect("llmprogram_distillation.duckdb")
    registry = ProgramRegistry(db)
    await registry.initialize()

    strategy = TieredDistillationStrategy(registry)
    router = MultiProgramABRouter(registry)
    finetune_manager = FineTuningManager()

    coordinator = DistillationCoordinator(
        registry, strategy, router, finetune_manager
    )

    print("Starting distillation cycle...")
    result = await coordinator.run_distillation_cycle()

    print(f"\nCycle complete:")
    print(f"  Eligible programs: {result['eligible_programs']}")
    print(f"  Jobs created: {result['jobs_created']}")


async def distill_promote_command(args):
    """Promote a variant."""
    # Similar implementation...
    pass


# Add to main()
def main():
    # ... existing code ...

    if args.command == 'distill':
        if args.distill_command == 'status':
            asyncio.run(distill_status_command(args))
        elif args.distill_command == 'run':
            asyncio.run(distill_run_command(args))
        elif args.distill_command == 'metrics':
            asyncio.run(distill_metrics_command(args))
        elif args.distill_command == 'promote':
            asyncio.run(distill_promote_command(args))
        elif args.distill_command == 'register':
            asyncio.run(distill_register_command(args))
        else:
            distill_parser.print_help()
```

## Integration Roadmap

### Phase 1: Core Integration (Week 1)
- [ ] Update `EnvironmentConfig` with distillation settings
- [ ] Modify `LLMProgram.__call__()` to support user_id parameter
- [ ] Add `_init_distillation()` method
- [ ] Implement `_execute_with_shadow()` and `_execute_baseline()`
- [ ] Update `_log_to_agent()` to include variant_id

### Phase 2: Fine-Tuning Connection (Week 2)
- [ ] Connect `DistillationCoordinator` to `FineTuningManager`
- [ ] Implement `_collect_training_data()` from agent logs
- [ ] Test fine-tuning job creation end-to-end

### Phase 3: Metrics & CLI (Week 3)
- [ ] Implement `MetricsAggregator`
- [ ] Add CLI commands (`distill status/run/metrics/promote`)
- [ ] Set up daily cron job for metrics aggregation

### Phase 4: Testing & Deployment (Week 4)
- [ ] End-to-end integration test
- [ ] Load testing with shadow execution
- [ ] Documentation updates
- [ ] Production deployment guide

## Configuration Example

```yaml
# ~/.llmprogram/config.yaml

agent:
  enabled: true
  collector_address: "ipc:///tmp/llmprogram_collector.ipc"
  rpc_address: "ipc:///tmp/llmprogram_rpc.ipc"

distillation:
  enabled: true
  db_path: "llmprogram_distillation.duckdb"

  # Models
  teacher_model: "gpt-4o-mini"
  base_student_model: "gpt-4o-nano-2024-07-18"

  # Tiering
  tier1_threshold: 10000
  tier2_threshold: 1000
  tier2_group_size: 3

  # Judge
  judge:
    model: "gpt-4o-mini"
    temperature: 0.1
    workers: 4

  # Promotion
  promotion:
    min_judgments: 1000
    min_pass_rate: 0.95
    min_avg_score: 0.90
    min_cost_reduction: 0.50
```

## Usage Example

```python
import asyncio
from llmprogram.LLMProgram import LLMProgram

async def main():
    # Load program
    async with LLMProgram("examples/programs/sentiment.yaml") as program:
        # Execute with user ID for consistent A/B assignment
        result = await program(
            user_id="user_123",
            text="I love this product!"
        )
        print(result)

asyncio.run(main())
```

## Migration Strategy

### For Existing Users

1. **No breaking changes**: Distillation is opt-in
2. **Enable gradually**: Add `distillation.enabled: true` to config
3. **Register programs**: Use `llmprogram distill register`
4. **Monitor**: Use `llmprogram distill status` to track progress
5. **Promote when ready**: System auto-promotes based on criteria

### Backwards Compatibility

- All existing code continues to work without changes
- Distillation only activates when:
  1. `distillation.enabled: true` in config
  2. Program is registered in distillation registry
  3. User ID is provided (optional but recommended)

## Next Steps

1. Review this integration plan
2. Approve approach
3. Begin Phase 1 implementation
4. Iterate based on testing feedback

---

**Integration complexity**: Medium
**Estimated effort**: 4 weeks
**Risk level**: Low (opt-in, backwards compatible)
**Value**: High (50% cost reduction at scale)
