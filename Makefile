.DEFAULT_GOAL := help

# fnm-pinned Node locally (.node-version); CI runners get the same version from
# actions/setup-node and have no fnm.
ifneq ($(shell command -v fnm 2>/dev/null),)
WITH_NODE := fnm exec --using $$(cat .node-version)
endif
NODE := $(WITH_NODE) node
NPM := $(WITH_NODE) npm --prefix frontend
KIT_NPM := $(WITH_NODE) npm --prefix middleware/client

BUILD_DIR ?= demo-build/03-build
LIVE_COMPANION_BUILD ?= demo-build/03-build/live-companion
REPLAY_LIBRARY ?= $(BUILD_DIR)/companion-replay/replay-library.json
REPLAY_PORT ?= 8182
J ?= 4

# Checks run in lanes, one per package. check and ci read the diff against
# BASE_REF (default origin/main) through repo-tooling/checks/lanes.sh and run
# only the lanes it touches. LANES=all runs every lane; LANES="kit frontend"
# runs those by hand.
ALL_LANES := repo gateway replay kit frontend distribution
ifneq ($(filter check ci,$(MAKECMDGOALS)),)
ifeq ($(origin LANES),undefined)
LANES := $(shell bash repo-tooling/checks/lanes.sh)
endif
endif
ifeq ($(strip $(LANES)),all)
override LANES := $(ALL_LANES)
endif

.PHONY: help sync dev offline replay check ci provision deploy configure-local headless headless-offline \
	_repo _gateway _replay _kit _frontend _distribution

help: ## Show this help
	@awk 'BEGIN{FS=":.*## "} \
	     /^##@ /{printf "\n\033[1m%s\033[0m\n",substr($$0,5)} \
	     /^[a-zA-Z0-9_-]+:.*## /{printf "  \033[36m%-16s\033[0m %s\n",$$1,$$2}' $(MAKEFILE_LIST)
	@echo ""

##@ Run

sync: ## Install locked dependencies: gateway, Replay, frontend, Kit
	cd middleware/gateway && uv sync --locked
	cd middleware/replay && uv sync --locked
	$(NPM) ci
	$(KIT_NPM) ci

dev: ## Gateway and console on 127.0.0.1 against Agent Assist (CONSOLE_CONFIG, BUILD_DIR)
	MODE=live BUILD_DIR="$(BUILD_DIR)" $(WITH_NODE) bash repo-tooling/dev.sh

offline: ## Gateway with Agent Assist unplugged, and the console, on 127.0.0.1 (BUILD_DIR)
	MODE=offline BUILD_DIR="$(BUILD_DIR)" $(WITH_NODE) bash repo-tooling/dev.sh

replay: ## Build and serve the Replay demos on 127.0.0.1:8182 (BUILD_DIR, REPLAY_LIBRARY)
	CONSOLE_BUILD_DIR="$(BUILD_DIR)" $(NPM) run build:replay
	uv run --project middleware/replay companion-replay --library "$(REPLAY_LIBRARY)" --contract-root middleware/gateway/src --catalog middleware/replay/recording-shapes/catalog.json --static-dir frontend/dist-replay --host 127.0.0.1 --port "$(REPLAY_PORT)"

##@ Check

check: ## Lint, types and tests for the lanes the diff touches (LANES=all|gateway|kit|...)
ifeq ($(strip $(LANES)),)
	@echo "check: nothing to test for these changes"
else
	@echo "check: $(LANES)"
	$(MAKE) -j$(J) $(addprefix _,$(LANES))
endif

ci: ## Locked install, check, and the production build for the lanes the diff touches
ifeq ($(strip $(LANES)),)
	@echo "ci: nothing to test for these changes"
else
	$(if $(filter repo gateway kit frontend distribution,$(LANES)),cd middleware/gateway && uv sync --locked,@true)
	$(if $(filter replay,$(LANES)),cd middleware/replay && uv sync --locked,@true)
	$(if $(filter frontend distribution,$(LANES)),$(NPM) ci,@true)
	$(if $(filter kit frontend,$(LANES)),$(KIT_NPM) ci,@true)
	$(MAKE) check LANES="$(LANES)"
	$(if $(filter frontend,$(LANES)),CONSOLE_BUILD_DIR="$(BUILD_DIR)" $(NPM) run build,@true)
endif

# Repository, provenance and tracked-file safety.
_repo:
	@bash repo-tooling/checks/check-repository.sh

# Gateway lint, types and tests.
_gateway:
	cd middleware/gateway && uv run --frozen ruff check .
	cd middleware/gateway && uv run --frozen mypy src
	cd middleware/gateway && uv run --frozen pytest -q


_replay:
	uv run --frozen --project middleware/replay ruff check middleware/replay
	uv run --frozen --project middleware/replay mypy middleware/replay/src
	uv run --frozen --project middleware/replay pytest -q middleware/replay/tests

_kit:
	$(KIT_NPM) run check
	$(KIT_NPM) run test

_frontend:
	$(NPM) run lint
	$(NPM) run typecheck
	$(NPM) run test
	$(NPM) run knip

# The consumer export tool's tests.
_distribution:
	uv run --frozen --project middleware/gateway python -m pytest repo-tooling/distribution/tests -q
	uv run --frozen --project middleware/gateway python repo-tooling/distribution/companion-kit.py check $(if $(KIT_SOURCE),--source "$(KIT_SOURCE)")

##@ Deploy

configure-local: ## Create gitignored console.config.local.toml and .env.local (ARGS)
	uv run --project middleware/gateway python repo-tooling/deployment/configure_local.py $(ARGS)

provision: ## Provision Firestore, secrets, Artifact Registry, and runtime SA in GCP_PROJECT (ARGS)
	bash repo-tooling/deployment/provision.sh $(ARGS)

deploy: ## Build, smoke-check, and deploy to Cloud Run behind IAP or AA_DEMO_TENANT (ARGS)
	bash repo-tooling/deployment/deploy.sh $(ARGS)

##@ On demand (never gates)

headless: ## Drive a scenario through a running gateway's API and report what Companion sent (ORIGIN, SCENARIO, ARGS)
	uv run --project middleware/gateway python -m companion_gateway.acceptance.headless $(if $(ORIGIN),--origin "$(ORIGIN)") $(if $(SCENARIO),--scenario "$(SCENARIO)") $(ARGS)

headless-offline: ## Run the example scenario twice against the gateway with Agent Assist unplugged
	@bash repo-tooling/headless-offline.sh
