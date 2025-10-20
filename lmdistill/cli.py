"""CLI interface for LMDistill - Autonomous LLM Model Distillation."""

import asyncio
import sys
from typing import Optional

import click

from . import __version__
from .registry import ProgramRegistry
from .coordinator import DistillationCoordinator
from .models import ProgramState


@click.group()
@click.version_option(version=__version__)
def main():
    """LMDistill - Autonomous LLM Model Distillation with LLM-as-Judge."""
    pass


@main.command()
@click.option("--db", default="lmdistill.duckdb", help="Database path")
def status(db: str):
    """Show distillation status for all programs."""
    async def _status():
        registry = ProgramRegistry(db)
        await registry.initialize()

        programs = await registry.get_all_programs()

        if not programs:
            click.echo("No programs registered yet.")
            return

        click.echo(f"\n{'Program':<30} {'Tier':<10} {'Model':<20} {'Traffic':<10} {'Status':<15}")
        click.echo("-" * 95)

        for program in programs:
            tier = program.current_tier or "N/A"
            model = program.baseline_model

            # Get traffic allocation
            allocations = await registry.get_traffic_allocations(program.program_name)
            if allocations:
                primary = allocations[0]
                traffic = f"{primary.traffic_percentage:.0%}"
            else:
                traffic = "100%"

            status_str = "Eligible" if program.is_eligible else "Not eligible"

            click.echo(f"{program.program_name:<30} {tier:<10} {model:<20} {traffic:<10} {status_str:<15}")

    asyncio.run(_status())


@main.command()
@click.argument("program_name")
@click.option("--model", required=True, help="Baseline model name")
@click.option("--daily-requests", type=int, required=True, help="Daily request volume")
@click.option("--db", default="lmdistill.duckdb", help="Database path")
def register(program_name: str, model: str, daily_requests: int, db: str):
    """Register a program for distillation."""
    async def _register():
        registry = ProgramRegistry(db)
        await registry.initialize()

        program_state = ProgramState(
            program_name=program_name,
            baseline_model=model,
            current_tier=None,
            daily_requests=daily_requests,
            is_eligible=True,
        )

        await registry.create_or_update_program_state(program_state)
        click.echo(f"✓ Registered program: {program_name}")
        click.echo(f"  Model: {model}")
        click.echo(f"  Daily requests: {daily_requests:,}")

    asyncio.run(_register())


@main.command()
@click.option("--db", default="lmdistill.duckdb", help="Database path")
@click.option("--teacher-model", default="gpt-4o-mini", help="Teacher model")
@click.option("--student-model", default="gpt-4o-nano-2024-07-18", help="Base student model")
def run(db: str, teacher_model: str, student_model: str):
    """Run weekly distillation cycle."""
    async def _run():
        registry = ProgramRegistry(db)
        await registry.initialize()

        coordinator = DistillationCoordinator(
            registry=registry,
            teacher_model=teacher_model,
            base_student_model=student_model,
        )

        click.echo("Running distillation cycle...")
        result = await coordinator.run_distillation_cycle()

        click.echo(f"\n✓ Distillation cycle complete!")
        click.echo(f"  Eligible programs: {len(result['eligible'])}")
        click.echo(f"  Fine-tuning jobs created: {len(result['jobs'])}")

        if result['tier_assignment']:
            click.echo(f"\n  Tier 1 (individual): {len(result['tier_assignment'].tier1_programs)}")
            click.echo(f"  Tier 2 (grouped): {len(result['tier_assignment'].tier2_groups)} groups")
            click.echo(f"  Tier 3 (skipped): {len(result['tier_assignment'].tier3_programs)}")

    asyncio.run(_run())


@main.command()
@click.option("--db", default="lmdistill.duckdb", help="Database path")
@click.option("--status", type=click.Choice(["pending", "training", "completed", "failed"]), help="Filter by status")
def jobs(db: str, status: Optional[str]):
    """List fine-tuning jobs."""
    async def _jobs():
        registry = ProgramRegistry(db)
        await registry.initialize()

        # Get all variants
        programs = await registry.get_all_programs()

        click.echo(f"\n{'Program':<30} {'Variant':<20} {'Type':<15} {'Status':<15}")
        click.echo("-" * 85)

        for program in programs:
            variants = await registry.get_program_variants(program.program_name)
            for variant in variants:
                if status and variant.status.value != status:
                    continue

                click.echo(
                    f"{program.program_name:<30} "
                    f"{variant.variant_id[:18]:<20} "
                    f"{variant.variant_type.value:<15} "
                    f"{variant.status.value:<15}"
                )

    asyncio.run(_jobs())


@main.command()
@click.argument("program_name")
@click.option("--days", default=7, help="Number of days to show")
@click.option("--db", default="lmdistill.duckdb", help="Database path")
def metrics(program_name: str, days: int, db: str):
    """Show metrics for a program."""
    async def _metrics():
        registry = ProgramRegistry(db)
        await registry.initialize()

        # Get all variants
        variants = await registry.get_program_variants(program_name)

        if not variants:
            click.echo(f"No variants found for program: {program_name}")
            return

        click.echo(f"\nMetrics for {program_name} (last {days} days):")
        click.echo(f"\n{'Variant':<20} {'Executions':<12} {'Pass Rate':<12} {'Avg Score':<12} {'Cost/Req':<12}")
        click.echo("-" * 70)

        for variant in variants:
            metrics = await registry.get_variant_metrics(program_name, variant.variant_id, days=days)

            if metrics:
                total_execs = sum(m.execution_count for m in metrics)
                avg_pass = sum(m.pass_rate for m in metrics) / len(metrics) if metrics else 0
                avg_score = sum(m.avg_score for m in metrics) / len(metrics) if metrics else 0
                avg_cost = sum(m.cost_per_request for m in metrics) / len(metrics) if metrics else 0

                click.echo(
                    f"{variant.variant_id[:18]:<20} "
                    f"{total_execs:<12,} "
                    f"{avg_pass:>10.1%}  "
                    f"{avg_score:>10.3f}  "
                    f"${avg_cost:>9.5f}  "
                )

    asyncio.run(_metrics())


@main.command()
@click.argument("program_name")
@click.argument("variant_id")
@click.option("--db", default="lmdistill.duckdb", help="Database path")
def promote(program_name: str, variant_id: str, db: str):
    """Promote a variant to production."""
    async def _promote():
        registry = ProgramRegistry(db)
        await registry.initialize()

        coordinator = DistillationCoordinator(registry=registry)

        click.echo(f"Promoting variant {variant_id} for {program_name}...")

        await coordinator.promote_variant(program_name, variant_id)

        click.echo(f"✓ Variant promoted successfully!")

    asyncio.run(_promote())


@main.command()
@click.argument("program_name")
@click.option("--db", default="lmdistill.duckdb", help="Database path")
def rollback(program_name: str, db: str):
    """Rollback to baseline model."""
    async def _rollback():
        registry = ProgramRegistry(db)
        await registry.initialize()

        # Reset traffic to baseline
        await registry.set_traffic_allocation(program_name, "baseline", 1.0)

        click.echo(f"✓ Rolled back {program_name} to baseline model")

    asyncio.run(_rollback())


@main.command()
@click.option("--db", default="lmdistill.duckdb", help="Database path")
@click.option("--format", type=click.Choice(["csv", "json"]), default="csv", help="Output format")
@click.option("--output", help="Output file path")
def export(db: str, format: str, output: Optional[str]):
    """Export metrics to file."""
    async def _export():
        registry = ProgramRegistry(db)
        await registry.initialize()

        # Get all programs and metrics
        programs = await registry.get_all_programs()

        data = []
        for program in programs:
            variants = await registry.get_program_variants(program.program_name)
            for variant in variants:
                metrics = await registry.get_variant_metrics(program.program_name, variant.variant_id, days=30)
                data.extend([
                    {
                        "program": program.program_name,
                        "variant_id": variant.variant_id,
                        "date": m.date,
                        "executions": m.execution_count,
                        "pass_rate": m.pass_rate,
                        "avg_score": m.avg_score,
                        "cost_per_request": m.cost_per_request,
                    }
                    for m in metrics
                ])

        if format == "csv":
            import csv

            output_file = output or "lmdistill_metrics.csv"

            with open(output_file, "w", newline="") as f:
                if data:
                    writer = csv.DictWriter(f, fieldnames=data[0].keys())
                    writer.writeheader()
                    writer.writerows(data)

            click.echo(f"✓ Exported {len(data)} rows to {output_file}")

        elif format == "json":
            import json

            output_file = output or "lmdistill_metrics.json"

            with open(output_file, "w") as f:
                json.dump(data, f, indent=2, default=str)

            click.echo(f"✓ Exported {len(data)} rows to {output_file}")

    asyncio.run(_export())


if __name__ == "__main__":
    main()
