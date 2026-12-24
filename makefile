.PHONY: help install lint format typecheck quality test test-offline coverage precommit docs build clean

SRC=src tests

help:
	@echo "\033[1;36mMakefile targets:\033[0m"
	@echo "  \033[1;32minstall\033[0m      : Install the package with all extras and dev tools."
	@echo "  \033[1;32mlint\033[0m         : Check code with ruff."
	@echo "  \033[1;32mformat\033[0m       : Format code with ruff."
	@echo "  \033[1;32mtypecheck\033[0m    : Type check code with ty."
	@echo "  \033[1;32mquality\033[0m      : Run lint, format, and typecheck."
	@echo "  \033[1;32mtest\033[0m         : Run all the tests, including the ones that use the network."
	@echo "  \033[1;32mtest-offline\033[0m : Run the tests that do not use the network."
	@echo "  \033[1;32mcoverage\033[0m     : Run the tests with a coverage report."
	@echo "  \033[1;32mprecommit\033[0m    : Run pre-commit hooks on all files."
	@echo "  \033[1;32mdocs\033[0m         : Build the documentation."
	@echo "  \033[1;32mbuild\033[0m        : Build the sdist and wheel."
	@echo "  \033[1;32mclean\033[0m        : Remove temporary files."

install:
	uv sync --all-extras

lint:
	uv run ruff check --fix $(SRC)

format:
	uv run ruff format $(SRC)

typecheck:
	uv run ty check $(SRC)

quality: lint format typecheck

test:
	uv run pytest -n auto

test-offline:
	uv run pytest -n auto -m "not network"

coverage:
	uv run pytest -n auto --cov --cov-report=term-missing

precommit:
	uv run prek run --all-files

docs:
	uv run --group docs sphinx-build -W -b html docs/source docs/build/html

build:
	rm -rf dist
	uv build

clean:
	rm -rf build dist docs/build .pytest_cache .ruff_cache .coverage coverage.xml
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
