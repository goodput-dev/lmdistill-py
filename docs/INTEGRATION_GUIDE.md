# Integration Guide - How to Add LMDistill to Your App

This guide shows you exactly how to integrate LMDistill into your existing LLM application in **3 simple steps**.

---

## Prerequisites

You have an LLM application making calls like this:

```python
async def your_llm_function(inputs: dict) -> dict:
    response = await openai.chat.completions.create(
        model="gpt-4o-mini",
        messages=[...]
    )
    return {"result": response.choices[0].message.content}
```

**Goal**: Reduce costs by 50-80% without sacrificing quality.

---

## Step 1: Install LMDistill

```bash
pip install lmdistill
# or
poetry add lmdistill
```

---

## Step 2: Setup (One-Time, at Application Startup)

### 2.1 Initialize LMDistill Components

```python
# app.py or main.py

from lmdistill import (
    ProgramRegistry,
    MultiProgramABRouter,
    ShadowExecutor,
    LLMJudge,
    ProgramState,
)

# Initialize at startup (once)
async def setup_lmdistill():
    # 1. Create registry (uses DuckDB by default)
    registry = ProgramRegistry("lmdistill.duckdb")
    await registry.initialize()

    # 2. Create router (for A/B testing)
    router = MultiProgramABRouter(registry=registry)

    # 3. Create shadow executor (for parallel execution + judging)
    shadow_executor = ShadowExecutor(
        registry=registry,
        judge=LLMJudge(model="gpt-4o-mini", temperature=0.1),
    )

    return registry, router, shadow_executor

# Call at startup
registry, router, shadow_executor = await setup_lmdistill()
```

### 2.2 Register Your Programs

```python
# Register each LLM program you want to distill
await registry.create_or_update_program_state(
    ProgramState(
        program_name="sentiment_analysis",
        baseline_model="gpt-4o-mini",
        daily_requests=10000,  # Your current volume
        is_eligible=True,
    )
)

await registry.create_or_update_program_state(
    ProgramState(
        program_name="summarization",
        baseline_model="gpt-4o-mini",
        daily_requests=15000,
        is_eligible=True,
    )
)

# Repeat for each program
```

---

## Step 3: Modify Your Request Handling

### Before (Your Current Code)

```python
async def sentiment_analysis(text: str) -> dict:
    response = await openai.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "You are a sentiment analyzer"},
            {"role": "user", "content": f"Analyze: {text}"}
        ]
    )
    return {"sentiment": response.choices[0].message.content}

# User request
result = await sentiment_analysis("This product is great!")
```

### After (With LMDistill)

```python
async def sentiment_analysis(text: str, user_id: str) -> dict:
    program_name = "sentiment_analysis"

    # 1. Select model (baseline or variant)
    model_name, variant_id = await router.select_model(
        program_name=program_name,
        user_id=user_id,  # For consistent A/B assignment
    )

    # 2. Define your execution functions
    async def teacher_exec(inputs):
        response = await openai.chat.completions.create(
            model="gpt-4o-mini",  # Teacher model (baseline)
            messages=[
                {"role": "system", "content": "You are a sentiment analyzer"},
                {"role": "user", "content": f"Analyze: {inputs['text']}"}
            ]
        )
        return {"sentiment": response.choices[0].message.content}

    async def student_exec(inputs):
        response = await openai.chat.completions.create(
            model=model_name,  # Could be baseline or fine-tuned variant
            messages=[
                {"role": "system", "content": "You are a sentiment analyzer"},
                {"role": "user", "content": f"Analyze: {inputs['text']}"}
            ]
        )
        return {"sentiment": response.choices[0].message.content}

    # 3. Execute with shadow if variant, otherwise just baseline
    if variant_id:
        # User is in A/B test → Shadow execution
        result, metadata = await shadow_executor.execute_with_shadow(
            program_name=program_name,
            variant_id=variant_id,
            teacher_executor=teacher_exec,
            student_executor=student_exec,
            inputs={"text": text},
        )
    else:
        # User not in A/B test → Just baseline
        result = await teacher_exec({"text": text})

    return result

# User request (now needs user_id)
result = await sentiment_analysis("This product is great!", user_id="user-123")
```

**That's it!** Your app is now integrated with LMDistill.

---

## Step 4: Run Weekly Distillation Cycle

Set up a cron job to run the distillation cycle weekly:

```bash
# crontab -e
# Run every Sunday at 2am
0 2 * * 0 cd /path/to/your/app && lmdistill run
```

**Or run manually:**

```bash
lmdistill run
```

**What happens:**
1. Finds programs with ≥1K executions and ≥100 unique prompts
2. Creates fine-tuning jobs using collected request/response data
3. Waits for fine-tuning to complete
4. Deploys variants at 10% traffic
5. Starts A/B testing with LLM-as-Judge
6. Auto-promotes when quality criteria met (≥95% pass rate, ≥50% cost reduction)

---

## Advanced Integration Patterns

### Pattern 1: Simplified Wrapper

Create a wrapper to reduce boilerplate:

```python
class LMDistillWrapper:
    def __init__(self, registry, router, shadow_executor):
        self.registry = registry
        self.router = router
        self.shadow_executor = shadow_executor

    async def execute(
        self,
        program_name: str,
        user_id: str,
        teacher_fn: callable,
        student_fn: callable,
        inputs: dict,
    ):
        """Execute with automatic A/B testing."""
        model_name, variant_id = await self.router.select_model(
            program_name=program_name,
            user_id=user_id,
        )

        if variant_id:
            result, _ = await self.shadow_executor.execute_with_shadow(
                program_name=program_name,
                variant_id=variant_id,
                teacher_executor=teacher_fn,
                student_executor=student_fn,
                inputs=inputs,
            )
        else:
            result = await teacher_fn(inputs)

        return result

# Usage
wrapper = LMDistillWrapper(registry, router, shadow_executor)

async def sentiment_analysis(text: str, user_id: str):
    return await wrapper.execute(
        program_name="sentiment_analysis",
        user_id=user_id,
        teacher_fn=lambda inp: teacher_call(inp),
        student_fn=lambda inp: student_call(inp),
        inputs={"text": text},
    )
```

### Pattern 2: Decorator

```python
def with_lmdistill(program_name: str):
    """Decorator to enable LMDistill on a function."""
    def decorator(func):
        async def wrapper(user_id: str, *args, **kwargs):
            model_name, variant_id = await router.select_model(
                program_name=program_name,
                user_id=user_id,
            )

            # Create executors
            async def teacher_exec(inputs):
                return await func(*args, model="gpt-4o-mini", **kwargs, **inputs)

            async def student_exec(inputs):
                return await func(*args, model=model_name, **kwargs, **inputs)

            if variant_id:
                result, _ = await shadow_executor.execute_with_shadow(
                    program_name=program_name,
                    variant_id=variant_id,
                    teacher_executor=teacher_exec,
                    student_executor=student_exec,
                    inputs=kwargs,
                )
            else:
                result = await teacher_exec(kwargs)

            return result
        return wrapper
    return decorator

# Usage
@with_lmdistill("sentiment_analysis")
async def sentiment_analysis(text: str, model: str = "gpt-4o-mini"):
    response = await openai.chat.completions.create(
        model=model,
        messages=[...]
    )
    return {"sentiment": response.choices[0].message.content}

# Call with user_id
result = await sentiment_analysis(user_id="user-123", text="Great product!")
```

### Pattern 3: Middleware (for Web Frameworks)

```python
# FastAPI example
from fastapi import FastAPI, Request

app = FastAPI()

@app.middleware("http")
async def lmdistill_middleware(request: Request, call_next):
    # Extract user_id from request
    user_id = request.headers.get("X-User-ID", "anonymous")

    # Store in request state
    request.state.user_id = user_id
    request.state.lmdistill = {
        "router": router,
        "shadow_executor": shadow_executor,
    }

    response = await call_next(request)
    return response

@app.post("/analyze-sentiment")
async def analyze_sentiment(request: Request, text: str):
    user_id = request.state.user_id

    # Use LMDistill
    result = await wrapper.execute(
        program_name="sentiment_analysis",
        user_id=user_id,
        teacher_fn=lambda inp: teacher_call(inp),
        student_fn=lambda inp: student_call(inp),
        inputs={"text": text},
    )

    return result
```

---

## Monitoring & Management

### Check Status

```bash
# See all programs and their status
lmdistill status
```

### View Metrics

```bash
# View metrics for a specific program
lmdistill metrics sentiment_analysis --days 7
```

### Manual Promotion

```bash
# Promote a variant manually
lmdistill promote sentiment_analysis variant-abc123
```

### Rollback

```bash
# Rollback to baseline if needed
lmdistill rollback sentiment_analysis
```

### Export Metrics

```bash
# Export to CSV for analysis
lmdistill export --format csv --output metrics.csv
```

---

## Configuration

Create `lmdistill.yaml` for custom settings:

```yaml
distillation:
  db_path: "lmdistill.duckdb"
  teacher_model: "gpt-4o-mini"
  base_student_model: "gpt-4o-nano-2024-07-18"

  tiering:
    tier1_threshold: 10000  # req/day for individual models
    tier2_threshold: 1000   # req/day for grouped models

  judge:
    model: "gpt-4o-mini"
    temperature: 0.1
    adaptive_sampling: true
    early_sample_rate: 1.0    # 100% when < 100 judgments
    building_sample_rate: 0.5 # 50% when 100-1K judgments
    confident_sample_rate: 0.1 # 10% when >1K judgments, >95% pass

  promotion:
    min_judgments: 1000
    min_pass_rate: 0.95
    min_avg_score: 0.90
    min_cost_reduction: 0.50
    max_p_value: 0.05

  rollout:
    stages: [0.10, 0.50, 1.00]
    wait_between_stages: 86400  # 24 hours
```

Load in your app:

```python
import yaml

with open("lmdistill.yaml") as f:
    config = yaml.safe_load(f)

registry = ProgramRegistry(config["distillation"]["db_path"])
# ... use config values
```

---

## Testing in Development

### Use a Separate Database

```python
# Development
registry = ProgramRegistry("lmdistill-dev.duckdb")

# Production
registry = ProgramRegistry("lmdistill-prod.duckdb")
```

### Force 100% Traffic to Variant (for testing)

```python
# Override for testing
await router.set_traffic(
    program_name="sentiment_analysis",
    variant_id="variant-test",
    traffic=1.0,  # 100% traffic
)
```

---

## Common Gotchas

### 1. Missing user_id

**Problem**: A/B testing requires consistent user assignment.

**Solution**: Always pass a user_id (can be session_id, ip_hash, etc.):

```python
# Good
result = await func(user_id="user-123", ...)

# Bad (will fail)
result = await func(...)
```

### 2. Not Enough Data

**Problem**: Program not eligible for distillation.

**Check**:
```bash
lmdistill status
# Shows "Not eligible" if < 1K executions or < 100 unique prompts
```

**Solution**: Wait for more traffic or lower thresholds in config.

### 3. Fine-Tuning Failed

**Problem**: OpenAI fine-tuning job failed.

**Check**:
```bash
lmdistill jobs --status failed
```

**Solution**: Check fine-tuning logs, fix training data format.

---

## Next Steps

1. **Integrate** following patterns above
2. **Register programs** with LMDistill
3. **Run distillation cycle** (manual first time to test)
4. **Monitor metrics** daily
5. **Set up cron job** for weekly automation
6. **Enjoy 50-80% cost savings!**

---

**Questions?** See [HOW_IT_WORKS.md](HOW_IT_WORKS.md) for detailed explanations.
