# Contributing

Thanks for contributing to Nara Clipper.

## Development Setup

1. Create a Python 3.11 virtual environment.
2. Install dependencies from `requirements.txt`.
3. Copy `.env.example` to `.env` and fill required values.
4. Start app with `start.bat` or `python app_full.py`.

## Pull Request Guidelines

- Keep changes scoped and minimal.
- Avoid unrelated refactors in the same PR.
- Update docs when behavior changes.
- Do not commit secrets, runtime outputs, or local state.

## Code Style

- Follow existing project patterns.
- Prefer clear naming over excessive comments.
- Keep modules cohesive and avoid large monolithic changes.

## Validation Before PR

- Verify app starts and key flow still works.
- Run tests if available.
- Ensure no sensitive files are staged.
