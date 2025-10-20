"""Shadow execution for running teacher + student models in parallel."""

import asyncio
import uuid
from datetime import datetime
from typing import Any, Dict, Optional
import logging

from .models import QualityJudgment, JudgeVerdict

logger = logging.getLogger(__name__)


class ShadowExecutor:
    """
    Execute teacher and student models in parallel for A/B testing.

    Key features:
    - Runs both models in parallel (no blocking)
    - Returns student response to user immediately
    - Enqueues comparison for async judging
    - Zero user latency from judging process
    """

    def __init__(self, judge_queue):
        """
        Initialize shadow executor.

        Args:
            judge_queue: AsyncQueue for judging tasks
        """
        self.judge_queue = judge_queue

    async def execute_with_shadow(
        self,
        program_name: str,
        variant_id: str,
        teacher_executor,  # Callable that executes teacher model
        student_executor,  # Callable that executes student model
        inputs: Dict[str, Any],
        execution_id: Optional[str] = None
    ) -> tuple[Dict[str, Any], str]:
        """
        Execute both teacher and student models in parallel.

        Args:
            program_name: Name of the program
            variant_id: Student variant ID
            teacher_executor: Async function to execute teacher model
            student_executor: Async function to execute student model
            inputs: Input dictionary for the program
            execution_id: Optional execution ID (generated if not provided)

        Returns:
            (student_result, execution_id)
        """
        if not execution_id:
            execution_id = str(uuid.uuid4())

        logger.info(f"Shadow execution for {program_name} (variant={variant_id}, exec={execution_id})")

        try:
            # Execute both models in parallel
            teacher_result, student_result = await asyncio.gather(
                teacher_executor(inputs),
                student_executor(inputs),
                return_exceptions=True
            )

            # Handle exceptions
            if isinstance(teacher_result, Exception):
                logger.error(f"Teacher execution failed: {teacher_result}")
                teacher_result = {"error": str(teacher_result)}

            if isinstance(student_result, Exception):
                logger.error(f"Student execution failed: {student_result}")
                student_result = {"error": str(student_result)}

            # Enqueue for async judging (don't await)
            asyncio.create_task(
                self._enqueue_for_judging(
                    execution_id=execution_id,
                    program_name=program_name,
                    variant_id=variant_id,
                    teacher_result=teacher_result,
                    student_result=student_result,
                    inputs=inputs
                )
            )

            # Return student result immediately
            return student_result, execution_id

        except Exception as e:
            logger.error(f"Shadow execution failed: {e}", exc_info=True)
            # On error, return empty result and execution ID
            return {"error": str(e)}, execution_id

    async def _enqueue_for_judging(
        self,
        execution_id: str,
        program_name: str,
        variant_id: str,
        teacher_result: Dict[str, Any],
        student_result: Dict[str, Any],
        inputs: Dict[str, Any]
    ) -> None:
        """
        Enqueue comparison for async judging.

        This is called as a background task and doesn't block user response.
        """
        try:
            comparison = {
                "execution_id": execution_id,
                "program_name": program_name,
                "variant_id": variant_id,
                "teacher_result": teacher_result,
                "student_result": student_result,
                "inputs": inputs,
                "enqueued_at": datetime.utcnow().isoformat()
            }

            await self.judge_queue.put(comparison)
            logger.debug(f"Enqueued for judging: {execution_id}")

        except Exception as e:
            logger.error(f"Failed to enqueue for judging: {e}", exc_info=True)


class AdaptiveJudgingStrategy:
    """
    Adaptive sampling strategy for LLM judging to reduce costs.

    Phases:
    1. Early (0-100 samples): Judge 100% (need confidence)
    2. Building confidence (100-1K): Judge 50%
    3. Quality drop detected: Judge 100%
    4. High confidence (95%+ pass): Judge 10%
    5. Default: Judge 20%
    """

    def __init__(self, registry):
        """
        Initialize strategy.

        Args:
            registry: ProgramRegistry instance
        """
        self.registry = registry

    async def should_judge(
        self,
        program_name: str,
        variant_id: str,
        execution_id: str
    ) -> bool:
        """
        Decide if this execution should be judged.

        Args:
            program_name: Program name
            variant_id: Variant ID
            execution_id: Execution ID

        Returns:
            True if should judge, False otherwise
        """
        # Get current metrics
        metrics = await self.registry.get_variant_metrics(program_name, variant_id, days=7)

        if not metrics:
            # No metrics yet, judge everything
            return True

        total_judgments = metrics.total_judgments

        # Phase 1: Early (0-100 samples) → Judge 100%
        if total_judgments < 100:
            return True

        # Phase 2: Building confidence (100-1K) → Judge 50%
        if total_judgments < 1000:
            return hash(execution_id) % 2 == 0

        # Phase 3: Quality drop detected → Judge 100%
        if metrics.pass_rate < 0.90:
            logger.warning(f"Quality drop detected for {variant_id}: {metrics.pass_rate:.1%}")
            return True

        # Phase 4: High confidence (95%+ pass) → Judge 10%
        if metrics.pass_rate >= 0.95:
            return hash(execution_id) % 10 == 0

        # Default: 20% sampling
        return hash(execution_id) % 5 == 0


class LLMJudge:
    """
    LLM-based judge that evaluates student responses against teacher responses.

    Uses the teacher model (GPT-4o-mini) to judge student quality.
    """

    def __init__(self, judge_model: str = "gpt-4o-mini"):
        """
        Initialize LLM judge.

        Args:
            judge_model: Model to use for judging (typically same as teacher)
        """
        self.judge_model = judge_model

    async def evaluate(
        self,
        program_name: str,
        variant_id: str,
        execution_id: str,
        teacher_result: Dict[str, Any],
        student_result: Dict[str, Any],
        inputs: Dict[str, Any]
    ) -> QualityJudgment:
        """
        Evaluate student response against teacher response.

        Args:
            program_name: Program name
            variant_id: Student variant ID
            execution_id: Execution ID
            teacher_result: Teacher model output
            student_result: Student model output
            inputs: Original inputs

        Returns:
            QualityJudgment with scores and verdict
        """
        import json
        import time

        # Build evaluation prompt
        eval_prompt = self._build_evaluation_prompt(
            inputs=inputs,
            teacher_result=teacher_result,
            student_result=student_result
        )

        # Call judge model
        start_time = time.time()

        try:
            # Import here to avoid circular dependency
            from ..LLMProgram import LLMProgram

            # Create a simple judge program
            judge_program = LLMProgram(
                name="llm_judge",
                model=self.judge_model,
                temperature=0.1,  # Low temperature for consistency
                max_tokens=500,
                input_schema={},
                output_schema={},
                system_prompt="You are an expert evaluator comparing AI model responses.",
                user_prompt=eval_prompt,
                disable_logging=True  # Don't log judge calls to avoid recursion
            )

            # Execute judge
            judge_response = await judge_program.execute({})

            # Parse response
            evaluation = self._parse_evaluation(judge_response["output"])

            latency_ms = (time.time() - start_time) * 1000

            # Estimate cost (GPT-4o-mini: $0.15/1M input, $0.60/1M output)
            # Rough estimate: ~500 input tokens + ~200 output tokens
            judge_cost = (500 * 0.00000015) + (200 * 0.0000006)  # ~$0.00019

            # Create judgment
            judgment = QualityJudgment(
                id=str(uuid.uuid4()),
                execution_id=execution_id,
                program_name=program_name,
                variant_id=variant_id,
                teacher_response=json.dumps(teacher_result),
                student_response=json.dumps(student_result),
                correctness_score=evaluation["correctness_score"],
                completeness_score=evaluation["completeness_score"],
                format_score=evaluation["format_score"],
                overall_score=evaluation["overall_score"],
                verdict=JudgeVerdict.PASS if evaluation["verdict"] == "PASS" else JudgeVerdict.FAIL,
                reasoning=evaluation["reasoning"],
                judge_model=self.judge_model,
                judge_cost=judge_cost,
                judge_latency_ms=latency_ms
            )

            return judgment

        except Exception as e:
            logger.error(f"Judge evaluation failed: {e}", exc_info=True)

            # Return a failed judgment
            latency_ms = (time.time() - start_time) * 1000

            return QualityJudgment(
                id=str(uuid.uuid4()),
                execution_id=execution_id,
                program_name=program_name,
                variant_id=variant_id,
                teacher_response=json.dumps(teacher_result),
                student_response=json.dumps(student_result),
                correctness_score=0.0,
                completeness_score=0.0,
                format_score=0.0,
                overall_score=0.0,
                verdict=JudgeVerdict.FAIL,
                reasoning=f"Judge evaluation error: {str(e)}",
                judge_model=self.judge_model,
                judge_cost=0.0,
                judge_latency_ms=latency_ms
            )

    def _build_evaluation_prompt(
        self,
        inputs: Dict[str, Any],
        teacher_result: Dict[str, Any],
        student_result: Dict[str, Any]
    ) -> str:
        """Build structured evaluation prompt for judge."""
        import json

        return f"""Compare these two AI model responses for the same task.

TASK INPUTS:
{json.dumps(inputs, indent=2)}

TEACHER RESPONSE (Reference):
{json.dumps(teacher_result, indent=2)}

STUDENT RESPONSE (Candidate):
{json.dumps(student_result, indent=2)}

Evaluate the STUDENT response against the TEACHER response on these criteria:

1. **Correctness** (0-100): Is the student response factually correct and semantically equivalent?
   - 100: Perfect match or equivalent meaning
   - 80-99: Mostly correct with minor differences
   - 50-79: Partially correct
   - 0-49: Incorrect or missing key information

2. **Completeness** (0-100): Does the student response cover all aspects of the teacher response?
   - 100: All aspects covered
   - 80-99: Most aspects covered
   - 50-79: Some aspects missing
   - 0-49: Major gaps

3. **Format** (0-100): Does the student response follow the expected format/schema?
   - 100: Perfect format match
   - 80-99: Minor format differences
   - 50-79: Some format issues
   - 0-49: Major format problems or invalid output

Return your evaluation as JSON:
{{
  "correctness_score": <0-100>,
  "completeness_score": <0-100>,
  "format_score": <0-100>,
  "overall_score": <0-100>,
  "verdict": "PASS|FAIL",
  "reasoning": "<brief explanation>"
}}

**Important**:
- Be objective and fair
- PASS only if overall_score >= 90
- Consider semantic equivalence, not just exact matches
- Focus on whether the student response would satisfy the user's intent
"""

    def _parse_evaluation(self, judge_output: str) -> Dict[str, Any]:
        """Parse judge output into structured evaluation."""
        import json
        import re

        try:
            # Try to extract JSON from output
            # Look for JSON object pattern
            match = re.search(r'\{[^}]+\}', judge_output, re.DOTALL)
            if match:
                evaluation = json.loads(match.group(0))
            else:
                evaluation = json.loads(judge_output)

            # Validate required fields
            required = ["correctness_score", "completeness_score", "format_score",
                       "overall_score", "verdict", "reasoning"]
            for field in required:
                if field not in evaluation:
                    raise ValueError(f"Missing required field: {field}")

            # Normalize scores to 0-1 range
            evaluation["correctness_score"] = min(100, max(0, evaluation["correctness_score"])) / 100
            evaluation["completeness_score"] = min(100, max(0, evaluation["completeness_score"])) / 100
            evaluation["format_score"] = min(100, max(0, evaluation["format_score"])) / 100
            evaluation["overall_score"] = min(100, max(0, evaluation["overall_score"])) / 100

            return evaluation

        except Exception as e:
            logger.error(f"Failed to parse judge output: {e}")
            # Return fail-safe evaluation
            return {
                "correctness_score": 0.0,
                "completeness_score": 0.0,
                "format_score": 0.0,
                "overall_score": 0.0,
                "verdict": "FAIL",
                "reasoning": f"Failed to parse judge output: {str(e)}"
            }


class JudgeWorker:
    """
    Background worker that processes judge queue.

    Consumes comparisons from queue and runs LLM judge evaluations.
    """

    def __init__(self, judge_queue, registry, judge: LLMJudge, strategy: AdaptiveJudgingStrategy):
        """
        Initialize judge worker.

        Args:
            judge_queue: AsyncQueue with comparisons to judge
            registry: ProgramRegistry for saving judgments
            judge: LLMJudge instance
            strategy: AdaptiveJudgingStrategy instance
        """
        self.judge_queue = judge_queue
        self.registry = registry
        self.judge = judge
        self.strategy = strategy
        self._running = False

    async def start(self) -> None:
        """Start the worker loop."""
        self._running = True
        logger.info("Judge worker started")

        while self._running:
            try:
                # Get comparison from queue (timeout to allow graceful shutdown)
                try:
                    comparison = await asyncio.wait_for(
                        self.judge_queue.get(),
                        timeout=1.0
                    )
                except asyncio.TimeoutError:
                    continue

                # Check if we should judge this execution
                should_judge = await self.strategy.should_judge(
                    program_name=comparison["program_name"],
                    variant_id=comparison["variant_id"],
                    execution_id=comparison["execution_id"]
                )

                if not should_judge:
                    logger.debug(f"Skipping judgment for {comparison['execution_id']} (sampling)")
                    continue

                # Run judge evaluation
                judgment = await self.judge.evaluate(
                    program_name=comparison["program_name"],
                    variant_id=comparison["variant_id"],
                    execution_id=comparison["execution_id"],
                    teacher_result=comparison["teacher_result"],
                    student_result=comparison["student_result"],
                    inputs=comparison["inputs"]
                )

                # Save judgment
                await self.registry.save_judgment(judgment)

                logger.info(
                    f"Judged {comparison['execution_id']}: "
                    f"{judgment.verdict.value} (score={judgment.overall_score:.2f})"
                )

            except Exception as e:
                logger.error(f"Judge worker error: {e}", exc_info=True)
                await asyncio.sleep(1)  # Brief pause on error

    def stop(self) -> None:
        """Stop the worker loop."""
        self._running = False
        logger.info("Judge worker stopped")
