"""Distillation coordinator for multi-program orchestration."""

import asyncio
import json
import uuid
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import logging

from .registry import ProgramRegistry
from .models import (
    Variant,
    VariantType,
    VariantStatus,
    ProgramState,
    PromotionCriteria,
)
from .tiered_strategy import TieredDistillationStrategy
from .ab_router import MultiProgramABRouter, GradualRollout

logger = logging.getLogger(__name__)


class DistillationCoordinator:
    """
    Orchestrate distillation across multiple programs.

    Weekly cycle:
    1. Identify eligible programs
    2. Assign to tiers
    3. Create fine-tuning jobs (individual or grouped)
    4. Deploy variants for A/B testing
    5. Monitor and auto-promote
    """

    def __init__(
        self,
        registry: ProgramRegistry,
        strategy: TieredDistillationStrategy,
        router: MultiProgramABRouter,
        finetuning_manager,  # From existing finetuning.py
        base_model: str = "gpt-4o-nano-2024-07-18",
        teacher_model: str = "gpt-4o-mini"
    ):
        """
        Initialize coordinator.

        Args:
            registry: ProgramRegistry instance
            strategy: TieredDistillationStrategy instance
            router: MultiProgramABRouter instance
            finetuning_manager: FineTuningManager from finetuning.py
            base_model: Base model for distillation
            teacher_model: Teacher model
        """
        self.registry = registry
        self.strategy = strategy
        self.router = router
        self.finetuning_manager = finetuning_manager
        self.base_model = base_model
        self.teacher_model = teacher_model

    async def run_distillation_cycle(self) -> Dict:
        """
        Run a complete distillation cycle.

        Returns:
            Dict with cycle results
        """
        logger.info("=" * 60)
        logger.info("Starting distillation cycle")
        logger.info("=" * 60)

        # Step 1: Find eligible programs
        logger.info("\nStep 1: Finding eligible programs...")
        eligible = await self._find_eligible_programs()
        logger.info(f"Found {len(eligible)} eligible programs: {eligible}")

        if not eligible:
            logger.info("No eligible programs. Cycle complete.")
            return {"eligible_programs": 0, "jobs_created": 0}

        # Step 2: Assign to tiers
        logger.info("\nStep 2: Assigning programs to tiers...")
        tier_assignment = await self.strategy.assign_tiers(eligible)
        await self.strategy.update_program_tiers(tier_assignment)

        logger.info(f"Tier 1 (individual): {tier_assignment.tier1_programs}")
        logger.info(f"Tier 2 (grouped): {tier_assignment.tier2_groups}")
        logger.info(f"Tier 3 (skip): {tier_assignment.tier3_programs}")

        # Step 3: Create fine-tuning jobs
        logger.info("\nStep 3: Creating fine-tuning jobs...")
        jobs = await self._create_finetuning_jobs(tier_assignment)
        logger.info(f"Created {len(jobs)} fine-tuning jobs")

        # Step 4: Monitor jobs (in background)
        logger.info("\nStep 4: Monitoring jobs (async)...")
        asyncio.create_task(self._monitor_and_deploy_jobs(jobs))

        logger.info("\n" + "=" * 60)
        logger.info("Distillation cycle started")
        logger.info("=" * 60)

        return {
            "eligible_programs": len(eligible),
            "jobs_created": len(jobs),
            "tier1_count": len(tier_assignment.tier1_programs),
            "tier2_count": len([p for group in tier_assignment.tier2_groups for p in group]),
            "tier3_count": len(tier_assignment.tier3_programs)
        }

    async def _find_eligible_programs(self) -> List[str]:
        """
        Find programs eligible for distillation.

        Eligibility criteria:
        - ≥1000 new executions since last distillation
        - ≥100 unique prompts
        - Error rate <5%
        """
        all_programs = await self.registry.get_all_programs()
        eligible = []

        for program in all_programs:
            state = await self.registry.get_program_state(program)
            if not state:
                continue

            if state.is_eligible_for_distillation(
                min_executions=1000,
                min_unique_prompts=100
            ):
                eligible.append(program)
                logger.debug(
                    f"{program}: eligible "
                    f"(execs={state.executions_since_last}, "
                    f"prompts={state.unique_prompts_since_last})"
                )

        return eligible

    async def _create_finetuning_jobs(self, tier_assignment) -> List[Dict]:
        """
        Create fine-tuning jobs for eligible programs.

        Args:
            tier_assignment: TierAssignment

        Returns:
            List of job dicts
        """
        jobs = []

        # Tier 1: Individual models
        for program in tier_assignment.tier1_programs:
            job = await self._create_individual_job(program)
            if job:
                jobs.append(job)

        # Tier 2: Grouped models
        for group in tier_assignment.tier2_groups:
            job = await self._create_grouped_job(group)
            if job:
                jobs.append(job)

        return jobs

    async def _create_individual_job(self, program: str) -> Optional[Dict]:
        """
        Create fine-tuning job for a single program.

        Args:
            program: Program name

        Returns:
            Job dict or None if failed
        """
        logger.info(f"Creating individual fine-tuning job for {program}")

        try:
            # Collect training data
            dataset = await self._collect_training_data([program])

            if len(dataset) < 100:
                logger.warning(f"Insufficient training data for {program}: {len(dataset)} examples")
                return None

            # Create variant
            variant_id = f"variant-{program}-{uuid.uuid4().hex[:8]}"
            variant = Variant(
                variant_id=variant_id,
                variant_type=VariantType.INDIVIDUAL,
                program_name=program,
                base_model=self.base_model,
                status=VariantStatus.TRAINING,
                training_dataset_size=len(dataset)
            )

            await self.registry.create_variant(variant)

            # Prepare training file
            training_file = await self._prepare_training_file(dataset, program)

            # Create fine-tuning job
            # Note: This would integrate with your existing FineTuningManager
            # For now, return mock job dict
            job = {
                "variant_id": variant_id,
                "program_name": program,
                "programs": [program],
                "variant_type": "individual",
                "training_file": training_file,
                "dataset_size": len(dataset),
                "base_model": self.base_model
            }

            logger.info(f"Created job for {program}: {len(dataset)} examples")
            return job

        except Exception as e:
            logger.error(f"Failed to create job for {program}: {e}", exc_info=True)
            return None

    async def _create_grouped_job(self, programs: List[str]) -> Optional[Dict]:
        """
        Create fine-tuning job for a group of programs.

        Args:
            programs: List of program names

        Returns:
            Job dict or None if failed
        """
        logger.info(f"Creating grouped fine-tuning job for {programs}")

        try:
            # Collect training data from all programs
            dataset = await self._collect_training_data(programs)

            if len(dataset) < 100:
                logger.warning(f"Insufficient training data for group {programs}: {len(dataset)} examples")
                return None

            # Create variant
            variant_id = f"variant-group-{uuid.uuid4().hex[:8]}"
            variant = Variant(
                variant_id=variant_id,
                variant_type=VariantType.GROUPED,
                program_group=programs,
                base_model=self.base_model,
                status=VariantStatus.TRAINING,
                training_dataset_size=len(dataset)
            )

            await self.registry.create_variant(variant)

            # Prepare training file
            training_file = await self._prepare_training_file(dataset, f"group_{programs}")

            job = {
                "variant_id": variant_id,
                "program_name": None,
                "programs": programs,
                "variant_type": "grouped",
                "training_file": training_file,
                "dataset_size": len(dataset),
                "base_model": self.base_model
            }

            logger.info(f"Created job for group {programs}: {len(dataset)} examples")
            return job

        except Exception as e:
            logger.error(f"Failed to create job for group {programs}: {e}", exc_info=True)
            return None

    async def _collect_training_data(self, programs: List[str]) -> List[Dict]:
        """
        Collect training data from execution logs.

        Args:
            programs: List of program names

        Returns:
            List of training examples in OpenAI format
        """
        # This would query your existing execution logs
        # For now, return placeholder
        logger.info(f"Collecting training data for {programs}")

        # Example format:
        # [
        #   {
        #     "messages": [
        #       {"role": "system", "content": "..."},
        #       {"role": "user", "content": "..."},
        #       {"role": "assistant", "content": "..."}
        #     ]
        #   },
        #   ...
        # ]

        # Placeholder: return empty list
        # In production, this would:
        # 1. Query executions table for successful runs
        # 2. Filter by quality (no errors, valid outputs)
        # 3. Convert to OpenAI fine-tuning format
        # 4. Balance dataset across programs
        return []

    async def _prepare_training_file(self, dataset: List[Dict], name: str) -> str:
        """
        Prepare training file in JSONL format.

        Args:
            dataset: List of training examples
            name: Name for the file

        Returns:
            File path
        """
        import tempfile
        import os

        # Create temporary JSONL file
        fd, path = tempfile.mkstemp(suffix='.jsonl', prefix=f'finetune_{name}_')

        with os.fdopen(fd, 'w') as f:
            for example in dataset:
                f.write(json.dumps(example) + '\n')

        logger.info(f"Prepared training file: {path} ({len(dataset)} examples)")
        return path

    async def _monitor_and_deploy_jobs(self, jobs: List[Dict]) -> None:
        """
        Monitor fine-tuning jobs and deploy when complete.

        This runs in background.

        Args:
            jobs: List of job dicts
        """
        logger.info(f"Monitoring {len(jobs)} fine-tuning jobs...")

        for job in jobs:
            try:
                # Wait for job to complete
                # In production, this would poll the fine-tuning API
                # For now, just log
                logger.info(f"Monitoring job {job['variant_id']}...")

                # Placeholder: mark as completed
                await asyncio.sleep(1)

                # Deploy variant
                await self._deploy_variant(job)

            except Exception as e:
                logger.error(f"Failed to monitor/deploy job {job['variant_id']}: {e}", exc_info=True)

    async def _deploy_variant(self, job: Dict) -> None:
        """
        Deploy a variant for A/B testing.

        Args:
            job: Job dict
        """
        variant_id = job["variant_id"]
        programs = job["programs"]

        logger.info(f"Deploying variant {variant_id} for programs {programs}")

        try:
            # Update variant status to testing
            # In production, would also set fine_tuned_model name
            await self.registry.update_variant_status(
                variant_id,
                VariantStatus.TESTING,
                fine_tuned_model=f"ft:{self.base_model}:mock"  # Placeholder
            )

            # Set 10% traffic for A/B testing
            for program in programs:
                await self.router.set_traffic(program, variant_id, 0.10)

            logger.info(f"Deployed {variant_id}: 10% traffic for {programs}")

        except Exception as e:
            logger.error(f"Failed to deploy variant {variant_id}: {e}", exc_info=True)

    async def check_promotions(self) -> List[Dict]:
        """
        Check if any variants are ready for promotion.

        Returns:
            List of promotion decisions
        """
        logger.info("Checking for promotions...")

        promotions = []

        # Get all testing variants
        all_programs = await self.registry.get_all_programs()

        for program in all_programs:
            variants = await self.registry.get_active_variants_for_program(program)

            for variant in variants:
                if variant.status != VariantStatus.TESTING:
                    continue

                # Check promotion criteria
                decision = await self._check_promotion_criteria(program, variant)

                if decision["should_promote"]:
                    logger.info(
                        f"Variant {variant.variant_id} for {program} is ready for promotion: "
                        f"{decision['reason']}"
                    )
                    promotions.append({
                        "program": program,
                        "variant_id": variant.variant_id,
                        "decision": decision
                    })

        return promotions

    async def _check_promotion_criteria(
        self,
        program: str,
        variant: Variant
    ) -> Dict:
        """
        Check if a variant meets promotion criteria.

        Args:
            program: Program name
            variant: Variant to check

        Returns:
            Dict with decision
        """
        # Get metrics
        metrics = await self.registry.get_variant_metrics(
            program,
            variant.variant_id,
            days=7
        )

        if not metrics:
            return {
                "should_promote": False,
                "reason": "No metrics available"
            }

        # Get baseline cost
        state = await self.registry.get_program_state(program)
        baseline_cost = 0.0015  # GPT-4o-mini cost per request

        # Check criteria
        criteria = PromotionCriteria()
        is_met, reason = criteria.is_met(metrics, baseline_cost)

        return {
            "should_promote": is_met,
            "reason": reason,
            "metrics": {
                "total_judgments": metrics.total_judgments,
                "pass_rate": metrics.pass_rate,
                "avg_score": metrics.avg_overall_score,
                "cost_per_request": metrics.cost_per_request,
                "cost_reduction": (baseline_cost - metrics.cost_per_request) / baseline_cost
                if baseline_cost > 0 else 0
            }
        }

    async def promote_variant(
        self,
        program: str,
        variant_id: str
    ) -> bool:
        """
        Promote a variant using gradual rollout.

        Args:
            program: Program name
            variant_id: Variant ID

        Returns:
            True if promoted successfully
        """
        logger.info(f"Promoting variant {variant_id} for program {program}")

        rollout = GradualRollout(self.router, self.registry)

        success = await rollout.promote_variant(
            program_name=program,
            variant_id=variant_id,
            stages=[0.50, 1.00],  # 50% then 100%
            wait_seconds=10  # For testing, use 10s instead of 24h
        )

        if success:
            logger.info(f"Successfully promoted {variant_id} for {program}")
        else:
            logger.warning(f"Failed to promote {variant_id} for {program}")

        return success
