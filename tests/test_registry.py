"""Tests for ProgramRegistry."""

import pytest

from lmdistill import (
    ProgramRegistry,
    ProgramState,
    Variant,
    VariantStatus,
    VariantType,
)


@pytest.mark.asyncio
async def test_initialize_registry(registry):
    """Test registry initialization."""
    assert registry is not None


@pytest.mark.asyncio
async def test_create_program_state(registry):
    """Test creating a program state."""
    program = ProgramState(
        program_name="test_program",
        baseline_model="gpt-4o-mini",
        current_tier=None,
        daily_requests=5000,
        is_eligible=True,
    )

    await registry.create_or_update_program_state(program)

    result = await registry.get_program_state("test_program")

    assert result is not None
    assert result.program_name == "test_program"
    assert result.baseline_model == "gpt-4o-mini"
    assert result.daily_requests == 5000
    assert result.is_eligible is True


@pytest.mark.asyncio
async def test_update_program_state(registry):
    """Test updating a program state."""
    program = ProgramState(
        program_name="test_program",
        baseline_model="gpt-4o-mini",
        daily_requests=5000,
    )

    await registry.create_or_update_program_state(program)

    # Update
    updated = ProgramState(
        program_name="test_program",
        baseline_model="gpt-4o-mini",
        daily_requests=10000,
        current_tier="tier1",
    )

    await registry.create_or_update_program_state(updated)

    result = await registry.get_program_state("test_program")

    assert result.daily_requests == 10000
    assert result.current_tier == "tier1"


@pytest.mark.asyncio
async def test_create_variant(registry):
    """Test creating a variant."""
    variant = Variant(
        variant_id="variant-123",
        variant_type=VariantType.INDIVIDUAL,
        program_names=["test_program"],
        model_name="gpt-4o-nano-ft-123",
        fine_tuning_job_id="ft-job-123",
        status=VariantStatus.TRAINING,
    )

    await registry.create_variant(variant)

    result = await registry.get_variant("variant-123")

    assert result is not None
    assert result.variant_id == "variant-123"
    assert result.variant_type == VariantType.INDIVIDUAL
    assert result.model_name == "gpt-4o-nano-ft-123"
    assert result.status == VariantStatus.TRAINING


@pytest.mark.asyncio
async def test_get_program_variants(registry):
    """Test getting all variants for a program."""
    # Create program
    program = ProgramState(
        program_name="test_program",
        baseline_model="gpt-4o-mini",
        daily_requests=5000,
    )
    await registry.create_or_update_program_state(program)

    # Create variants
    variant1 = Variant(
        variant_id="variant-1",
        variant_type=VariantType.INDIVIDUAL,
        program_names=["test_program"],
        model_name="model-1",
        status=VariantStatus.ACTIVE,
    )
    variant2 = Variant(
        variant_id="variant-2",
        variant_type=VariantType.INDIVIDUAL,
        program_names=["test_program"],
        model_name="model-2",
        status=VariantStatus.TRAINING,
    )

    await registry.create_variant(variant1)
    await registry.create_variant(variant2)

    variants = await registry.get_program_variants("test_program")

    assert len(variants) == 2
    assert {v.variant_id for v in variants} == {"variant-1", "variant-2"}


@pytest.mark.asyncio
async def test_set_traffic_allocation(registry):
    """Test setting traffic allocation."""
    await registry.set_traffic_allocation("test_program", "variant-123", 0.1)

    allocations = await registry.get_traffic_allocations("test_program")

    assert len(allocations) == 1
    assert allocations[0].variant_id == "variant-123"
    assert allocations[0].traffic_percentage == 0.1


@pytest.mark.asyncio
async def test_get_all_programs(registry):
    """Test getting all programs."""
    # Create programs
    program1 = ProgramState(
        program_name="program1",
        baseline_model="gpt-4o-mini",
        daily_requests=5000,
    )
    program2 = ProgramState(
        program_name="program2",
        baseline_model="gpt-4o-mini",
        daily_requests=10000,
    )

    await registry.create_or_update_program_state(program1)
    await registry.create_or_update_program_state(program2)

    programs = await registry.get_all_programs()

    assert len(programs) == 2
    assert {p.program_name for p in programs} == {"program1", "program2"}
