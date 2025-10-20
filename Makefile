.PHONY: help install test lint format clean

help:
	@echo "LMDistill Development Commands"
	@echo ""
	@echo "  install    Install dependencies with poetry"
	@echo "  test       Run tests with pytest"
	@echo "  lint       Run linting with ruff"
	@echo "  format     Format code with black"
	@echo "  type-check Run type checking with mypy"
	@echo "  clean      Clean build artifacts"
	@echo "  build      Build package"
	@echo ""

install:
	poetry install

test:
	poetry run pytest --cov=lmdistill --cov-report=html --cov-report=term

test-fast:
	poetry run pytest -x

lint:
	poetry run ruff check lmdistill tests

format:
	poetry run black lmdistill tests
	poetry run ruff check --fix lmdistill tests

type-check:
	poetry run mypy lmdistill

quality: lint type-check

ci: quality test

clean:
	rm -rf build/
	rm -rf dist/
	rm -rf *.egg-info
	rm -rf .pytest_cache/
	rm -rf htmlcov/
	rm -rf .coverage
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete

build:
	poetry build
