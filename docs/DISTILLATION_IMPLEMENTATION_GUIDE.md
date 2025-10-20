# Distillation Implementation Guide

> **📌 Status**: HISTORICAL - Practical Examples from Original Design
> **Current Version**: See [DISTILLATION_CODE_GUIDE.md](DISTILLATION_CODE_GUIDE.md) for current implementation
> **Purpose**: This document contains useful practical examples and code patterns from the original single-program design

---

This guide shows **exactly how** to implement automated model distillation with A/B testing in your llmprogram setup.

## Quick Start: 5-Minute Setup

### 1. Start with Expensive Model

```yaml
# sentiment_analysis.yaml
name: sentiment_analysis
version: 1.0.0

model:
  provider: openai
  name: gpt-4o-mini  # Start with capable model
  temperature: 0.3

system_prompt: |
  You are a sentiment analysis expert. Analyze the sentiment of the given text.
  Return JSON with: sentiment (positive/negative/neutral) and confidence (0-1).

input_schema:
  type: object
  required: [text]
  properties:
    text: {type: string}

output_schema:
  type: object
  required: [sentiment, confidence]
  properties:
    sentiment: {type: string, enum: [positive, negative, neutral]}
    confidence: {type: number, minimum: 0, maximum: 1}

template: |
  Analyze: {{text}}
```

### 2. Run in Production & Collect Data

```python
# production_app.py
from llmprogram import LLMProgram

async def analyze_sentiment(text: str, user_id: str):
    async with LLMProgram("sentiment_analysis.yaml") as program:
        result = await program(text=text)
        return result

# This runs with gpt-4o-mini and logs everything to DuckDB/S3
```

After 1-2 weeks, you'll have thousands of high-quality examples automatically logged.

### 3. Enable Automated Distillation

```yaml
# ~/.llmprogram/distillation.yaml
distillation:
  enabled: true

  programs:
    sentiment_analysis:
      teacher_model: "gpt-4o-mini"
      student_model: "gpt-4o-nano-2024-07-18"

      # Dataset
      min_examples: 1000
      quality_threshold: 0.9

      # Fine-tuning (OpenAI defaults)
      epochs: 3
      learning_rate_multiplier: 1.0

      # A/B Testing
      initial_traffic: 0.1  # Start with 10%
      promotion_criteria:
        max_quality_drop: 0.02  # 2%
        min_cost_savings: 0.50  # 50%

      # Automation
      auto_deploy: true
      auto_promote: true
      schedule: "0 2 * * 0"  # Weekly on Sunday 2 AM
```

### 4. Run Distillation

```bash
# One-time distillation
llmprogram distill run sentiment_analysis

# Or scheduled (runs automatically)
llmprogram distill schedule sentiment_analysis --cron "0 2 * * 0"
```

**What happens**:
1. Collects 1000+ high-quality examples from logs
2. Creates OpenAI fine-tuning job for gpt-4o-nano
3. Waits for completion (~30 mins)
4. Deploys as new variant with 10% traffic
5. A/B tests for 1 week
6. Auto-promotes if quality maintained & cost reduced

### 5. Monitor & Promote

```bash
# View A/B test results
llmprogram distill status sentiment_analysis

# Output:
# Variant Comparison (7 days):
#
# Baseline (gpt-4o-mini):
#   - Requests: 10,000
#   - Success: 99.2%
#   - Avg Cost: $0.0015/req
#   - Quality Score: 0.95
#
# Distilled (nano-ft-v1):
#   - Requests: 1,000 (10%)
#   - Success: 98.9%
#   - Avg Cost: $0.0003/req (80% cheaper!)
#   - Quality Score: 0.94 (-1.1%)
#
# Decision: ✅ PROMOTE
# Reason: Quality maintained (-1.1% < 2%), Cost reduced 80% > 50%
```

---

## Deep Dive: Implementation Details

### Database Schema Changes

```sql
-- Add to existing execution_logs table
ALTER TABLE execution_logs ADD COLUMN variant_id VARCHAR;
ALTER TABLE execution_logs ADD COLUMN variant_type VARCHAR;

-- New model_variants table
CREATE TABLE model_variants (
    variant_id VARCHAR PRIMARY KEY,
    program_name VARCHAR,
    model_name VARCHAR,
    variant_type VARCHAR,  -- 'baseline', 'distilled', 'experimental'
    parent_variant_id VARCHAR,
    created_at TIMESTAMP,
    status VARCHAR,  -- 'active', 'testing', 'retired'
    traffic_allocation FLOAT,
    metadata JSON
);

-- New ab_test_results table
CREATE TABLE ab_test_results (
    id VARCHAR PRIMARY KEY,
    variant_id VARCHAR,
    timestamp TIMESTAMP,
    quality_score FLOAT,
    cost_per_request FLOAT,
    success_rate FLOAT,
    sample_size INTEGER,
    metadata JSON
);

-- New fine_tuning_jobs table
CREATE TABLE fine_tuning_jobs (
    job_id VARCHAR PRIMARY KEY,
    program_name VARCHAR,
    teacher_model VARCHAR,
    student_model VARCHAR,
    training_examples INTEGER,
    status VARCHAR,  -- 'queued', 'running', 'succeeded', 'failed'
    fine_tuned_model VARCHAR,
    created_at TIMESTAMP,
    completed_at TIMESTAMP,
    metadata JSON
);
```

### Core Implementation

#### 1. Model Registry
```python
# llmprogram/distillation/registry.py

class ModelRegistry:
    def __init__(self, db_path: str):
        self.db = duckdb.connect(db_path)

    async def register_baseline(
        self,
        program: str,
        model: str
    ) -> str:
        """Register initial baseline model."""
        variant_id = f"{program}-baseline"

        self.db.execute("""
            INSERT INTO model_variants VALUES (?, ?, ?, 'baseline', NULL, ?, 'active', 1.0, '{}')
        """, [variant_id, program, model, datetime.now()])

        return variant_id

    async def register_distilled(
        self,
        program: str,
        fine_tuned_model: str,
        parent_id: str,
        initial_traffic: float = 0.1
    ) -> str:
        """Register new distilled model variant."""
        variant_id = f"{program}-distilled-{int(time.time())}"

        # Add new variant
        self.db.execute("""
            INSERT INTO model_variants VALUES (?, ?, ?, 'distilled', ?, ?, 'testing', ?, '{}')
        """, [variant_id, program, fine_tuned_model, parent_id, datetime.now(), initial_traffic])

        # Reduce baseline traffic
        self.db.execute("""
            UPDATE model_variants
            SET traffic_allocation = traffic_allocation - ?
            WHERE variant_id = ?
        """, [initial_traffic, parent_id])

        return variant_id
```

#### 2. A/B Router
```python
# llmprogram/distillation/router.py

class ABRouter:
    def __init__(self, registry: ModelRegistry):
        self.registry = registry

    async def select_variant(
        self,
        program: str,
        user_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Select variant for this request."""

        # Get active variants
        variants = self.registry.db.execute("""
            SELECT variant_id, model_name, traffic_allocation
            FROM model_variants
            WHERE program_name = ? AND status IN ('active', 'testing')
            ORDER BY variant_id
        """, [program]).fetchall()

        if not user_id:
            # Random selection based on traffic allocation
            return self._weighted_random(variants)

        # Consistent hashing for user
        import hashlib
        hash_val = int(hashlib.md5(user_id.encode()).hexdigest(), 16) % 100

        cumulative = 0
        for variant_id, model_name, allocation in variants:
            cumulative += allocation * 100
            if hash_val < cumulative:
                return {
                    'variant_id': variant_id,
                    'model_name': model_name,
                    'allocation': allocation
                }

        # Fallback to first variant
        return {
            'variant_id': variants[0][0],
            'model_name': variants[0][1],
            'allocation': variants[0][2]
        }
```

#### 3. Enhanced LLMProgram
```python
# llmprogram/LLMProgram.py (additions)

class LLMProgram:
    def __init__(
        self,
        program_path: str,
        enable_distillation: bool = False,
        user_id: Optional[str] = None,
        **kwargs
    ):
        # ... existing init ...

        self.enable_distillation = enable_distillation
        self.user_id = user_id

        if enable_distillation:
            from llmprogram.distillation import ABRouter, ModelRegistry
            registry = ModelRegistry(self.env_config.get_local_duckdb_path())
            self.ab_router = ABRouter(registry)

    async def __call__(self, **inputs):
        """Execute with optional A/B testing."""

        # Select variant if distillation enabled
        if self.enable_distillation:
            variant = await self.ab_router.select_variant(
                program=self.name,
                user_id=self.user_id
            )

            # Override model
            self.model = variant['model_name']
            self._variant_id = variant['variant_id']

        # Execute normally
        result = await self._execute(**inputs)

        # Log with variant info
        if hasattr(self, '_variant_id'):
            result['_variant_id'] = self._variant_id

        return result
```

#### 4. Distillation Pipeline
```python
# llmprogram/distillation/pipeline.py

class DistillationPipeline:
    async def run(self, program: str, config: Dict) -> str:
        """Run complete distillation pipeline."""

        # Step 1: Collect training data
        print(f"Collecting training data for {program}...")
        dataset = await self._collect_training_data(program, config)

        if len(dataset) < config['min_examples']:
            raise ValueError(f"Not enough examples: {len(dataset)}")

        print(f"✓ Collected {len(dataset)} examples")

        # Step 2: Quality filter
        print("Filtering for quality...")
        filtered = self._filter_quality(dataset, config['quality_threshold'])
        print(f"✓ {len(filtered)} high-quality examples")

        # Step 3: Create training file
        print("Creating training file...")
        training_file = self._create_training_file(filtered, program)
        print(f"✓ Training file: {training_file}")

        # Step 4: Start fine-tuning
        print(f"Starting fine-tuning: {config['student_model']}...")
        job = await self._start_fine_tuning(
            base_model=config['student_model'],
            training_file=training_file,
            epochs=config['epochs'],
            learning_rate=config.get('learning_rate_multiplier', 1.0)
        )
        print(f"✓ Job started: {job.job_id}")

        # Step 5: Wait for completion
        print("Waiting for fine-tuning to complete...")
        fine_tuned_model = await self._wait_for_completion(job.job_id)
        print(f"✓ Fine-tuned model: {fine_tuned_model}")

        # Step 6: Deploy variant
        print("Deploying as new variant...")
        variant_id = await self._deploy_variant(
            program=program,
            model=fine_tuned_model,
            parent=f"{program}-baseline",
            traffic=config['initial_traffic']
        )
        print(f"✓ Deployed: {variant_id} ({config['initial_traffic']*100}% traffic)")

        return variant_id

    async def _collect_training_data(self, program: str, config: Dict) -> List[Dict]:
        """Collect examples from execution logs."""

        # Query last 30 days of successful executions
        rows = self.db.execute("""
            SELECT prompt, response, model
            FROM execution_logs
            WHERE program_path = ?
              AND error IS NULL
              AND timestamp > datetime('now', '-30 days')
              AND model = ?
            ORDER BY timestamp DESC
            LIMIT 10000
        """, [program, config['teacher_model']]).fetchall()

        # Convert to OpenAI format
        dataset = []
        for prompt, response, model in rows:
            dataset.append({
                'messages': [
                    {'role': 'system', 'content': self._get_system_prompt(program)},
                    {'role': 'user', 'content': prompt},
                    {'role': 'assistant', 'content': response}
                ]
            })

        return dataset

    def _filter_quality(self, dataset: List[Dict], threshold: float) -> List[Dict]:
        """Filter for high-quality examples."""

        filtered = []
        for example in dataset:
            # Quality checks:
            # 1. Response not too short/long
            response = example['messages'][2]['content']
            if len(response) < 10 or len(response) > 5000:
                continue

            # 2. Valid JSON if expected (check output_schema)
            if self._expects_json(example):
                try:
                    json.loads(response)
                except:
                    continue

            # 3. No obvious errors
            if any(error in response.lower() for error in ['error', 'sorry', 'cannot', "can't"]):
                continue

            filtered.append(example)

        return filtered

    async def _start_fine_tuning(
        self,
        base_model: str,
        training_file: str,
        epochs: int,
        learning_rate: float
    ):
        """Start OpenAI fine-tuning job."""

        from openai import AsyncOpenAI
        client = AsyncOpenAI()

        # Upload file
        with open(training_file, 'rb') as f:
            file = await client.files.create(file=f, purpose='fine-tune')

        # Create job
        job = await client.fine_tuning.jobs.create(
            training_file=file.id,
            model=base_model,
            hyperparameters={
                'n_epochs': epochs,
                'learning_rate_multiplier': learning_rate
            }
        )

        # Store in DB
        self.db.execute("""
            INSERT INTO fine_tuning_jobs VALUES (?, ?, ?, ?, ?, 'running', NULL, ?, NULL, '{}')
        """, [
            job.id,
            self.program,
            base_model,
            base_model,  # student = base for first distillation
            len(self.dataset),
            datetime.now()
        ])

        return job
```

#### 5. Metrics & Auto-Promotion
```python
# llmprogram/distillation/promotion.py

class PromotionEngine:
    async def check_and_promote(self, variant_id: str, config: Dict):
        """Check if variant should be promoted."""

        # Get metrics
        metrics = await self._get_metrics(variant_id)
        baseline_metrics = await self._get_baseline_metrics(variant_id)

        # Check sample size
        if metrics['requests'] < 1000:
            return {'promote': False, 'reason': 'Insufficient samples'}

        # Calculate deltas
        quality_delta = (metrics['quality'] - baseline_metrics['quality']) / baseline_metrics['quality']
        cost_delta = (metrics['cost'] - baseline_metrics['cost']) / baseline_metrics['cost']

        # Check thresholds
        if quality_delta < -config['max_quality_drop']:
            return {'promote': False, 'reason': f'Quality dropped {abs(quality_delta)*100:.1f}%'}

        if cost_delta > -config['min_cost_savings']:
            return {'promote': False, 'reason': f'Cost savings only {abs(cost_delta)*100:.1f}%'}

        # Promote!
        await self._promote_variant(variant_id)

        return {
            'promote': True,
            'reason': f'Quality: {quality_delta*100:+.1f}%, Cost: {cost_delta*100:+.1f}%'
        }

    async def _get_metrics(self, variant_id: str) -> Dict:
        """Get metrics for variant."""

        rows = self.db.execute("""
            SELECT
                COUNT(*) as requests,
                AVG(CASE WHEN error IS NULL THEN 1.0 ELSE 0.0 END) as success_rate,
                AVG(total_tokens * 0.000001) as avg_cost,
                AVG(CASE WHEN validation_passed THEN 1.0 ELSE 0.0 END) as quality
            FROM execution_logs
            WHERE variant_id = ?
              AND timestamp > datetime('now', '-7 days')
        """, [variant_id]).fetchone()

        return {
            'requests': rows[0],
            'success_rate': rows[1],
            'cost': rows[2],
            'quality': rows[3]
        }
```

### CLI Implementation

```python
# llmprogram/cli.py (additions)

@cli.group()
def distill():
    """Model distillation commands."""
    pass

@distill.command()
@click.argument('program')
@click.option('--teacher', default='gpt-4o-mini')
@click.option('--student', default='gpt-4o-nano-2024-07-18')
@click.option('--min-examples', default=1000)
async def run(program, teacher, student, min_examples):
    """Run distillation for a program."""

    config = {
        'teacher_model': teacher,
        'student_model': student,
        'min_examples': min_examples,
        'epochs': 3,
        'quality_threshold': 0.9,
        'initial_traffic': 0.1
    }

    pipeline = DistillationPipeline()
    variant_id = await pipeline.run(program, config)

    click.echo(f"✓ Created variant: {variant_id}")
    click.echo(f"  Traffic: 10%")
    click.echo(f"  Monitor: llmprogram distill status {program}")

@distill.command()
@click.argument('program')
async def status(program):
    """Show A/B test status."""

    # Get variants
    variants = db.execute("""
        SELECT variant_id, model_name, traffic_allocation, status
        FROM model_variants
        WHERE program_name = ?
        ORDER BY created_at DESC
    """, [program]).fetchall()

    # Show comparison
    click.echo(f"\n{'='*60}")
    click.echo(f"A/B Test Status: {program}")
    click.echo(f"{'='*60}\n")

    for variant_id, model, traffic, status in variants:
        metrics = await get_metrics(variant_id)

        click.echo(f"{variant_id}:")
        click.echo(f"  Model: {model}")
        click.echo(f"  Traffic: {traffic*100:.0f}%")
        click.echo(f"  Status: {status}")
        click.echo(f"  Requests: {metrics['requests']:,}")
        click.echo(f"  Quality: {metrics['quality']:.2%}")
        click.echo(f"  Cost: ${metrics['cost']:.4f}/req")
        click.echo()
```

---

## Production Deployment

### 1. Initial Setup

```bash
# Enable distillation in config
cat >> ~/.llmprogram/config.yaml << EOF
distillation:
  enabled: true
  db_path: llmprogram_distillation.duckdb
EOF

# Register baseline
llmprogram distill register-baseline sentiment_analysis --model gpt-4o-mini
```

### 2. Run in Production with A/B Testing

```python
# app.py
from llmprogram import LLMProgram

async def analyze(text: str, user_id: str):
    async with LLMProgram(
        "sentiment_analysis.yaml",
        enable_distillation=True,
        user_id=user_id
    ) as program:
        result = await program(text=text)
        # Result includes variant info for tracking
        return result
```

### 3. Scheduled Distillation

```bash
# Add to crontab
0 2 * * 0 llmprogram distill run sentiment_analysis --auto-promote
```

### 4. Monitor & Alert

```bash
# Check daily
llmprogram distill status sentiment_analysis

# Alert on quality drop (integrate with monitoring)
llmprogram distill check sentiment_analysis || send_alert
```

---

## Cost Savings Calculator

```python
# Example: 1M requests/day

# Before (GPT-4o-mini):
# - Cost: $0.0015/request
# - Monthly: 30M * $0.0015 = $45,000

# After distillation (GPT-4o-nano):
# - Cost: $0.0003/request (80% cheaper)
# - Monthly: 30M * $0.0003 = $9,000

# Savings: $36,000/month ($432K/year)
```

---

## Next Steps

1. **Review the design**: Does this approach fit your use case?
2. **Pilot program**: Choose 1-2 programs to start with
3. **Implementation timeline**: 4-6 weeks for full automation
4. **Success metrics**: Define quality thresholds for your domain

**Ready to start?** Let me know which phase you want to tackle first!
