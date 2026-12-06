.PHONY: run dev test test-unit test-integration lint types format check migrate migrate-new migrate-down docker-up docker-down docker-build clean

# ── Database ─────────────────────────────────────────────────────────── #
migrate:
	alembic upgrade head

migrate-new:
	alembic revision --autogenerate -m "$(msg)"

migrate-down:
	alembic downgrade -1

# ── Development ──────────────────────────────────────────────────────── #
run:
	python3 main.py

dev:
	python3 -m pytest tests/integration/test_generator.py tests/integration/test_scheduler.py tests/integration/test_publisher.py tests/integration/test_channels.py -v

test:
	python3 -m pytest tests/ -v --tb=short

test-unit:
	python3 -m pytest tests/unit -q

test-integration:
	python3 -m pytest tests/integration -v --tb=short

lint:
	python3 -m ruff check . --fix

types:
	python3 -m mypy . --ignore-missing-imports

format:
	python3 -m ruff format .

check:
	python3 -m ruff check .
	python3 -m ruff format --check .
	python3 -m pytest tests/unit -q

# ── Docker ───────────────────────────────────────────────────────────── #
docker-up:
	docker-compose up -d

docker-down:
	docker-compose down

docker-build:
	docker build -t content-gen-bot .

# ── Cleanup ──────────────────────────────────────────────────────────── #
clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name '*.pyc' -delete 2>/dev/null || true
	rm -rf .pytest_cache .mypy_cache
