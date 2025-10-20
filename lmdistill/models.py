"""Data models for distillation system."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional
from enum import Enum


class VariantStatus(str, Enum):
    """Status of a model variant."""
    TRAINING = "training"
    TESTING = "testing"
    PROMOTED = "promoted"
    RETIRED = "retired"


class VariantType(str, Enum):
    """Type of model variant."""
    INDIVIDUAL = "individual"  # Single program
    GROUPED = "grouped"  # Multiple programs


class JudgeVerdict(str, Enum):
    """LLM judge verdict."""
    PASS = "pass"
    FAIL = "fail"


@dataclass
class Variant:
    """Model variant (individual or grouped)."""
    variant_id: str
    variant_type: VariantType
    base_model: str
    fine_tuned_model: Optional[str] = None

    # For individual variants
    program_name: Optional[str] = None

    # For grouped variants
    program_group: Optional[List[str]] = None

    # Training metadata
    training_job_id: Optional[str] = None
    training_dataset_size: Optional[int] = None
    training_cost: Optional[float] = None
    trained_at: Optional[datetime] = None

    # Status
    status: VariantStatus = VariantStatus.TRAINING
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def model_name(self) -> str:
        """Get the model name to use for inference."""
        return self.fine_tuned_model or self.base_model


@dataclass
class ProgramState:
    """Distillation state for a single program."""
    program_name: str
    baseline_model: str

    # Variants
    promoted_variant_id: Optional[str] = None

    # Eligibility
    last_distillation_timestamp: Optional[datetime] = None
    executions_since_last: int = 0
    unique_prompts_since_last: int = 0

    # Tier assignment
    tier: Optional[int] = None  # 1, 2, or 3
    tier_group: Optional[str] = None

    # Stats
    daily_requests_avg: int = 0
    monthly_cost: float = 0.0

    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)

    def is_eligible_for_distillation(
        self,
        min_executions: int = 1000,
        min_unique_prompts: int = 100
    ) -> bool:
        """Check if program is eligible for distillation."""
        return (
            self.executions_since_last >= min_executions and
            self.unique_prompts_since_last >= min_unique_prompts
        )


@dataclass
class TrafficAllocation:
    """Traffic allocation for a program + variant."""
    program_name: str
    variant_id: str
    traffic_percentage: float  # 0.0 to 1.0
    started_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class QualityJudgment:
    """LLM judge evaluation of student vs teacher."""
    id: str
    execution_id: str
    program_name: str
    variant_id: str

    # Responses
    teacher_response: str
    student_response: str

    # Scores (0-1)
    correctness_score: float
    completeness_score: float
    format_score: float
    overall_score: float

    # Verdict
    verdict: JudgeVerdict
    reasoning: str

    # Judge metadata
    judge_model: str
    judge_cost: float
    judge_latency_ms: float

    judged_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class VariantMetrics:
    """Aggregated metrics for a program + variant."""
    program_name: str
    variant_id: str
    date: datetime

    # Counts
    total_requests: int = 0
    total_judgments: int = 0
    pass_count: int = 0
    fail_count: int = 0

    # Quality scores
    avg_overall_score: float = 0.0
    avg_correctness: float = 0.0
    avg_completeness: float = 0.0
    avg_format: float = 0.0

    # Costs
    inference_cost: float = 0.0
    judge_cost: float = 0.0
    total_cost: float = 0.0

    # Statistical significance
    p_value: Optional[float] = None

    @property
    def pass_rate(self) -> float:
        """Calculate pass rate."""
        if self.total_judgments == 0:
            return 0.0
        return self.pass_count / self.total_judgments

    @property
    def cost_per_request(self) -> float:
        """Calculate cost per request."""
        if self.total_requests == 0:
            return 0.0
        return self.total_cost / self.total_requests


@dataclass
class PromotionCriteria:
    """Criteria for auto-promoting a variant."""
    min_judgments: int = 1000
    min_pass_rate: float = 0.95
    min_avg_score: float = 0.90
    min_cost_reduction: float = 0.50
    max_p_value: float = 0.05

    def is_met(self, metrics: VariantMetrics, baseline_cost: float) -> tuple[bool, str]:
        """
        Check if promotion criteria are met.

        Returns:
            (is_met, reason)
        """
        if metrics.total_judgments < self.min_judgments:
            return False, f"Need {self.min_judgments}+ judgments (have {metrics.total_judgments})"

        if metrics.pass_rate < self.min_pass_rate:
            return False, f"Pass rate {metrics.pass_rate:.1%} < {self.min_pass_rate:.1%}"

        if metrics.avg_overall_score < self.min_avg_score:
            return False, f"Avg score {metrics.avg_overall_score:.2f} < {self.min_avg_score:.2f}"

        # Calculate cost reduction
        if baseline_cost > 0:
            cost_reduction = (baseline_cost - metrics.cost_per_request) / baseline_cost
            if cost_reduction < self.min_cost_reduction:
                return False, f"Cost reduction {cost_reduction:.1%} < {self.min_cost_reduction:.1%}"

        if metrics.p_value is not None and metrics.p_value > self.max_p_value:
            return False, f"Not statistically significant (p={metrics.p_value:.3f})"

        return True, "All criteria met"


@dataclass
class TierAssignment:
    """Tier assignment for program portfolio."""
    tier1_programs: List[str] = field(default_factory=list)  # Individual models
    tier2_groups: List[List[str]] = field(default_factory=list)  # Grouped models
    tier3_programs: List[str] = field(default_factory=list)  # Skip distillation

    def get_tier_for_program(self, program_name: str) -> int:
        """Get tier number for a program."""
        if program_name in self.tier1_programs:
            return 1

        for group in self.tier2_groups:
            if program_name in group:
                return 2

        if program_name in self.tier3_programs:
            return 3

        return 3  # Default to tier 3
