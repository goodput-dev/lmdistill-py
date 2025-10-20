"""Tests for data models."""

from datetime import datetime

from lmdistill import (
    Variant,
    VariantStatus,
    VariantType,
    ProgramState,
    QualityJudgment,
    JudgeVerdict,
    PromotionCriteria,
)


def test_variant_creation():
    """Test creating a Variant."""
    variant = Variant(
        variant_id="variant-123",
        variant_type=VariantType.INDIVIDUAL,
        program_names=["test_program"],
        model_name="gpt-4o-nano-ft-123",
        status=VariantStatus.ACTIVE,
    )

    assert variant.variant_id == "variant-123"
    assert variant.variant_type == VariantType.INDIVIDUAL
    assert variant.program_names == ["test_program"]
    assert variant.status == VariantStatus.ACTIVE


def test_program_state_creation():
    """Test creating a ProgramState."""
    program = ProgramState(
        program_name="test_program",
        baseline_model="gpt-4o-mini",
        current_tier="tier1",
        daily_requests=15000,
        is_eligible=True,
    )

    assert program.program_name == "test_program"
    assert program.baseline_model == "gpt-4o-mini"
    assert program.current_tier == "tier1"
    assert program.daily_requests == 15000
    assert program.is_eligible is True


def test_program_state_eligibility():
    """Test program eligibility check."""
    # Eligible program
    eligible = ProgramState(
        program_name="eligible",
        baseline_model="gpt-4o-mini",
        daily_requests=5000,
        total_executions=2000,
        unique_prompts=150,
    )

    assert eligible.is_eligible_for_distillation() is True

    # Not enough executions
    not_eligible_execs = ProgramState(
        program_name="not_eligible",
        baseline_model="gpt-4o-mini",
        daily_requests=5000,
        total_executions=500,
        unique_prompts=150,
    )

    assert not_eligible_execs.is_eligible_for_distillation() is False

    # Not enough unique prompts
    not_eligible_prompts = ProgramState(
        program_name="not_eligible",
        baseline_model="gpt-4o-mini",
        daily_requests=5000,
        total_executions=2000,
        unique_prompts=50,
    )

    assert not_eligible_prompts.is_eligible_for_distillation() is False


def test_quality_judgment_creation():
    """Test creating a QualityJudgment."""
    judgment = QualityJudgment(
        id="judgment-123",
        execution_id="exec-123",
        program_name="test_program",
        variant_id="variant-123",
        correctness_score=95.0,
        completeness_score=90.0,
        format_score=100.0,
        overall_score=95.0,
        verdict=JudgeVerdict.PASS,
        reasoning="Student response matches teacher response.",
        teacher_output={"result": "positive"},
        student_output={"result": "positive"},
        timestamp=datetime.now(),
    )

    assert judgment.verdict == JudgeVerdict.PASS
    assert judgment.overall_score == 95.0
    assert judgment.correctness_score == 95.0


def test_promotion_criteria_met():
    """Test promotion criteria evaluation."""
    criteria = PromotionCriteria(
        min_judgments=1000,
        min_pass_rate=0.95,
        min_avg_score=0.90,
        min_cost_reduction=0.50,
        max_p_value=0.05,
    )

    # All criteria met
    assert criteria.is_met(
        total_judgments=1500,
        pass_rate=0.97,
        avg_score=0.93,
        cost_reduction=0.60,
        p_value=0.01,
    ) is True

    # Not enough judgments
    assert criteria.is_met(
        total_judgments=500,
        pass_rate=0.97,
        avg_score=0.93,
        cost_reduction=0.60,
        p_value=0.01,
    ) is False

    # Pass rate too low
    assert criteria.is_met(
        total_judgments=1500,
        pass_rate=0.90,
        avg_score=0.93,
        cost_reduction=0.60,
        p_value=0.01,
    ) is False

    # Cost reduction insufficient
    assert criteria.is_met(
        total_judgments=1500,
        pass_rate=0.97,
        avg_score=0.93,
        cost_reduction=0.40,
        p_value=0.01,
    ) is False

    # Not statistically significant
    assert criteria.is_met(
        total_judgments=1500,
        pass_rate=0.97,
        avg_score=0.93,
        cost_reduction=0.60,
        p_value=0.10,
    ) is False
