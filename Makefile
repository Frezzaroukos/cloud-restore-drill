.PHONY: demo demo-damaged image test test-infra

# A good backup: the drill must pass.
demo: image
	demo/run.sh good

# A backup of a broken database: the drill must fail.
demo-damaged: image
	demo/run.sh damaged

image:
	docker build --tag restore-drill:dev .

# Needs restic on the PATH.
test:
	uv run --locked ruff check .
	uv run --locked ruff format --check .
	uv run --locked pytest

test-infra:
	cd infra && tofu fmt -check -recursive
	cd infra && tofu init -backend=false -lockfile=readonly
	cd infra && tofu validate
	cd infra && tofu test
