"""Program registry for tracking distillation state."""

import asyncio
import json
from datetime import datetime, date
from typing import Dict, List, Optional
import uuid

from .models import (
    ProgramState,
    Variant,
    VariantStatus,
    VariantType,
    TrafficAllocation,
    QualityJudgment,
    VariantMetrics,
)


class ProgramRegistry:
    """Registry for tracking program distillation states."""

    def __init__(self, db_connection):
        """
        Initialize registry with database connection.

        Args:
            db_connection: DuckDB connection object
        """
        self.db = db_connection
        self._initialized = False

    async def initialize(self) -> None:
        """Initialize database schema."""
        if self._initialized:
            return

        from .schema import get_schema_sql

        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            lambda: self.db.execute(get_schema_sql())
        )
        self._initialized = True

    # ============================================================
    # Program State Management
    # ============================================================

    async def get_program_state(self, program_name: str) -> Optional[ProgramState]:
        """Get distillation state for a program."""
        loop = asyncio.get_event_loop()

        result = await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                """
                SELECT * FROM program_distillation_state
                WHERE program_name = ?
                """,
                [program_name]
            ).fetchone()
        )

        if not result:
            return None

        return ProgramState(
            program_name=result[0],
            baseline_model=result[1],
            promoted_variant_id=result[2],
            last_distillation_timestamp=result[3],
            executions_since_last=result[4] or 0,
            unique_prompts_since_last=result[5] or 0,
            tier=result[6],
            tier_group=result[7],
            daily_requests_avg=result[8] or 0,
            monthly_cost=result[9] or 0.0,
            created_at=result[10],
            updated_at=result[11],
        )

    async def create_or_update_program_state(self, state: ProgramState) -> None:
        """Create or update program state."""
        loop = asyncio.get_event_loop()

        await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                """
                INSERT INTO program_distillation_state
                (program_name, baseline_model, promoted_variant_id,
                 last_distillation_timestamp, executions_since_last, unique_prompts_since_last,
                 tier, tier_group, daily_requests_avg, monthly_cost, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (program_name) DO UPDATE SET
                    baseline_model = excluded.baseline_model,
                    promoted_variant_id = excluded.promoted_variant_id,
                    last_distillation_timestamp = excluded.last_distillation_timestamp,
                    executions_since_last = excluded.executions_since_last,
                    unique_prompts_since_last = excluded.unique_prompts_since_last,
                    tier = excluded.tier,
                    tier_group = excluded.tier_group,
                    daily_requests_avg = excluded.daily_requests_avg,
                    monthly_cost = excluded.monthly_cost,
                    updated_at = excluded.updated_at
                """,
                [
                    state.program_name,
                    state.baseline_model,
                    state.promoted_variant_id,
                    state.last_distillation_timestamp,
                    state.executions_since_last,
                    state.unique_prompts_since_last,
                    state.tier,
                    state.tier_group,
                    state.daily_requests_avg,
                    state.monthly_cost,
                    datetime.utcnow(),
                ]
            )
        )

    async def get_all_programs(self) -> List[str]:
        """Get list of all program names."""
        loop = asyncio.get_event_loop()

        result = await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                "SELECT program_name FROM program_distillation_state ORDER BY program_name"
            ).fetchall()
        )

        return [row[0] for row in result]

    async def get_programs_by_tier(self, tier: int) -> List[str]:
        """Get programs in a specific tier."""
        loop = asyncio.get_event_loop()

        result = await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                "SELECT program_name FROM program_distillation_state WHERE tier = ?",
                [tier]
            ).fetchall()
        )

        return [row[0] for row in result]

    # ============================================================
    # Variant Management
    # ============================================================

    async def create_variant(self, variant: Variant) -> None:
        """Create a new model variant."""
        loop = asyncio.get_event_loop()

        program_group_json = None
        if variant.program_group:
            program_group_json = json.dumps(variant.program_group)

        await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                """
                INSERT INTO model_variants
                (variant_id, variant_type, program_name, program_group,
                 base_model, fine_tuned_model, training_job_id,
                 training_dataset_size, training_cost, trained_at,
                 status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    variant.variant_id,
                    variant.variant_type.value,
                    variant.program_name,
                    program_group_json,
                    variant.base_model,
                    variant.fine_tuned_model,
                    variant.training_job_id,
                    variant.training_dataset_size,
                    variant.training_cost,
                    variant.trained_at,
                    variant.status.value,
                    variant.created_at,
                    variant.updated_at,
                ]
            )
        )

    async def get_variant(self, variant_id: str) -> Optional[Variant]:
        """Get variant by ID."""
        loop = asyncio.get_event_loop()

        result = await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                "SELECT * FROM model_variants WHERE variant_id = ?",
                [variant_id]
            ).fetchone()
        )

        if not result:
            return None

        program_group = None
        if result[3]:  # program_group JSON
            program_group = json.loads(result[3])

        return Variant(
            variant_id=result[0],
            variant_type=VariantType(result[1]),
            program_name=result[2],
            program_group=program_group,
            base_model=result[4],
            fine_tuned_model=result[5],
            training_job_id=result[6],
            training_dataset_size=result[7],
            training_cost=result[8],
            trained_at=result[9],
            status=VariantStatus(result[10]),
            created_at=result[11],
            updated_at=result[12],
        )

    async def update_variant_status(
        self,
        variant_id: str,
        status: VariantStatus,
        fine_tuned_model: Optional[str] = None
    ) -> None:
        """Update variant status and optionally fine-tuned model name."""
        loop = asyncio.get_event_loop()

        if fine_tuned_model:
            await loop.run_in_executor(
                None,
                lambda: self.db.execute(
                    """
                    UPDATE model_variants
                    SET status = ?, fine_tuned_model = ?, updated_at = ?
                    WHERE variant_id = ?
                    """,
                    [status.value, fine_tuned_model, datetime.utcnow(), variant_id]
                )
            )
        else:
            await loop.run_in_executor(
                None,
                lambda: self.db.execute(
                    """
                    UPDATE model_variants
                    SET status = ?, updated_at = ?
                    WHERE variant_id = ?
                    """,
                    [status.value, datetime.utcnow(), variant_id]
                )
            )

    async def get_active_variants_for_program(self, program_name: str) -> List[Variant]:
        """Get all active (testing/promoted) variants for a program."""
        loop = asyncio.get_event_loop()

        result = await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                """
                SELECT * FROM model_variants
                WHERE (program_name = ? OR program_group LIKE ?)
                  AND status IN ('testing', 'promoted')
                ORDER BY created_at DESC
                """,
                [program_name, f'%"{program_name}"%']
            ).fetchall()
        )

        variants = []
        for row in result:
            program_group = None
            if row[3]:
                program_group = json.loads(row[3])

            variants.append(Variant(
                variant_id=row[0],
                variant_type=VariantType(row[1]),
                program_name=row[2],
                program_group=program_group,
                base_model=row[4],
                fine_tuned_model=row[5],
                training_job_id=row[6],
                training_dataset_size=row[7],
                training_cost=row[8],
                trained_at=row[9],
                status=VariantStatus(row[10]),
                created_at=row[11],
                updated_at=row[12],
            ))

        return variants

    # ============================================================
    # Traffic Allocation
    # ============================================================

    async def set_traffic_allocation(
        self,
        program_name: str,
        variant_id: str,
        traffic_percentage: float
    ) -> None:
        """Set traffic allocation for a program + variant."""
        loop = asyncio.get_event_loop()

        await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                """
                INSERT INTO program_traffic_allocation
                (program_name, variant_id, traffic_percentage, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (program_name, variant_id) DO UPDATE SET
                    traffic_percentage = excluded.traffic_percentage,
                    updated_at = excluded.updated_at
                """,
                [program_name, variant_id, traffic_percentage, datetime.utcnow()]
            )
        )

    async def get_traffic_allocation(
        self,
        program_name: str
    ) -> Dict[str, float]:
        """
        Get traffic allocation for a program.

        Returns:
            Dict mapping variant_id to traffic percentage
        """
        loop = asyncio.get_event_loop()

        result = await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                """
                SELECT variant_id, traffic_percentage
                FROM program_traffic_allocation
                WHERE program_name = ?
                """,
                [program_name]
            ).fetchall()
        )

        return {row[0]: row[1] for row in result}

    async def clear_traffic_allocation(self, program_name: str) -> None:
        """Clear all traffic allocation for a program."""
        loop = asyncio.get_event_loop()

        await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                "DELETE FROM program_traffic_allocation WHERE program_name = ?",
                [program_name]
            )
        )

    # ============================================================
    # Quality Judgments
    # ============================================================

    async def save_judgment(self, judgment: QualityJudgment) -> None:
        """Save a quality judgment."""
        loop = asyncio.get_event_loop()

        await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                """
                INSERT INTO quality_judgments
                (id, execution_id, program_name, variant_id,
                 teacher_response, student_response,
                 correctness_score, completeness_score, format_score, overall_score,
                 verdict, reasoning, judge_model, judge_cost, judge_latency_ms,
                 judged_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    judgment.id,
                    judgment.execution_id,
                    judgment.program_name,
                    judgment.variant_id,
                    judgment.teacher_response,
                    judgment.student_response,
                    judgment.correctness_score,
                    judgment.completeness_score,
                    judgment.format_score,
                    judgment.overall_score,
                    judgment.verdict.value,
                    judgment.reasoning,
                    judgment.judge_model,
                    judgment.judge_cost,
                    judgment.judge_latency_ms,
                    judgment.judged_at,
                ]
            )
        )

    async def get_variant_judgments(
        self,
        variant_id: str,
        limit: Optional[int] = None
    ) -> List[QualityJudgment]:
        """Get judgments for a variant."""
        loop = asyncio.get_event_loop()

        query = """
            SELECT * FROM quality_judgments
            WHERE variant_id = ?
            ORDER BY judged_at DESC
        """
        params = [variant_id]

        if limit:
            query += " LIMIT ?"
            params.append(limit)

        result = await loop.run_in_executor(
            None,
            lambda: self.db.execute(query, params).fetchall()
        )

        from .models import JudgeVerdict

        judgments = []
        for row in result:
            judgments.append(QualityJudgment(
                id=row[0],
                execution_id=row[1],
                program_name=row[2],
                variant_id=row[3],
                teacher_response=row[4],
                student_response=row[5],
                correctness_score=row[6],
                completeness_score=row[7],
                format_score=row[8],
                overall_score=row[9],
                verdict=JudgeVerdict(row[10]),
                reasoning=row[11],
                judge_model=row[12],
                judge_cost=row[13],
                judge_latency_ms=row[14],
                judged_at=row[15],
            ))

        return judgments

    # ============================================================
    # Variant Metrics
    # ============================================================

    async def update_variant_metrics(self, metrics: VariantMetrics) -> None:
        """Update aggregated metrics for a program + variant."""
        loop = asyncio.get_event_loop()

        await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                """
                INSERT INTO program_variant_metrics
                (program_name, variant_id, date,
                 total_requests, total_judgments, pass_count, fail_count,
                 avg_overall_score, avg_correctness, avg_completeness, avg_format,
                 inference_cost, judge_cost, total_cost, p_value, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (program_name, variant_id, date) DO UPDATE SET
                    total_requests = excluded.total_requests,
                    total_judgments = excluded.total_judgments,
                    pass_count = excluded.pass_count,
                    fail_count = excluded.fail_count,
                    avg_overall_score = excluded.avg_overall_score,
                    avg_correctness = excluded.avg_correctness,
                    avg_completeness = excluded.avg_completeness,
                    avg_format = excluded.avg_format,
                    inference_cost = excluded.inference_cost,
                    judge_cost = excluded.judge_cost,
                    total_cost = excluded.total_cost,
                    p_value = excluded.p_value,
                    updated_at = excluded.updated_at
                """,
                [
                    metrics.program_name,
                    metrics.variant_id,
                    metrics.date,
                    metrics.total_requests,
                    metrics.total_judgments,
                    metrics.pass_count,
                    metrics.fail_count,
                    metrics.avg_overall_score,
                    metrics.avg_correctness,
                    metrics.avg_completeness,
                    metrics.avg_format,
                    metrics.inference_cost,
                    metrics.judge_cost,
                    metrics.total_cost,
                    metrics.p_value,
                    datetime.utcnow(),
                ]
            )
        )

    async def get_variant_metrics(
        self,
        program_name: str,
        variant_id: str,
        days: int = 7
    ) -> Optional[VariantMetrics]:
        """
        Get aggregated metrics for last N days.

        Returns aggregated metrics across the time window.
        """
        loop = asyncio.get_event_loop()

        result = await loop.run_in_executor(
            None,
            lambda: self.db.execute(
                """
                SELECT
                    SUM(total_requests) as total_requests,
                    SUM(total_judgments) as total_judgments,
                    SUM(pass_count) as pass_count,
                    SUM(fail_count) as fail_count,
                    AVG(avg_overall_score) as avg_overall_score,
                    AVG(avg_correctness) as avg_correctness,
                    AVG(avg_completeness) as avg_completeness,
                    AVG(avg_format) as avg_format,
                    SUM(inference_cost) as inference_cost,
                    SUM(judge_cost) as judge_cost,
                    SUM(total_cost) as total_cost,
                    AVG(p_value) as p_value
                FROM program_variant_metrics
                WHERE program_name = ?
                  AND variant_id = ?
                  AND date >= CURRENT_DATE - INTERVAL ? DAY
                """,
                [program_name, variant_id, days]
            ).fetchone()
        )

        if not result or result[0] is None:
            return None

        return VariantMetrics(
            program_name=program_name,
            variant_id=variant_id,
            date=date.today(),
            total_requests=result[0] or 0,
            total_judgments=result[1] or 0,
            pass_count=result[2] or 0,
            fail_count=result[3] or 0,
            avg_overall_score=result[4] or 0.0,
            avg_correctness=result[5] or 0.0,
            avg_completeness=result[6] or 0.0,
            avg_format=result[7] or 0.0,
            inference_cost=result[8] or 0.0,
            judge_cost=result[9] or 0.0,
            total_cost=result[10] or 0.0,
            p_value=result[11],
        )
