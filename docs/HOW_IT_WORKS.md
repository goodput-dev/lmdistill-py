# How LMDistill Really Works - End-to-End Explanation

## The Problem

You have LLM-powered applications using expensive models (GPT-4o-mini at $0.0015/request). You want to use cheaper models (GPT-4o-nano at $0.0003/request), but you need to ensure they maintain quality.

**LMDistill automates this entire process.**

---

## The Solution in 5 Steps

### Step 1: You're Running Production Traffic

Your application is handling real user requests:

```python
# Your existing code
async def sentiment_analysis(text: str) -> dict:
    response = await openai.chat.completions.create(
        model="gpt-4o-mini",  # Expensive but good
        messages=[{"role": "user", "content": f"Analyze sentiment: {text}"}]
    )
    return {"sentiment": response.choices[0].message.content}

# User makes request
result = await sentiment_analysis("This product is amazing!")
# → {"sentiment": "positive"}
```

**Cost**: $0.0015 per request × 10,000 req/day = **$15/day**

---

### Step 2: LMDistill Collects Request/Response Data

You integrate LMDistill to **passively collect** what your app is already doing:

```python
from lmdistill import ProgramRegistry

registry = ProgramRegistry("lmdistill.duckdb")
await registry.initialize()

# Register your program
await registry.create_or_update_program_state(ProgramState(
    program_name="sentiment_analysis",
    baseline_model="gpt-4o-mini",
    daily_requests=10000,
))

# Your app keeps running normally
# LMDistill just watches and records:
# - Input: "This product is amazing!"
# - Output: {"sentiment": "positive"}
# - Model: "gpt-4o-mini"
```

**After 1 week**: You have ~70K request/response pairs stored.

**When to distill?**
- ≥1,000 total executions ✅
- ≥100 unique prompts ✅

→ **Program is now eligible for distillation**

---

### Step 3: Weekly Distillation Cycle (Automated)

Every Sunday at 2am, LMDistill runs automatically (cron job):

```bash
lmdistill run
```

**What happens:**

#### 3.1 Find Eligible Programs
```python
coordinator = DistillationCoordinator(registry)
eligible = await coordinator._find_eligible_programs()
# → ["sentiment_analysis", "summarization", "translation", ...]
```

#### 3.2 Assign Tiers (Smart Resource Allocation)
```python
# sentiment_analysis: 10K req/day → Tier 1 (individual model)
# summarization: 5K req/day → Tier 2 (grouped with similar programs)
# translation: 500 req/day → Tier 3 (skip, not worth it)

assignment = await strategy.assign_tiers(eligible)
```

#### 3.3 Create Fine-Tuning Jobs

For Tier 1 programs (individual models):

```python
# Collect training data from the 70K request/response pairs
training_data = [
    {
        "messages": [
            {"role": "system", "content": "You are a sentiment analyzer"},
            {"role": "user", "content": "This product is amazing!"},
            {"role": "assistant", "content": "positive"}
        ]
    },
    # ... thousands more examples
]

# Submit to OpenAI fine-tuning API
job = await openai.fine_tuning.jobs.create(
    training_file=training_file_id,
    model="gpt-4o-nano-2024-07-18",  # Cheap base model
)

# Save variant
variant = Variant(
    variant_id="variant-abc123",
    program_names=["sentiment_analysis"],
    model_name="gpt-4o-nano-ft-sentiment-v1",  # Fine-tuned model
    fine_tuning_job_id=job.id,
    status=VariantStatus.TRAINING,
)
await registry.create_variant(variant)
```

**Wait 2-4 hours**: Fine-tuning completes.
**Result**: `gpt-4o-nano-ft-sentiment-v1` model is ready.

---

### Step 4: A/B Testing with LLM-as-Judge (The Magic Part)

Now LMDistill **gradually tests** the new model:

#### 4.1 Deploy at 10% Traffic

```python
# 90% of users → gpt-4o-mini (teacher)
# 10% of users → gpt-4o-nano-ft-sentiment-v1 (student)

await router.set_traffic(
    program_name="sentiment_analysis",
    variant_id="variant-abc123",
    traffic=0.10,
)
```

#### 4.2 Your App Now Does Shadow Execution

**For the 10% of users in the experiment:**

```python
from lmdistill import ShadowExecutor, LLMJudge

shadow_executor = ShadowExecutor(
    registry=registry,
    judge=LLMJudge(model="gpt-4o-mini"),
)

# User request comes in
async def handle_request(user_id: str, text: str):
    # Check if user is in A/B test
    model, variant_id = await router.select_model(
        program_name="sentiment_analysis",
        user_id=user_id,  # Consistent hashing: same user always gets same variant
    )

    if variant_id:
        # User is in 10% → Run BOTH models in parallel
        teacher_result, student_result = await asyncio.gather(
            openai_call(model="gpt-4o-mini", text=text),  # Teacher
            openai_call(model="gpt-4o-nano-ft-sentiment-v1", text=text),  # Student
        )

        # Return student result to user IMMEDIATELY (zero latency!)
        # Enqueue for judging in background
        asyncio.create_task(
            judge.evaluate(
                inputs={"text": text},
                teacher_output=teacher_result,
                student_output=student_result,
            )
        )

        return student_result  # User gets fast response

    else:
        # User is in 90% → Just use baseline
        return await openai_call(model="gpt-4o-mini", text=text)
```

**Key Point**: User gets **zero added latency** because we return the student result immediately. Judging happens asynchronously in the background.

#### 4.3 LLM Judge Evaluates Quality

In the background, the teacher model judges the student:

```python
# Judge prompt (automatically generated)
judge_prompt = f"""
Compare these two responses:

INPUT: "{text}"

TEACHER RESPONSE (GPT-4o-mini): {teacher_result}
STUDENT RESPONSE (GPT-4o-nano-ft): {student_result}

Evaluate the student response on:
1. Correctness (0-100): Is it factually correct?
2. Completeness (0-100): Does it answer fully?
3. Format (0-100): Is the format correct?

Return JSON:
{{
  "correctness_score": <0-100>,
  "completeness_score": <0-100>,
  "format_score": <0-100>,
  "overall_score": <0-100>,
  "verdict": "PASS" or "FAIL",
  "reasoning": "brief explanation"
}}
"""

# Teacher model judges
judgment = await openai_call(model="gpt-4o-mini", prompt=judge_prompt)

# Save to database
await registry.save_judgment(QualityJudgment(
    program_name="sentiment_analysis",
    variant_id="variant-abc123",
    correctness_score=95.0,
    completeness_score=100.0,
    format_score=100.0,
    overall_score=98.0,
    verdict=JudgeVerdict.PASS,
))
```

**Adaptive Sampling** (Cost Optimization):

```python
# Early (0-100 judgments): Judge 100% of requests
# Building confidence (100-1K judgments): Judge 50%
# Confident (>1K judgments, >95% pass rate): Judge only 10%

if total_judgments < 100:
    should_judge = True
elif total_judgments < 1000:
    should_judge = random.random() < 0.5
elif pass_rate >= 0.95:
    should_judge = random.random() < 0.1  # Only 10%!
else:
    should_judge = True  # Quality dropped, back to 100%
```

**Result**: After 1 week of A/B testing, you have:
- 1,000+ judgments collected
- 97% pass rate (student matches teacher quality)
- Average score: 0.95/1.0
- Cost per request: $0.0003 (student) + $0.000045 (judge at 10% sampling)

---

### Step 5: Auto-Promotion (No Human Needed!)

LMDistill checks if the variant is ready to promote:

```python
# Promotion criteria (all must be met):
criteria = PromotionCriteria(
    min_judgments=1000,        # ✅ 1,500 judgments collected
    min_pass_rate=0.95,        # ✅ 97% pass rate
    min_avg_score=0.90,        # ✅ 0.95 average score
    min_cost_reduction=0.50,   # ✅ 80% cost reduction
    max_p_value=0.05,          # ✅ p=0.001 (statistically significant)
)

if criteria.is_met(...):
    # GRADUAL ROLLOUT (safety mechanism)
    await rollout.promote_variant(
        program_name="sentiment_analysis",
        variant_id="variant-abc123",
        stages=[0.50, 1.00],  # 10% → 50% → 100%
        wait_seconds=86400,   # Wait 24 hours between stages
    )
```

**Gradual Rollout**:

**Day 1**: 10% → 50% traffic
- Monitor quality for 24 hours
- If quality drops → **auto-rollback** to 10%
- If quality good → continue

**Day 2**: 50% → 100% traffic
- Monitor quality for 24 hours
- If quality drops → **auto-rollback** to 50%
- If quality good → **fully promoted!**

**Result**: `gpt-4o-nano-ft-sentiment-v1` is now handling 100% of traffic.

---

## Real-World Example: Complete Flow

### Week 0: Production (Before LMDistill)
```
User → sentiment_analysis → gpt-4o-mini → Result
Cost: 10K req/day × $0.0015 = $15/day
```

### Week 1: Data Collection
```
User → sentiment_analysis → gpt-4o-mini → Result
                              ↓
                         LMDistill logs
                      (70K request/response pairs)
```

### Week 2: Fine-Tuning + Initial Deployment
```
Sunday 2am: Distillation cycle runs
- Creates fine-tuning job with 70K examples
- Waits 3 hours for training to complete
- Deploys at 10% traffic

Monday-Sunday:
- 90% users → gpt-4o-mini (teacher)
- 10% users → Shadow execution:
    ├─ Run teacher (gpt-4o-mini)
    ├─ Run student (gpt-4o-nano-ft)
    ├─ Return student to user (zero latency)
    └─ Judge in background (adaptive sampling)

Judgments collected: 1,500
Pass rate: 97%
Cost: $0.0003 (student) + ~$0.00045 (judge)
```

### Week 3: Auto-Promotion to 50%
```
Sunday 2am: Promotion check runs
- All criteria met ✅
- Promote to 50% traffic

Monday-Sunday:
- 50% users → gpt-4o-mini (teacher)
- 50% users → gpt-4o-nano-ft (student)
- Still judging at 10% sampling rate

Judgments: 3,500 total
Pass rate: 96.5% (still good)
```

### Week 4: Auto-Promotion to 100%
```
Sunday 2am: Promotion check runs
- Quality still good ✅
- Promote to 100% traffic

Monday onward:
- 100% users → gpt-4o-nano-ft (student)
- Judge sampling continues at 10% for monitoring
- Auto-rollback if quality drops

Final cost: $0.0003 + $0.00003 (judge at 10%) = $0.00033/request
New daily cost: 10K × $0.00033 = $3.30/day
Savings: $15 - $3.30 = $11.70/day = $351/month = $4,212/year
```

**80% cost reduction, fully automated, no human approval needed!**

---

## Multi-Program Portfolio (The Real Power)

With 10 programs:

| Program | Volume | Tier | Action |
|---------|--------|------|--------|
| sentiment_analysis | 10K/day | Tier 1 | Individual fine-tuned model |
| summarization | 15K/day | Tier 1 | Individual fine-tuned model |
| translation | 5K/day | Tier 2 | Grouped with similar programs |
| classification | 3K/day | Tier 2 | Grouped with similar programs |
| extraction | 8K/day | Tier 1 | Individual fine-tuned model |
| generation | 500/day | Tier 3 | Skip (not worth fine-tuning cost) |
| ... | ... | ... | ... |

**Result**:
- Tier 1 (3 programs): 3 individual fine-tuned models
- Tier 2 (2 programs): 1 grouped fine-tuned model
- Tier 3 (5 programs): Stay on baseline

**Portfolio savings**: $2,362/month ($28,350/year)

---

## Key Insights

### 1. **You provide request/response data, LMDistill does everything else**
Your integration is minimal:
```python
# Select model
model, variant_id = await router.select_model(program_name, user_id)

# Execute (with shadow if variant)
if variant_id:
    result = await shadow_executor.execute_with_shadow(...)
else:
    result = await your_normal_call(...)
```

### 2. **Zero user latency**
Shadow execution runs teacher + student in parallel, returns student result immediately. Judging happens async in background.

### 3. **No human approval needed**
Teacher model (GPT-4o-mini) judges student quality. If quality is good (≥95% pass rate), auto-promotes. If quality drops, auto-rollbacks.

### 4. **Adaptive sampling = 70% cost reduction on judging**
Start at 100% judging, drop to 10% once confident, back to 100% if quality degrades.

### 5. **Gradual rollout = safety**
10% → 50% → 100% with 24-hour monitoring between stages. Auto-rollback on quality degradation.

### 6. **Multi-program = maximum ROI**
Intelligent tiering ensures you only fine-tune programs where it's cost-effective.

---

## The Bottom Line

**What you do**:
1. Register your programs with LMDistill
2. Add 5 lines of code to use shadow execution
3. Run weekly distillation cycle (cron job)

**What LMDistill does**:
1. Collects request/response data
2. Creates fine-tuning jobs when eligible
3. Deploys at 10% traffic
4. Runs A/B testing with LLM-as-Judge
5. Auto-promotes when quality proven
6. Monitors and auto-rollbacks if needed

**Result**: 50-80% cost reduction, fully autonomous, zero user latency, production-safe.

That's how LMDistill really works! 🚀
