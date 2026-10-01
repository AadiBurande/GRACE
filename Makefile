.PHONY: help install dev infra-up infra-down backend frontend test test-unit test-integration test-frontend verify ingest build-index build-graph graph-leadership check-corpus query evaluate evaluate-api clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

# --- Setup ---
install: ## Install backend dependencies
	cd backend && pip install -e ".[dev]"

dev: infra-up backend ## Start infrastructure + backend

# --- Infrastructure ---
infra-up: ## Start Neo4j via Docker
	docker compose up -d

infra-down: ## Stop Neo4j
	docker compose down

# --- Backend ---
backend: ## Run FastAPI dev server
	cd backend && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# --- Frontend (Phase 7) ---
frontend: ## Run React dev server
	cd frontend && npm run dev

# --- Testing ---
test: ## Run all tests (backend + frontend)
	cd backend && pytest tests/ -v
	cd frontend && npm test

test-unit: ## Run unit tests only
	cd backend && pytest tests/unit/ -v

test-integration: ## Run integration tests only
	cd backend && pytest tests/integration/ -v

test-frontend: ## Run frontend (Vitest) tests
	cd frontend && npm test

# --- Verification ---
verify: ## Run Phase 1 infrastructure verification
	cd backend && python ../scripts/verify_infrastructure.py

# --- Data Pipeline ---
ingest: ## Run document ingestion pipeline
	cd backend && python ../scripts/ingest_documents.py

build-index: ## Build vector index
	cd backend && python ../scripts/build_vector_index.py

build-graph: ## Build knowledge graph
	cd backend && python ../scripts/build_graph.py

graph-leadership: ## Build the time-versioned leadership graph (CEO / executives / directors)
	cd backend && poetry run python ../scripts/build_leadership_graph.py

check-corpus: ## Check every filing belongs to the company it is filed under
	python scripts/check_corpus.py

# --- Query ---
query: ## Run a test query
	cd backend && python ../scripts/run_query.py

# --- Evaluation ---
evaluate: ## Run full evaluation suite
	cd backend && python ../scripts/run_evaluation.py

evaluate-api: ## Run golden + demo questions through the running backend's API
	cd backend && python ../scripts/run_api_eval.py

# --- Cleanup ---
clean: ## Remove generated data and caches
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	rm -rf backend/.coverage backend/htmlcov
