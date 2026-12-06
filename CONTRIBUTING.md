# Contributing to Content-Gen Bot

## Development Setup

```bash
# Clone and set up
git clone <repo-url>
cd content_gen_bot
cp .env.example .env

# Install dependencies
pip install -r requirements.txt

# Install pre-commit hooks
pip install pre-commit
pre-commit install
```

## Code Style

- Python 3.10+
- **Formatter**: Black (line length 100)
- **Linter**: Ruff (E, W, F, I, B, C4, UP rules)
- **Type checker**: MyPy (optional, `--ignore-missing-imports`)
- Run `make lint` before committing

## Project Structure

```
content_gen_bot/
├── main.py              # Entry point, bootstrap
├── config.py            # Configuration (dataclass from .env)
├── generator/           # LLM providers package
│   ├── base.py          # BaseProvider, call_with_fallback
│   ├── types.py         # Format enum, GeneratedPost
│   └── service.py       # ContentGenerator orchestrator
├── scheduler.py         # APScheduler wrapper
├── publisher.py         # Telegram + cross-posting
├── storage.py           # PostgreSQL (asyncpg)
├── handlers/            # Telegram bot handlers
│   ├── admin.py         # Admin UI
│   ├── keyboards.py     # Inline keyboards + CallbackData
│   └── helpers.py       # FSM, sessions, guards
├── prompts/             # LLM prompt templates (*.md)
├── tests/               # Test suite
│   ├── test_unit.py     # Pure function tests
│   ├── test_integration.py  # Integration tests
│   └── test_storage.py  # Database tests (need PG)
├── alembic/             # Database migrations
├── Dockerfile
├── docker-compose.yml
├── Makefile
└── pyproject.toml       # Tool configs
```

## Pull Request Checklist

- [ ] Tests pass: `make test`
- [ ] Linter passes: `make lint`
- [ ] Formatter applied: `make format`
- [ ] New features have tests
- [ ] Documentation updated if needed
- [ ] No new dependencies without discussion

## Running Tests

```bash
# All tests (except storage)
make test

# With coverage
pytest tests/ --cov=. --cov-report=term-missing

# Storage tests (need PostgreSQL)
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/test_db pytest tests/test_storage.py -v
```

## Adding a New LLM Provider

1. Create `generator/your_provider.py`:
```python
from generator.base import BaseProvider

class YourProvider(BaseProvider):
    @property
    def name(self) -> str:
        return "your_name"
```

2. Register in `generator/__init__.py`
3. Add API key to `config.py`
4. Add initialization in `generator/service.py:ContentGenerator.__init__`

## Database Migrations

```bash
# Create new migration
alembic revision --autogenerate -m "description"

# Apply migrations
alembic upgrade head
```

## Commit Conventions

- `feat:` new feature
- `fix:` bug fix
- `refactor:` code restructuring
- `docs:` documentation
- `test:` test changes
- `chore:` tooling, dependencies
