"""Multi-program distillation system for automated model optimization.

LMDistill enables autonomous LLM cost reduction through model distillation with LLM-as-Judge.
Supports multi-program portfolio management with intelligent tiering and auto-promotion.

Example:
    >>> from lmdistill import ProgramRegistry, DistillationCoordinator
    >>> registry = ProgramRegistry("lmdistill.duckdb")
    >>> coordinator = DistillationCoordinator(registry=registry)
    >>> await coordinator.run_distillation_cycle()
"""

__version__ = "0.1.0"

from .models import (
    Variant,
    VariantStatus,
    VariantType,
    ProgramState,
    TrafficAllocation,
    QualityJudgment,
    JudgeVerdict,
    VariantMetrics,
    PromotionCriteria,
    TierAssignment,
)

from .registry import ProgramRegistry

from .shadow_executor import (
    ShadowExecutor,
    LLMJudge,
    AdaptiveJudgingStrategy,
    JudgeWorker,
)

from .tiered_strategy import (
    TieredDistillationStrategy,
    ProgramSimilarityDetector,
)

from .ab_router import (
    MultiProgramABRouter,
    GradualRollout,
)

from .coordinator import DistillationCoordinator

__all__ = [
    # Models
    "Variant",
    "VariantStatus",
    "VariantType",
    "ProgramState",
    "TrafficAllocation",
    "QualityJudgment",
    "JudgeVerdict",
    "VariantMetrics",
    "PromotionCriteria",
    "TierAssignment",
    # Registry
    "ProgramRegistry",
    # Shadow Execution & Judging
    "ShadowExecutor",
    "LLMJudge",
    "AdaptiveJudgingStrategy",
    "JudgeWorker",
    # Tiering & Strategy
    "TieredDistillationStrategy",
    "ProgramSimilarityDetector",
    # Routing
    "MultiProgramABRouter",
    "GradualRollout",
    # Coordination
    "DistillationCoordinator",
]
