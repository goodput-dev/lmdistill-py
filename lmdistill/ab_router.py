"""Multi-program A/B router for traffic routing."""

import hashlib
import random
from typing import Dict, Optional
import logging

from .registry import ProgramRegistry
from .models import ProgramState, Variant

logger = logging.getLogger(__name__)


class MultiProgramABRouter:
    """
    Route requests across programs with per-program variant selection.

    Features:
    - Consistent hashing for user assignment
    - Per-program traffic allocation
    - Independent A/B testing per program
    """

    def __init__(self, registry: ProgramRegistry):
        """
        Initialize A/B router.

        Args:
            registry: ProgramRegistry instance
        """
        self.registry = registry
        self._traffic_cache: Dict[str, Dict[str, float]] = {}
        self._cache_ttl = 60  # Cache traffic allocation for 60s

    async def select_model(
        self,
        program_name: str,
        user_id: Optional[str] = None
    ) -> tuple[str, Optional[str]]:
        """
        Select model variant for this program + user.

        Args:
            program_name: Program name
            user_id: Optional user ID for consistent assignment

        Returns:
            (model_name, variant_id) tuple
            variant_id is None for baseline model
        """
        # Get program state
        state = await self.registry.get_program_state(program_name)
        if not state:
            logger.warning(f"Program {program_name} not found in registry")
            return "gpt-4o-mini", None  # Default fallback

        # Check if program has any variants
        traffic_allocation = await self._get_traffic_allocation(program_name)

        if not traffic_allocation:
            # No variants, use baseline
            return state.baseline_model, None

        # Check if there's a promoted variant (100% traffic)
        if state.promoted_variant_id:
            promoted = await self.registry.get_variant(state.promoted_variant_id)
            if promoted and promoted.status.value == "promoted":
                return promoted.model_name, state.promoted_variant_id

        # A/B test: Use consistent hashing to assign user to variant
        hash_val = self._hash_user(program_name, user_id)

        # Map hash to variant based on traffic allocation
        cumulative = 0.0
        for variant_id, traffic in traffic_allocation.items():
            cumulative += traffic
            if hash_val < cumulative:
                variant = await self.registry.get_variant(variant_id)
                if variant:
                    return variant.model_name, variant_id

        # Fallback to baseline
        return state.baseline_model, None

    def _hash_user(self, program_name: str, user_id: Optional[str]) -> float:
        """
        Hash user + program to a value between 0 and 1.

        Args:
            program_name: Program name
            user_id: User ID (None for random)

        Returns:
            Hash value 0.0-1.0
        """
        if user_id:
            # Consistent hashing: same user always gets same bucket
            hash_input = f"{program_name}:{user_id}"
            hash_bytes = hashlib.md5(hash_input.encode()).digest()
            hash_int = int.from_bytes(hash_bytes[:4], byteorder='big')
            return (hash_int % 100) / 100.0
        else:
            # Random assignment
            return random.random()

    async def _get_traffic_allocation(self, program_name: str) -> Dict[str, float]:
        """
        Get traffic allocation for a program (with caching).

        Args:
            program_name: Program name

        Returns:
            Dict mapping variant_id to traffic percentage (0.0-1.0)
        """
        # Check cache
        if program_name in self._traffic_cache:
            return self._traffic_cache[program_name]

        # Fetch from registry
        allocation = await self.registry.get_traffic_allocation(program_name)

        # Cache it
        self._traffic_cache[program_name] = allocation

        return allocation

    async def set_traffic(
        self,
        program_name: str,
        variant_id: str,
        traffic_percentage: float
    ) -> None:
        """
        Set traffic allocation for a program + variant.

        Args:
            program_name: Program name
            variant_id: Variant ID
            traffic_percentage: Traffic percentage (0.0-1.0)
        """
        await self.registry.set_traffic_allocation(
            program_name,
            variant_id,
            traffic_percentage
        )

        # Invalidate cache
        if program_name in self._traffic_cache:
            del self._traffic_cache[program_name]

        logger.info(
            f"Set traffic for {program_name} variant {variant_id}: "
            f"{traffic_percentage:.1%}"
        )

    async def clear_traffic(self, program_name: str) -> None:
        """
        Clear all traffic allocation for a program (revert to baseline).

        Args:
            program_name: Program name
        """
        await self.registry.clear_traffic_allocation(program_name)

        # Invalidate cache
        if program_name in self._traffic_cache:
            del self._traffic_cache[program_name]

        logger.info(f"Cleared traffic allocation for {program_name}")

    async def get_routing_stats(self, program_name: str) -> Dict:
        """
        Get routing statistics for a program.

        Args:
            program_name: Program name

        Returns:
            Dict with routing stats
        """
        state = await self.registry.get_program_state(program_name)
        if not state:
            return {}

        traffic = await self._get_traffic_allocation(program_name)

        # Calculate baseline traffic (1.0 - sum of variant traffic)
        variant_traffic = sum(traffic.values())
        baseline_traffic = max(0.0, 1.0 - variant_traffic)

        return {
            "program_name": program_name,
            "baseline_model": state.baseline_model,
            "baseline_traffic": baseline_traffic,
            "variants": [
                {
                    "variant_id": vid,
                    "traffic": t,
                    "traffic_percentage": f"{t*100:.1f}%"
                }
                for vid, t in traffic.items()
            ],
            "promoted_variant_id": state.promoted_variant_id
        }


class GradualRollout:
    """
    Gradual rollout for safe variant promotion.

    Stages: 10% → 50% → 100% with monitoring between stages.
    """

    def __init__(self, router: MultiProgramABRouter, registry: ProgramRegistry):
        """
        Initialize gradual rollout.

        Args:
            router: MultiProgramABRouter instance
            registry: ProgramRegistry instance
        """
        self.router = router
        self.registry = registry

    async def promote_variant(
        self,
        program_name: str,
        variant_id: str,
        stages: list[float] = [0.50, 1.00],
        wait_seconds: int = 86400  # 24 hours
    ) -> bool:
        """
        Gradually promote a variant with quality monitoring.

        Args:
            program_name: Program name
            variant_id: Variant ID to promote
            stages: Traffic stages (e.g., [0.50, 1.00] for 50% then 100%)
            wait_seconds: Seconds to wait between stages

        Returns:
            True if promoted successfully, False if rolled back
        """
        import asyncio

        logger.info(
            f"Starting gradual rollout for {program_name} variant {variant_id}"
        )

        for stage_num, traffic in enumerate(stages, 1):
            logger.info(
                f"Stage {stage_num}/{len(stages)}: "
                f"Setting traffic to {traffic:.1%}"
            )

            # Set traffic
            await self.router.set_traffic(program_name, variant_id, traffic)

            # Wait for monitoring
            if stage_num < len(stages):
                logger.info(f"Waiting {wait_seconds}s for quality monitoring...")
                await asyncio.sleep(wait_seconds)

                # Check quality
                if not await self._check_quality(program_name, variant_id):
                    logger.warning(
                        f"Quality degradation detected at stage {stage_num}. "
                        f"Rolling back."
                    )
                    await self._rollback(program_name, variant_id)
                    return False

        # Final promotion
        logger.info(f"Finalizing promotion for {program_name} variant {variant_id}")
        await self._finalize_promotion(program_name, variant_id)

        return True

    async def _check_quality(self, program_name: str, variant_id: str) -> bool:
        """
        Check if variant quality is acceptable.

        Args:
            program_name: Program name
            variant_id: Variant ID

        Returns:
            True if quality is good, False otherwise
        """
        # Get recent metrics
        metrics = await self.registry.get_variant_metrics(
            program_name,
            variant_id,
            days=1  # Last 24h
        )

        if not metrics:
            logger.warning("No metrics available for quality check")
            return True  # Proceed if no data

        # Check pass rate
        if metrics.pass_rate < 0.90:
            logger.warning(
                f"Pass rate dropped to {metrics.pass_rate:.1%} (threshold: 90%)"
            )
            return False

        # Check overall score
        if metrics.avg_overall_score < 0.85:
            logger.warning(
                f"Avg score dropped to {metrics.avg_overall_score:.2f} (threshold: 0.85)"
            )
            return False

        logger.info(
            f"Quality check passed: "
            f"pass_rate={metrics.pass_rate:.1%}, "
            f"score={metrics.avg_overall_score:.2f}"
        )
        return True

    async def _rollback(self, program_name: str, variant_id: str) -> None:
        """
        Rollback to baseline model.

        Args:
            program_name: Program name
            variant_id: Variant ID to rollback
        """
        logger.info(f"Rolling back {program_name} variant {variant_id}")

        # Clear traffic allocation (revert to baseline)
        await self.router.clear_traffic(program_name)

        # Update variant status to retired
        await self.registry.update_variant_status(variant_id, "retired")

    async def _finalize_promotion(self, program_name: str, variant_id: str) -> None:
        """
        Finalize promotion (mark as promoted, update program state).

        Args:
            program_name: Program name
            variant_id: Variant ID
        """
        # Update variant status to promoted
        from .models import VariantStatus
        await self.registry.update_variant_status(variant_id, VariantStatus.PROMOTED)

        # Update program state
        state = await self.registry.get_program_state(program_name)
        if state:
            state.promoted_variant_id = variant_id
            await self.registry.create_or_update_program_state(state)

        logger.info(f"Promotion finalized for {program_name} variant {variant_id}")
