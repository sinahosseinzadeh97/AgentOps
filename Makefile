.PHONY: up down api worker web api-types test e2e browser spikes

up: ## start Postgres and apply migrations
	docker compose up -d --wait db
	uv run aes db upgrade

down: ## stop Postgres (data is kept in the aes-db volume)
	docker compose down

api: ## control plane on http://127.0.0.1:8000
	uv run aes api

worker: ## the only process that talks to Docker
	uv run aes worker

web: ## results page on http://127.0.0.1:5173 (needs `make api`)
	cd web && npm run dev

api-types: ## regenerate the web app's types from the API's OpenAPI document
	uv run python -c "import json; from agenteval.api import app; print(json.dumps(app.openapi(), indent=1, sort_keys=True))" > web/openapi.json
	cd web && npx -y -p typescript@5 -p openapi-typescript@7 openapi-typescript openapi.json -o src/api-types.ts

test: ## unit and integration tests (needs `make up`)
	uv run pytest -m "not docker"

e2e: ## real Harbor trials in Docker
	uv run pytest -m docker

browser: ## the critical flows in Chromium, against the real API with stand-in results (needs `make up`)
	cd web && npm run browser

spikes: ## M0 isolation, cancellation and tamper checks
	bash spikes/run_all.sh
