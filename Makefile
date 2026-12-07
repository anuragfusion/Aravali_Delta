COMPOSE = docker compose -f ops/compose.yml --env-file .env
RUN = uv run

.PHONY: dev down test test-golden probe lint migrate seed isolation infra ollama-pull storage

.env:
	cp ops/dev.env .env

dev: .env
	$(COMPOSE) up -d --build --wait

down:
	$(COMPOSE) down

# Postgres and both Redis instances only: what the tests need.
infra: .env
	$(COMPOSE) up -d --wait postgres redis-queue redis-cache

ollama-pull: .env
	$(COMPOSE) exec ollama ollama pull $${OLLAMA_EMBED_MODEL:-bge-m3}

lint:
	$(RUN) ruff check .
	$(RUN) ruff format --check .
	$(RUN) mypy
	$(RUN) lint-imports
	$(RUN) python -m ops.checks.size
	$(RUN) python -m ops.checks.never_deleted

# The dev object store (MinIO) and its bucket. Opt-in: nothing in `make test` needs it running.
storage:
	docker compose -f ops/compose.yml --env-file .env --profile storage up -d minio
	$(RUN) python -m ops.ensure_bucket

test: infra
	$(RUN) pytest tests/unit tests/integration tests/isolation \
		--junitxml=.test-results/junit.xml --tb=long --cov --cov-report=
	$(RUN) coverage report --include='core/*' --fail-under=90
	$(RUN) coverage report --include='api/*,worker/*' --fail-under=70

isolation: infra
	$(RUN) pytest tests/isolation -m isolation

# No golden fixtures or probe set exist before Phase C / E; pytest exits 5 on "no tests".
test-golden:
	$(RUN) pytest tests/golden -m golden || [ $$? -eq 5 ]

probe:
	$(RUN) pytest tests/probe -m probe || [ $$? -eq 5 ]
	@if [ -n "$$HOLDOUT_PATH" ]; then $(RUN) python -m tests.probe.run_holdout; \
	else echo "HOLDOUT_PATH not set: held-back set skipped"; fi

migrate: infra
	$(RUN) alembic upgrade head

seed: migrate
	$(RUN) python -m seeds.run
