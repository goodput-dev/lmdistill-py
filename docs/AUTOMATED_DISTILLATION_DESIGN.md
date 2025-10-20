# Automated Model Distillation & A/B Testing Design

> **📌 Status**: HISTORICAL - Original Design Document
> **Current Version**: See [MULTI_PROGRAM_DISTILLATION.md](MULTI_PROGRAM_DISTILLATION.md) for the current multi-program architecture
> **Purpose**: This document describes the original single-program design concepts and A/B testing infrastructure

---

## Executive Summary

This document outlines a comprehensive design for **automated model distillation** - starting with expensive, capable models (e.g., GPT-4) and progressively fine-tuning cheaper models (e.g., GPT-4o-nano) to match performance, with built-in A/B testing for validation.

**Goal**: Start costly, automatically distill to cheapest model while maintaining quality.

---

## 1. Architecture Overview

### 1.1 Core Concept: Progressive Distillation Pipeline

```
┌─────────────────────────────────────────────────────────────────┐
│                    DISTILLATION PIPELINE                         │
│                                                                   │
│  [Production Traffic]                                            │
│         ↓                                                        │
│  ┌──────────────────────────┐                                   │
│  │  A/B Router              │                                   │
│  │  - Traffic splitting     │                                   │
│  │  - Model selection       │                                   │
│  └──────────────────────────┘                                   │
│         ↓           ↓                                           │
│    [Model A]    [Model B]                                       │
│    GPT-4        GPT-4o-nano (fine-tuned)                       │
│         ↓           ↓                                           │
│  ┌──────────────────────────┐                                   │
│  │  Analytics & Comparison  │                                   │
│  │  - Quality metrics       │                                   │
│  │  - Cost tracking         │                                   │
│  │  - Performance analysis  │                                   │
│  └──────────────────────────┘                                   │
│         ↓                                                        │
│  ┌──────────────────────────┐                                   │
│  │  Auto Fine-Tuning        │                                   │
│  │  - Dataset generation    │                                   │
│  │  - Quality filtering     │                                   │
│  │  - Job scheduling        │                                   │
│  │  - Model deployment      │                                   │
│  └──────────────────────────┘                                   │
│         ↓                                                        │
│  [New Fine-Tuned Model] → [A/B Test] → [Promote if Better]     │
│                                                                   │
└─────────────────────────────────────────────────────────────────┘
```

### 1.2 Data Flow

```
User Request
    ↓
A/B Router (assigns model based on user_id hash or experiment)
    ↓
Execute with assigned model (GPT-4 or GPT-4o-nano-ft-v1)
    ↓
Log to DuckDB/S3:
  - Request/Response
  - Model used
  - Quality metrics
  - Cost data
    ↓
Distillation Pipeline (runs periodically):
  1. Collect high-quality GPT-4 examples
  2. Generate training dataset
  3. Fine-tune GPT-4o-nano
  4. Deploy as new variant
  5. A/B test against current champion
    ↓
Promotion Decision:
  - If new model ≥ quality + cheaper → Promote
  - If not → Continue collecting data
```

---

## 2. Detailed Component Design

### 2.1 A/B Testing Infrastructure

#### Model Variant Registry
```python
# llmprogram/distillation/model_registry.py

@dataclass
class ModelVariant:
    """Represents a model variant for A/B testing."""
    variant_id: str                    # e.g., "gpt4-baseline", "nano-ft-v1"
    model_name: str                    # e.g., "gpt-4o-mini", "ft:gpt-4o-nano:..."
    variant_type: str                  # "baseline", "distilled", "experimental"
    created_at: datetime
    performance_metrics: Dict[str, float]
    cost_per_1k_tokens: float
    traffic_allocation: float          # 0.0 to 1.0
    status: str                        # "active", "testing", "retired"
    parent_variant_id: Optional[str]   # For distilled models

class ModelRegistry:
    """Manages model variants and their metadata."""

    async def register_variant(self, variant: ModelVariant) -> None:
        """Register a new model variant."""

    async def get_active_variants(self, program: str) -> List[ModelVariant]:
        """Get all active variants for a program."""

    async def update_metrics(self, variant_id: str, metrics: Dict) -> None:
        """Update performance metrics for a variant."""

    async def allocate_traffic(self, allocations: Dict[str, float]) -> None:
        """Update traffic allocation across variants."""
```

#### A/B Router
```python
# llmprogram/distillation/ab_router.py

class ABRouter:
    """Routes requests to different model variants for A/B testing."""

    def __init__(self, registry: ModelRegistry):
        self.registry = registry

    async def select_model(
        self,
        program: str,
        user_id: Optional[str] = None,
        force_variant: Optional[str] = None
    ) -> ModelVariant:
        """
        Select model variant based on:
        1. Forced variant (for testing)
        2. User assignment (consistent hashing)
        3. Traffic allocation (weighted random)
        """
        if force_variant:
            return await self.registry.get_variant(force_variant)

        # Get active variants with traffic allocation
        variants = await self.registry.get_active_variants(program)

        if user_id:
            # Consistent assignment based on user_id hash
            return self._consistent_hash_assignment(user_id, variants)
        else:
            # Weighted random selection
            return self._weighted_random_selection(variants)

    def _consistent_hash_assignment(
        self,
        user_id: str,
        variants: List[ModelVariant]
    ) -> ModelVariant:
        """Assign user to variant consistently using hash."""
        import hashlib

        # Hash user_id to 0-100 range
        hash_val = int(hashlib.md5(user_id.encode()).hexdigest(), 16) % 100

        # Map to variant based on traffic allocation
        cumulative = 0
        for variant in sorted(variants, key=lambda v: v.variant_id):
            cumulative += variant.traffic_allocation * 100
            if hash_val < cumulative:
                return variant

        return variants[-1]  # Fallback
```

#### Enhanced LLMProgram with A/B Support
```python
# llmprogram/LLMProgram.py (enhanced)

class LLMProgram:
    def __init__(
        self,
        program_path: str,
        enable_ab_testing: bool = False,
        ab_router: Optional[ABRouter] = None,
        user_id: Optional[str] = None,
        **kwargs
    ):
        self.enable_ab_testing = enable_ab_testing
        self.ab_router = ab_router
        self.user_id = user_id
        # ... existing init

    async def __call__(self, **inputs):
        """Execute program with optional A/B testing."""

        # Select model variant if A/B testing enabled
        if self.enable_ab_testing and self.ab_router:
            variant = await self.ab_router.select_model(
                program=self.name,
                user_id=self.user_id
            )

            # Override model with selected variant
            self.model = variant.model_name

            # Track variant in execution metadata
            self.execution_metadata = {
                'variant_id': variant.variant_id,
                'variant_type': variant.variant_type
            }

        # Execute normally
        result = await self._execute(**inputs)

        # Log with variant info
        if self.enable_ab_testing:
            await self._log_ab_execution(variant, result, inputs)

        return result
```

### 2.2 Automated Distillation Pipeline

#### Distillation Manager
```python
# llmprogram/distillation/manager.py

class DistillationConfig:
    """Configuration for distillation pipeline."""
    teacher_model: str = "gpt-4o-mini"
    student_model: str = "gpt-4o-nano-2024-07-18"

    # Dataset collection
    min_examples: int = 1000
    quality_threshold: float = 0.9  # Only use high-quality examples

    # Fine-tuning
    epochs: int = 3
    learning_rate: float = 0.0001
    batch_size: int = 32

    # Deployment
    auto_deploy: bool = True
    initial_traffic: float = 0.1  # Start with 10% traffic

    # A/B testing
    min_requests_for_significance: int = 1000
    quality_degradation_threshold: float = 0.02  # Max 2% quality drop
    cost_improvement_threshold: float = 0.5  # Min 50% cost reduction

class DistillationManager:
    """Manages automated model distillation workflow."""

    def __init__(
        self,
        config: DistillationConfig,
        storage_backend: StorageBackend,
        model_registry: ModelRegistry,
        finetune_manager: FineTuningManager
    ):
        self.config = config
        self.storage = storage_backend
        self.registry = model_registry
        self.finetune = finetune_manager

    async def run_distillation_cycle(self, program: str) -> Optional[str]:
        """
        Run one distillation cycle:
        1. Collect high-quality teacher examples
        2. Generate training dataset
        3. Fine-tune student model
        4. Deploy for A/B testing
        5. Monitor and promote if successful

        Returns:
            variant_id of new model if created, None otherwise
        """

        # Step 1: Collect training data
        dataset = await self._collect_training_data(program)

        if len(dataset) < self.config.min_examples:
            logger.info(f"Not enough examples ({len(dataset)} < {self.config.min_examples})")
            return None

        # Step 2: Generate fine-tuning dataset
        training_file = await self._prepare_training_file(dataset, program)

        # Step 3: Start fine-tuning job
        job = await self.finetune.create_job(
            provider="openai",
            base_model=self.config.student_model,
            training_file=training_file,
            method="supervised_fine_tuning",
            hyperparameters={
                "n_epochs": self.config.epochs,
                "learning_rate_multiplier": self.config.learning_rate,
                "batch_size": self.config.batch_size
            }
        )

        logger.info(f"Started fine-tuning job: {job.job_id}")

        # Step 4: Wait for completion (or schedule async monitoring)
        await self._monitor_job(job.job_id)

        # Step 5: Deploy and A/B test
        fine_tuned_model = await self._get_fine_tuned_model(job.job_id)
        variant_id = await self._deploy_variant(program, fine_tuned_model)

        return variant_id

    async def _collect_training_data(self, program: str) -> List[Dict]:
        """Collect high-quality examples from teacher model."""

        # Query executions from storage
        # SELECT * FROM execution_logs
        # WHERE program_path = ?
        #   AND model = teacher_model
        #   AND error IS NULL
        #   AND total_tokens > 0
        # ORDER BY timestamp DESC
        # LIMIT 10000

        executions = await self.storage.get_executions_with_embeddings(
            program_path=program,
            limit=10000
        )

        # Filter for quality
        high_quality = []
        for exec in executions:
            # Quality criteria:
            # 1. No errors
            # 2. Valid response
            # 3. Passes validation (if available)
            # 4. User feedback positive (if available)

            if self._is_high_quality(exec):
                high_quality.append({
                    'messages': [
                        {'role': 'system', 'content': exec['system_prompt']},
                        {'role': 'user', 'content': exec['prompt']},
                        {'role': 'assistant', 'content': exec['response']}
                    ]
                })

        logger.info(f"Filtered {len(high_quality)}/{len(executions)} high-quality examples")
        return high_quality

    def _is_high_quality(self, execution: Dict) -> bool:
        """Determine if execution is high quality for training."""

        # Basic checks
        if execution.get('error'):
            return False
        if not execution.get('response'):
            return False

        # Check response length (avoid too short or too long)
        response_len = len(execution['response'])
        if response_len < 10 or response_len > 10000:
            return False

        # Check if response passed output validation (if available)
        # This would be stored in metadata
        if execution.get('validation_passed') is False:
            return False

        # TODO: Add more sophisticated quality checks:
        # - Semantic coherence
        # - Output schema compliance
        # - User feedback scores
        # - Embedding similarity to golden examples

        return True
```

#### Dataset Quality Assurance
```python
# llmprogram/distillation/quality.py

class DatasetQualityChecker:
    """Ensures training dataset quality."""

    async def validate_dataset(
        self,
        dataset: List[Dict],
        schema: Optional[Dict] = None
    ) -> Tuple[List[Dict], Dict[str, Any]]:
        """
        Validate dataset quality and return filtered dataset + metrics.

        Checks:
        1. Format compliance (OpenAI fine-tuning format)
        2. Output schema compliance (if provided)
        3. Diversity (avoid repetition)
        4. Balance (input/output distribution)
        """

        validated = []
        metrics = {
            'total': len(dataset),
            'format_valid': 0,
            'schema_valid': 0,
            'duplicates_removed': 0,
            'diversity_score': 0.0
        }

        seen_hashes = set()

        for example in dataset:
            # Check format
            if not self._check_format(example):
                continue
            metrics['format_valid'] += 1

            # Check schema if provided
            if schema and not self._check_schema(example, schema):
                continue
            metrics['schema_valid'] += 1

            # Check for duplicates
            example_hash = self._hash_example(example)
            if example_hash in seen_hashes:
                metrics['duplicates_removed'] += 1
                continue
            seen_hashes.add(example_hash)

            validated.append(example)

        # Calculate diversity
        metrics['diversity_score'] = self._calculate_diversity(validated)

        return validated, metrics
```

### 2.3 Performance Monitoring & Auto-Promotion

#### Metrics Collector
```python
# llmprogram/distillation/metrics.py

@dataclass
class ModelPerformanceMetrics:
    """Performance metrics for a model variant."""
    variant_id: str

    # Quality metrics
    avg_response_time_ms: float
    success_rate: float
    validation_pass_rate: float
    user_satisfaction_score: Optional[float]

    # Cost metrics
    total_requests: int
    total_tokens: int
    total_cost: float
    cost_per_request: float

    # Comparative metrics (vs baseline)
    quality_delta: float  # % change in quality
    cost_delta: float     # % change in cost

    # Statistical significance
    sample_size: int
    confidence_level: float

class MetricsCollector:
    """Collects and analyzes metrics for model variants."""

    async def compute_metrics(
        self,
        variant_id: str,
        baseline_id: str,
        window_hours: int = 24
    ) -> ModelPerformanceMetrics:
        """Compute metrics for variant compared to baseline."""

        # Query analytics DB for both variants
        variant_data = await self._query_variant_data(variant_id, window_hours)
        baseline_data = await self._query_variant_data(baseline_id, window_hours)

        # Calculate quality metrics
        quality_score = self._calculate_quality_score(variant_data)
        baseline_quality = self._calculate_quality_score(baseline_data)

        # Calculate cost metrics
        cost_metrics = self._calculate_cost_metrics(variant_data)
        baseline_cost = self._calculate_cost_metrics(baseline_data)

        # Statistical comparison
        significance = self._statistical_test(
            variant_data,
            baseline_data,
            metric='quality_score'
        )

        return ModelPerformanceMetrics(
            variant_id=variant_id,
            avg_response_time_ms=variant_data['avg_time'],
            success_rate=variant_data['success_rate'],
            validation_pass_rate=variant_data['validation_rate'],
            total_requests=len(variant_data['requests']),
            total_cost=cost_metrics['total'],
            cost_per_request=cost_metrics['per_request'],
            quality_delta=(quality_score - baseline_quality) / baseline_quality,
            cost_delta=(cost_metrics['per_request'] - baseline_cost['per_request']) / baseline_cost['per_request'],
            sample_size=len(variant_data['requests']),
            confidence_level=significance['confidence']
        )
```

#### Auto-Promotion Decision Engine
```python
# llmprogram/distillation/promotion.py

class PromotionDecisionEngine:
    """Decides when to promote a distilled model."""

    def __init__(self, config: DistillationConfig):
        self.config = config

    async def should_promote(
        self,
        metrics: ModelPerformanceMetrics
    ) -> Tuple[bool, str]:
        """
        Decide if variant should be promoted.

        Criteria:
        1. Statistical significance (enough samples)
        2. Quality threshold (< 2% degradation)
        3. Cost improvement (> 50% reduction)
        4. No critical failures

        Returns:
            (should_promote, reason)
        """

        # Check sample size
        if metrics.sample_size < self.config.min_requests_for_significance:
            return False, f"Insufficient samples: {metrics.sample_size} < {self.config.min_requests_for_significance}"

        # Check quality degradation
        if metrics.quality_delta < -self.config.quality_degradation_threshold:
            return False, f"Quality degraded by {abs(metrics.quality_delta)*100:.1f}% (threshold: {self.config.quality_degradation_threshold*100}%)"

        # Check cost improvement
        if metrics.cost_delta > -self.config.cost_improvement_threshold:
            return False, f"Insufficient cost reduction: {abs(metrics.cost_delta)*100:.1f}% < {self.config.cost_improvement_threshold*100}%"

        # Check for critical failures
        if metrics.success_rate < 0.95:
            return False, f"Success rate too low: {metrics.success_rate*100:.1f}%"

        # All checks passed
        return True, f"✓ Quality: {metrics.quality_delta*100:+.1f}%, Cost: {metrics.cost_delta*100:+.1f}%"

    async def promote_variant(
        self,
        variant_id: str,
        program: str,
        registry: ModelRegistry
    ) -> None:
        """Promote variant to production (100% traffic)."""

        # Get current champion
        current = await registry.get_champion(program)

        # Update traffic allocation
        await registry.allocate_traffic({
            variant_id: 1.0,           # New champion gets 100%
            current.variant_id: 0.0    # Old champion retired
        })

        # Update status
        await registry.update_status(variant_id, "active")
        await registry.update_status(current.variant_id, "retired")

        logger.info(f"Promoted {variant_id} to champion for {program}")
```

---

## 3. Implementation Roadmap

### Phase 1: A/B Testing Infrastructure (Week 1-2)
- [ ] Create `ModelRegistry` and `ModelVariant` data models
- [ ] Implement `ABRouter` with consistent hashing and weighted selection
- [ ] Enhance `LLMProgram` to support A/B testing
- [ ] Add variant tracking to analytics
- [ ] Create admin UI/CLI for managing variants

### Phase 2: Metrics & Analytics (Week 2-3)
- [ ] Implement `MetricsCollector` with quality scoring
- [ ] Add cost tracking per variant
- [ ] Create comparison dashboards
- [ ] Implement statistical significance testing
- [ ] Add user feedback collection (optional)

### Phase 3: Automated Distillation (Week 3-4)
- [ ] Implement `DistillationManager`
- [ ] Create dataset collection and quality filtering
- [ ] Integrate with existing fine-tuning system
- [ ] Add automated job monitoring
- [ ] Implement auto-deployment of fine-tuned models

### Phase 4: Auto-Promotion & Monitoring (Week 4-5)
- [ ] Implement `PromotionDecisionEngine`
- [ ] Create automated promotion workflow
- [ ] Add safety checks and rollback capability
- [ ] Create alerting for quality degradation
- [ ] Build monitoring dashboards

### Phase 5: Production Hardening (Week 5-6)
- [ ] Load testing with multiple variants
- [ ] Implement gradual rollout (10% → 50% → 100%)
- [ ] Add circuit breakers and fallback
- [ ] Create runbooks and documentation
- [ ] Production deployment

---

## 4. Configuration Example

```yaml
# ~/.llmprogram/distillation.yaml

distillation:
  enabled: true

  # Models
  teacher_model: "gpt-4o-mini"
  student_model: "gpt-4o-nano-2024-07-18"

  # Dataset collection
  min_training_examples: 1000
  quality_threshold: 0.9
  max_dataset_age_days: 30

  # Fine-tuning
  epochs: 3
  learning_rate: 0.0001
  batch_size: 32

  # A/B testing
  initial_traffic_split: 0.1  # Start with 10% traffic
  min_requests_for_significance: 1000

  # Promotion criteria
  max_quality_degradation: 0.02  # 2%
  min_cost_reduction: 0.50       # 50%

  # Automation
  auto_deploy: true
  auto_promote: true
  schedule: "0 2 * * *"  # Run daily at 2 AM

  # Safety
  enable_rollback: true
  rollback_on_error_rate: 0.05  # Rollback if >5% errors
```

---

## 5. Usage Examples

### 5.1 Manual Distillation

```python
from llmprogram.distillation import DistillationManager, DistillationConfig

config = DistillationConfig(
    teacher_model="gpt-4o-mini",
    student_model="gpt-4o-nano-2024-07-18",
    min_examples=1000,
    auto_deploy=True
)

manager = DistillationManager(config, storage, registry, finetune)

# Run distillation for a specific program
variant_id = await manager.run_distillation_cycle("sentiment_analysis")
print(f"Created variant: {variant_id}")
```

### 5.2 A/B Testing

```python
from llmprogram import LLMProgram
from llmprogram.distillation import ABRouter

router = ABRouter(registry)

# Execute with A/B testing
async with LLMProgram(
    "sentiment_analysis.yaml",
    enable_ab_testing=True,
    ab_router=router,
    user_id="user123"
) as program:
    result = await program(text="I love this product!")
    print(f"Model used: {program.execution_metadata['variant_id']}")
```

### 5.3 Automated Pipeline

```bash
# Start automated distillation pipeline
llmprogram distill start sentiment_analysis \
    --teacher gpt-4o-mini \
    --student gpt-4o-nano-2024-07-18 \
    --auto-promote \
    --schedule daily

# Monitor progress
llmprogram distill status sentiment_analysis

# View metrics comparison
llmprogram distill metrics sentiment_analysis \
    --variant nano-ft-v1 \
    --baseline gpt4-baseline
```

---

## 6. Key Considerations

### 6.1 Quality Assurance
- **Golden Test Set**: Maintain curated test set for regression testing
- **Human Eval**: Periodic human evaluation of distilled model outputs
- **Schema Validation**: Ensure distilled model respects output schemas
- **Edge Cases**: Test on corner cases and rare scenarios

### 6.2 Cost Optimization
- **Progressive Rollout**: Start with 10% → 50% → 100% traffic
- **Cost Monitoring**: Track real-time cost savings
- **Fallback Strategy**: Revert to teacher if student fails
- **Budget Alerts**: Alert when costs exceed thresholds

### 6.3 A/B Testing Best Practices
- **Randomization**: Ensure proper randomization of traffic
- **Statistical Power**: Collect enough samples for significance
- **Duration**: Run tests for sufficient time (1-2 weeks)
- **Segmentation**: Analyze results by user segments

### 6.4 Safety & Monitoring
- **Gradual Rollout**: Never deploy to 100% immediately
- **Circuit Breaker**: Auto-rollback on high error rates
- **Anomaly Detection**: Alert on unusual metrics
- **Audit Trail**: Log all promotion decisions

---

## 7. Success Metrics

**Technical Metrics**:
- Quality degradation: < 2%
- Cost reduction: > 50%
- Latency improvement: 20-30% (smaller model)
- Error rate: < 1%

**Business Metrics**:
- Total cost savings: $X/month
- User satisfaction: No degradation
- Time to distillation: < 1 week
- Model iteration velocity: 1-2 distillations/week

---

## 8. FAQ

**Q: How many examples needed for distillation?**
A: Minimum 1,000 high-quality examples, ideally 5,000-10,000 for production.

**Q: Can we distill multiple programs at once?**
A: Yes, each program can have its own distillation pipeline.

**Q: What if the distilled model performs poorly?**
A: The A/B testing catches this - model won't be promoted if it doesn't meet thresholds.

**Q: How long does fine-tuning take?**
A: For GPT-4o-nano with 1K examples: ~10-30 minutes. For 10K examples: 1-3 hours.

**Q: Can we force users to specific variants?**
A: Yes, via `force_variant` parameter or user segment rules.

---

**Next Steps**: Review this design, provide feedback, and we'll start implementation in Phase 1.
