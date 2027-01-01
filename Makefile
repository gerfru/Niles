.PHONY: eval-quick eval eval-status
eval-quick eval eval-status:
	@command -v uv >/dev/null || { echo "Bitte uv installieren (siehe README)."; exit 1; }
	@uv run --frozen --extra dev python -m scripts.evaluate $@
