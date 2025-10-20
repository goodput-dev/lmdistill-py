# Contributing to LMDistill

Thank you for your interest in contributing to LMDistill! This document provides guidelines and instructions for contributing.

## Development Setup

1. **Clone the repository**
   ```bash
   git clone https://github.com/yourusername/lmdistill.git
   cd lmdistill
   ```

2. **Install dependencies with Poetry**
   ```bash
   poetry install
   ```

3. **Activate virtual environment**
   ```bash
   poetry shell
   ```

## Development Workflow

### Running Tests

```bash
# Run all tests
poetry run pytest

# Run with coverage
poetry run pytest --cov=lmdistill --cov-report=html

# Run specific test file
poetry run pytest tests/test_registry.py

# Run specific test
poetry run pytest tests/test_registry.py::test_create_program
```

### Code Quality

```bash
# Format code with Black
poetry run black lmdistill tests

# Lint with Ruff
poetry run ruff check lmdistill tests

# Type check with mypy
poetry run mypy lmdistill

# Run all quality checks
poetry run black lmdistill tests && poetry run ruff check lmdistill tests && poetry run mypy lmdistill
```

### Running Examples

```bash
# Run the main distillation example
poetry run python examples/distillation_example.py
```

## Code Style

- **Line length**: 100 characters
- **Style**: Black formatting
- **Type hints**: Required for all public functions
- **Docstrings**: Required for all public classes and functions (Google style)

Example:
```python
async def create_variant(self, variant: Variant) -> None:
    """Create a new model variant.

    Args:
        variant: The variant to create

    Raises:
        ValueError: If variant already exists
    """
    pass
```

## Testing Guidelines

- Write tests for all new features
- Maintain >80% code coverage
- Use pytest fixtures for common setup
- Use async tests for async code

Example:
```python
import pytest

@pytest.mark.asyncio
async def test_create_program(registry):
    """Test creating a program state."""
    program = ProgramState(
        program_name="test",
        baseline_model="gpt-4o-mini",
        daily_requests=1000,
    )

    await registry.create_or_update_program_state(program)
    result = await registry.get_program_state("test")

    assert result is not None
    assert result.program_name == "test"
```

## Submitting Changes

1. **Create a feature branch**
   ```bash
   git checkout -b feature/my-new-feature
   ```

2. **Make your changes**
   - Write code
   - Add tests
   - Update documentation

3. **Run quality checks**
   ```bash
   poetry run black lmdistill tests
   poetry run ruff check lmdistill tests
   poetry run mypy lmdistill
   poetry run pytest
   ```

4. **Commit your changes**
   ```bash
   git add .
   git commit -m "Add feature: description of feature"
   ```

5. **Push and create PR**
   ```bash
   git push origin feature/my-new-feature
   # Then create a Pull Request on GitHub
   ```

## Pull Request Guidelines

- **Title**: Clear, descriptive title
- **Description**: Explain what changes were made and why
- **Tests**: Include tests for new functionality
- **Documentation**: Update docs if needed
- **Changelog**: Add entry to CHANGELOG.md (if exists)

## Issue Guidelines

When creating an issue:

- **Bug reports**: Include steps to reproduce, expected behavior, actual behavior
- **Feature requests**: Explain the use case and why it would be valuable
- **Questions**: Check documentation first, then ask in Discussions

## Code of Conduct

- Be respectful and inclusive
- Provide constructive feedback
- Focus on the code, not the person
- Help others learn and grow

## License

By contributing, you agree that your contributions will be licensed under the MIT License.

## Questions?

- **Documentation**: Check [docs/](docs/)
- **Discussions**: [GitHub Discussions](https://github.com/yourusername/lmdistill/discussions)
- **Issues**: [GitHub Issues](https://github.com/yourusername/lmdistill/issues)

Thank you for contributing to LMDistill! 🚀
