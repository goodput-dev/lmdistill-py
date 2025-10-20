"""Tiered distillation strategy for program portfolio management."""

import asyncio
from typing import Dict, List, Optional, Tuple
import logging

from .models import TierAssignment, ProgramState

logger = logging.getLogger(__name__)


class TieredDistillationStrategy:
    """
    Assign programs to tiers and group similar programs for distillation.

    Tier 1: High-volume programs (>10K req/day) → Individual models
    Tier 2: Medium-volume programs (1K-10K req/day) → Grouped models
    Tier 3: Low-volume programs (<1K req/day) → Skip distillation
    """

    def __init__(
        self,
        registry,
        tier1_threshold: int = 10000,
        tier2_threshold: int = 1000,
        tier2_group_size: int = 3
    ):
        """
        Initialize tiered strategy.

        Args:
            registry: ProgramRegistry instance
            tier1_threshold: Daily request threshold for tier 1
            tier2_threshold: Daily request threshold for tier 2
            tier2_group_size: Target number of programs per tier 2 group
        """
        self.registry = registry
        self.tier1_threshold = tier1_threshold
        self.tier2_threshold = tier2_threshold
        self.tier2_group_size = tier2_group_size

    async def assign_tiers(self, programs: List[str]) -> TierAssignment:
        """
        Assign programs to tiers based on volume.

        Args:
            programs: List of program names

        Returns:
            TierAssignment with programs sorted into tiers
        """
        tier1_programs = []
        tier2_programs = []
        tier3_programs = []

        # Get stats for all programs
        program_stats = {}
        for program in programs:
            state = await self.registry.get_program_state(program)
            if state:
                program_stats[program] = state.daily_requests_avg
            else:
                program_stats[program] = 0

        # Assign to tiers
        for program, daily_requests in program_stats.items():
            if daily_requests >= self.tier1_threshold:
                tier1_programs.append(program)
            elif daily_requests >= self.tier2_threshold:
                tier2_programs.append(program)
            else:
                tier3_programs.append(program)

        # Group tier 2 programs by similarity
        tier2_groups = await self._group_similar_programs(tier2_programs)

        logger.info(
            f"Tier assignment: Tier1={len(tier1_programs)}, "
            f"Tier2={len(tier2_programs)} ({len(tier2_groups)} groups), "
            f"Tier3={len(tier3_programs)}"
        )

        return TierAssignment(
            tier1_programs=tier1_programs,
            tier2_groups=tier2_groups,
            tier3_programs=tier3_programs
        )

    async def _group_similar_programs(
        self,
        programs: List[str]
    ) -> List[List[str]]:
        """
        Group similar programs for shared fine-tuning.

        For now, uses simple volume-based grouping.
        In production, could use:
        - Schema similarity (input/output types)
        - Task similarity (NLP task types)
        - Domain similarity (same business domain)

        Args:
            programs: List of tier 2 programs

        Returns:
            List of program groups
        """
        if len(programs) == 0:
            return []

        # Simple grouping: just batch programs together
        # In production, add similarity detection
        groups = []
        current_group = []

        for program in programs:
            current_group.append(program)

            if len(current_group) >= self.tier2_group_size:
                groups.append(current_group)
                current_group = []

        # Add remaining programs
        if current_group:
            groups.append(current_group)

        return groups

    async def update_program_tiers(self, assignment: TierAssignment) -> None:
        """
        Update program states with tier assignments.

        Args:
            assignment: TierAssignment to apply
        """
        # Tier 1: Individual programs
        for program in assignment.tier1_programs:
            state = await self.registry.get_program_state(program)
            if state:
                state.tier = 1
                state.tier_group = None
                await self.registry.create_or_update_program_state(state)

        # Tier 2: Grouped programs
        for i, group in enumerate(assignment.tier2_groups):
            group_name = f"group_{i+1}"
            for program in group:
                state = await self.registry.get_program_state(program)
                if state:
                    state.tier = 2
                    state.tier_group = group_name
                    await self.registry.create_or_update_program_state(state)

        # Tier 3: Low-volume programs
        for program in assignment.tier3_programs:
            state = await self.registry.get_program_state(program)
            if state:
                state.tier = 3
                state.tier_group = None
                await self.registry.create_or_update_program_state(state)


class ProgramSimilarityDetector:
    """
    Detect similar programs for grouping (future enhancement).

    Currently placeholder - can be extended to analyze:
    - Input/output schema similarity
    - Task type similarity (classification, generation, etc.)
    - Domain similarity (finance, healthcare, etc.)
    """

    async def compute_similarity(
        self,
        program1: str,
        program2: str
    ) -> float:
        """
        Compute similarity score between two programs.

        Args:
            program1: First program name
            program2: Second program name

        Returns:
            Similarity score 0-1
        """
        # Placeholder: always return 0.5
        # In production, implement:
        # - Schema embedding similarity
        # - Example-based similarity
        # - Metadata similarity
        return 0.5

    async def group_by_similarity(
        self,
        programs: List[str],
        similarity_threshold: float = 0.7,
        max_group_size: int = 5
    ) -> List[List[str]]:
        """
        Group programs by similarity using clustering.

        Args:
            programs: List of program names
            similarity_threshold: Minimum similarity for grouping
            max_group_size: Maximum programs per group

        Returns:
            List of program groups
        """
        # Placeholder: simple sequential grouping
        # In production, implement clustering algorithm
        groups = []
        current_group = []

        for program in programs:
            current_group.append(program)
            if len(current_group) >= max_group_size:
                groups.append(current_group)
                current_group = []

        if current_group:
            groups.append(current_group)

        return groups
