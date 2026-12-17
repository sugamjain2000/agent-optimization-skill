.PHONY: help sync test check ci dev showcase clean

help:
	@echo "Available commands:"
	@echo "  make sync      - Install all project dependencies"
	@echo "  make test      - Run unit and state reducer test suite"
	@echo "  make check     - Run TypeScript typecheck"
	@echo "  make ci        - Execute check + test pipeline (source-only: no dist, ever)"
	@echo "  make dev       - Launch the interactive headless template UI (Vite dev server)"
	@echo "  make showcase  - Launch the Card & Component Palette showcase"
	@echo "  make clean     - Remove build artifacts and node_modules"

sync:
	npm install

test:
	npm run test

check:
	npm run check

ci: check test

dev:
	npm run template:dev

showcase:
	npm run template:dev

clean:
	rm -rf dist node_modules
