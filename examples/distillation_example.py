"""
Example: Multi-Program Distillation System

This example demonstrates how to use the automated distillation system
to optimize costs across multiple LLM programs.
"""

import asyncio
import duckdb
from llmprogram.distillation import (
    ProgramRegistry,
    TieredDistillationStrategy,
    MultiProgramABRouter,
    DistillationCoordinator,
    ShadowExecutor,
    LLMJudge,
    AdaptiveJudgingStrategy,
    JudgeWorker,
    ProgramState,
)


async def setup_distillation_system():
    """Initialize the distillation system."""

    # 1. Create database connection
    db = duckdb.connect("distillation.duckdb")

    # 2. Initialize registry
    registry = ProgramRegistry(db)
    await registry.initialize()

    # 3. Create tiering strategy
    strategy = TieredDistillationStrategy(
        registry=registry,
        tier1_threshold=10000,  # >10K req/day → individual models
        tier2_threshold=1000,   # 1-10K req/day → grouped models
        tier2_group_size=3      # 3 programs per group
    )

    # 4. Create A/B router
    router = MultiProgramABRouter(registry)

    # 5. Create coordinator (requires FineTuningManager from finetuning.py)
    # For this example, we'll pass None - in production, integrate with finetuning.py
    coordinator = DistillationCoordinator(
        registry=registry,
        strategy=strategy,
        router=router,
        finetuning_manager=None,  # Replace with actual FineTuningManager
        base_model="gpt-4o-nano-2024-07-18",
        teacher_model="gpt-4o-mini"
    )

    # 6. Create shadow execution components
    judge_queue = asyncio.Queue()
    shadow_executor = ShadowExecutor(judge_queue)
    judge = LLMJudge(judge_model="gpt-4o-mini")
    judging_strategy = AdaptiveJudgingStrategy(registry)
    judge_worker = JudgeWorker(judge_queue, registry, judge, judging_strategy)

    return {
        "registry": registry,
        "coordinator": coordinator,
        "router": router,
        "shadow_executor": shadow_executor,
        "judge_worker": judge_worker
    }


async def example_1_register_programs():
    """Example 1: Register programs for distillation."""

    print("=" * 60)
    print("Example 1: Register Programs")
    print("=" * 60)

    db = duckdb.connect("distillation.duckdb")
    registry = ProgramRegistry(db)
    await registry.initialize()

    # Register 3 programs with different volumes
    programs = [
        {
            "name": "sentiment_analysis",
            "baseline_model": "gpt-4o-mini",
            "daily_requests": 50000,  # High volume → Tier 1
            "executions_since_last": 10000,
            "unique_prompts": 500
        },
        {
            "name": "email_classifier",
            "baseline_model": "gpt-4o-mini",
            "daily_requests": 5000,   # Medium volume → Tier 2
            "executions_since_last": 3500,
            "unique_prompts": 200
        },
        {
            "name": "comment_classifier",
            "baseline_model": "gpt-4o-mini",
            "daily_requests": 5000,   # Medium volume → Tier 2
            "executions_since_last": 3500,
            "unique_prompts": 180
        }
    ]

    for prog in programs:
        state = ProgramState(
            program_name=prog["name"],
            baseline_model=prog["baseline_model"],
            daily_requests_avg=prog["daily_requests"],
            executions_since_last=prog["executions_since_last"],
            unique_prompts_since_last=prog["unique_prompts"]
        )
        await registry.create_or_update_program_state(state)
        print(f"✓ Registered {prog['name']}: {prog['daily_requests']} req/day")

    print("\nPrograms registered successfully!")


async def example_2_run_distillation_cycle():
    """Example 2: Run a distillation cycle."""

    print("\n" + "=" * 60)
    print("Example 2: Run Distillation Cycle")
    print("=" * 60)

    system = await setup_distillation_system()
    coordinator = system["coordinator"]

    # Run the distillation cycle
    result = await coordinator.run_distillation_cycle()

    print("\nCycle Results:")
    print(f"  Eligible programs: {result['eligible_programs']}")
    print(f"  Jobs created: {result['jobs_created']}")
    print(f"  Tier 1 programs: {result.get('tier1_count', 0)}")
    print(f"  Tier 2 programs: {result.get('tier2_count', 0)}")
    print(f"  Tier 3 programs: {result.get('tier3_count', 0)}")


async def example_3_ab_testing():
    """Example 3: A/B testing with shadow execution."""

    print("\n" + "=" * 60)
    print("Example 3: A/B Testing")
    print("=" * 60)

    system = await setup_distillation_system()
    router = system["router"]
    shadow_executor = system["shadow_executor"]

    # Simulate A/B testing for 10 requests
    program_name = "sentiment_analysis"
    variant_id = "variant-test-123"

    # Set 10% traffic to variant
    await router.set_traffic(program_name, variant_id, 0.10)

    print(f"\nTesting {program_name} with 10% traffic to {variant_id}")

    for i in range(10):
        user_id = f"user_{i}"

        # Router selects model based on traffic allocation
        model_name, selected_variant = await router.select_model(
            program_name,
            user_id
        )

        if selected_variant == variant_id:
            print(f"  Request {i+1} ({user_id}): Using STUDENT model (variant)")
        else:
            print(f"  Request {i+1} ({user_id}): Using TEACHER model (baseline)")

    # Get routing stats
    stats = await router.get_routing_stats(program_name)
    print(f"\nRouting Stats:")
    print(f"  Baseline: {stats['baseline_traffic']:.1%}")
    for variant in stats['variants']:
        print(f"  {variant['variant_id']}: {variant['traffic_percentage']}")


async def example_4_check_promotions():
    """Example 4: Check for promotion-ready variants."""

    print("\n" + "=" * 60)
    print("Example 4: Check Promotions")
    print("=" * 60)

    system = await setup_distillation_system()
    coordinator = system["coordinator"]

    # Check which variants are ready for promotion
    promotions = await coordinator.check_promotions()

    if not promotions:
        print("No variants ready for promotion.")
    else:
        print(f"Found {len(promotions)} variants ready for promotion:")
        for promo in promotions:
            print(f"\n  Program: {promo['program']}")
            print(f"  Variant: {promo['variant_id']}")
            print(f"  Reason: {promo['decision']['reason']}")
            metrics = promo['decision']['metrics']
            print(f"  Metrics:")
            print(f"    - Judgments: {metrics['total_judgments']}")
            print(f"    - Pass rate: {metrics['pass_rate']:.1%}")
            print(f"    - Avg score: {metrics['avg_score']:.2f}")
            print(f"    - Cost reduction: {metrics['cost_reduction']:.1%}")


async def example_5_promote_variant():
    """Example 5: Promote a variant with gradual rollout."""

    print("\n" + "=" * 60)
    print("Example 5: Promote Variant")
    print("=" * 60)

    system = await setup_distillation_system()
    coordinator = system["coordinator"]

    program = "sentiment_analysis"
    variant_id = "variant-test-123"

    print(f"Promoting {variant_id} for {program}")
    print("Gradual rollout: 10% → 50% → 100%")
    print("(Using 10s wait for demo - production uses 24h)")

    success = await coordinator.promote_variant(program, variant_id)

    if success:
        print("\n✓ Promotion successful!")
    else:
        print("\n✗ Promotion failed (rolled back)")


async def example_6_portfolio_view():
    """Example 6: View entire portfolio status."""

    print("\n" + "=" * 60)
    print("Example 6: Portfolio View")
    print("=" * 60)

    db = duckdb.connect("distillation.duckdb")
    registry = ProgramRegistry(db)
    await registry.initialize()

    programs = await registry.get_all_programs()

    print(f"\nProgram Portfolio ({len(programs)} programs)\n")

    for program in programs:
        state = await registry.get_program_state(program)
        if not state:
            continue

        print(f"Program: {program}")
        print(f"  Tier: {state.tier or 'Unassigned'}")
        print(f"  Baseline: {state.baseline_model}")
        print(f"  Daily requests: {state.daily_requests_avg:,}")
        print(f"  Promoted variant: {state.promoted_variant_id or 'None'}")

        if state.promoted_variant_id:
            variant = await registry.get_variant(state.promoted_variant_id)
            if variant:
                print(f"  Model: {variant.model_name}")
                print(f"  Status: {variant.status.value}")

        print()


# ============================================================
# Main
# ============================================================

async def main():
    """Run all examples."""

    print("\n")
    print("╔════════════════════════════════════════════════════════╗")
    print("║   Multi-Program Distillation System - Examples        ║")
    print("╚════════════════════════════════════════════════════════╝")

    # Run examples sequentially
    await example_1_register_programs()
    await example_2_run_distillation_cycle()
    await example_3_ab_testing()
    await example_4_check_promotions()
    # await example_5_promote_variant()  # Commented out - takes time
    await example_6_portfolio_view()

    print("\n" + "=" * 60)
    print("All examples completed!")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
