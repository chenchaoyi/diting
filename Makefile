# diting dev tasks. Plain GNU make; no Python build steps live here
# (uv handles those). `make check` runs the full local CI gate.

.PHONY: help lint test test-all relay-test helper-test test-design design-check test-system check sync-mobile sync-mobile-check preview preview-en preview-zh preview-ble preview-ble-en preview-ble-zh preview-events preview-events-en preview-events-zh helper monitor snapshot update-vendors

help:  ## Show this help
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / {printf "  %-16s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

lint:  ## Run ruff static lint across src, tests, and scripts
	uv run ruff check src tests scripts

test:  ## Run the pytest suite
	uv run pytest -n auto --dist load -q

test-all: test  ## Run pytest under both EN and ZH default-language settings
	DITING_LANG=zh uv run pytest -n auto --dist load -q
	LANG=zh_CN.UTF-8 DITING_LANG= uv run pytest tests/test_i18n.py tests/test_cli.py -q

relay-test:  ## Run Cloudflare Worker relay vitest suite
	cd relay && npm test

helper-test:  ## Run native macOS Swift XCTest Menu Bar & helper suite
	cd helper && swift test

test-design:  ## Verify layered test architecture & 100% TESTING.md registration
	python3 scripts/check_test_architecture.py

design-check:  ## Run workflow, docs-parity, test-architecture, protocol-manifest, and pinned OpenSpec checks
	./scripts/check-design.sh

test-system: test-all  ## Pytest + the TUI scenario regression (scripts/tui_snapshot.py --mode regression --check). Non-zero on any assertion fail.
	uv run python scripts/tui_snapshot.py --mode regression --out-dir snapshot-output --check

check: lint design-check relay-test helper-test test-system  ## Run the full local CI gate

sync-mobile:  ## Regenerate & sync companion-protocol + shared BLE/OUI assets to ../diting-mobile and run Dart conformance tests
	uv run python scripts/sync_protocol.py

sync-mobile-check:  ## Read-only drift check between wifiscope protocol/assets and ../diting-mobile
	uv run python scripts/sync_protocol.py --check

preview: preview-en preview-zh preview-ble-en preview-ble-zh preview-events-en preview-events-zh  ## Regenerate ALL preview SVGs (Wi-Fi + BLE + Events modal, EN + ZH)

preview-en:  ## Regenerate docs/preview.svg (Wi-Fi view, English)
	DITING_LANG= DITING_PREVIEW_VIEW=wifi uv run python docs/_capture_preview.py

preview-zh:  ## Regenerate docs/preview.zh.svg (Wi-Fi view, Chinese)
	DITING_LANG=zh DITING_PREVIEW_VIEW=wifi uv run python docs/_capture_preview.py

preview-ble-en:  ## Regenerate docs/preview-ble.svg (BLE view, English)
	DITING_LANG= DITING_PREVIEW_VIEW=ble uv run python docs/_capture_preview.py

preview-ble-zh:  ## Regenerate docs/preview-ble.zh.svg (BLE view, Chinese)
	DITING_LANG=zh DITING_PREVIEW_VIEW=ble uv run python docs/_capture_preview.py

preview-events-en:  ## Regenerate docs/preview-events.svg (Events modal, English)
	DITING_LANG= DITING_PREVIEW_VIEW=events uv run python docs/_capture_preview.py

preview-events-zh:  ## Regenerate docs/preview-events.zh.svg (Events modal, Chinese)
	DITING_LANG=zh DITING_PREVIEW_VIEW=events uv run python docs/_capture_preview.py

helper:  ## Build the unified Swift Menu Bar & helper bundle at helper/diting.app
	cd helper && ./build.sh

monitor:  ## Run diting stream (headless JSONL events; Ctrl+C to quit)
	uv run diting stream

snapshot:  ## Synthetic-mode TUI scenario captures + report (engineering tool)
	uv run python scripts/tui_snapshot.py --mode regression --out-dir snapshot-output --check

update-vendors:  ## Refresh src/diting/data/bluetooth_vendors.json from Bluetooth SIG
	uv run python scripts/update_vendors.py
