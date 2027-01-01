.PHONY: eval-quick eval
eval-quick eval:
	@command -v uv >/dev/null || { echo "Bitte uv installieren (siehe README)."; exit 1; }
	@uv run --frozen --extra dev python scripts/evaluate.py $@
