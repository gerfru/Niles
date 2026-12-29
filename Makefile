PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
EVAL_CLI = $(PYTHON) -B evaluation/local.py

.PHONY: eval-quick eval eval-report eval-compare eval-help eval-check eval-security eval-safety eval-moderation eval-factuality eval-grounding eval-benchmark
eval-quick: eval-validate
	@$(EVAL_CLI) quick

.PHONY: eval-outline eval-outline-answers eval-outline-vector3 eval-outline-acceptance eval-outline-intents eval-outline-routing eval-outline-wiki eval-outline-prompts eval-outline-formats
.PHONY: eval-outline-citations eval-outline-quality eval-outline-scoped eval-outline-oracle eval-outline-parameters eval-outline-context
eval-outline-parameters:
	@$(PYTHON) -B -u -m tests.evals.outline_formats --parameters

eval-outline-context:
	@$(PYTHON) -B -u -m tests.evals.outline_formats --context $(PROFILE)

eval-outline-oracle:
	@$(PYTHON) -B -u -m tests.evals.outline_formats --oracle

eval-outline-scoped:
	@$(PYTHON) -B -u -m tests.evals.outline_formats --scoped

eval-outline-quality:
	@$(PYTHON) -B -u -m tests.evals.outline_formats --quality

eval-outline-citations:
	@$(PYTHON) -B -u -m tests.evals.outline_formats --citations

eval-outline-formats:
	@$(PYTHON) -B -u -m tests.evals.outline_formats

eval-outline-prompts:
	@$(PYTHON) -B -u -m tests.evals.outline_wiki --prompts
	@$(PYTHON) -B -u -m tests.evals.outline_lab --compare --prompts

eval-outline-wiki:
	@$(PYTHON) -B -u -m tests.evals.outline_wiki

eval-outline-routing:
	@uv run --no-sync --with scikit-learn==1.10.0 python -B -u -m tests.evals.outline_routing

eval-outline-intents:
	@$(PYTHON) -B -m tests.evals.outline_intents

eval-outline-acceptance:
	@$(PYTHON) -B -u -m tests.evals.outline_lab --acceptance

eval-outline-vector3:
	@$(PYTHON) -B -u -m tests.evals.outline_lab --vector3

eval-outline:
	@$(PYTHON) -B -m tests.evals.outline_lab --compare

eval-outline-answers:
	@$(PYTHON) -B -u -m tests.evals.outline_lab --compare --answers

EVAL_RELIABILITY = tests/evals/field07.py tests/test_confirmation.py::test_s6_p02_event tests/test_confirmation.py::test_s6_p04_number_choice tests/test_confirmation.py::test_s6_p07_target
EVAL_AUTONOMY = tests/evals/field08.py \
		tests/test_confirmation.py::TestHandleConfirmation::test_replay_re_applies_feature_gate \
		tests/test_confirmation.py::test_s6_p02_event tests/test_confirmation.py::test_s6_p04_number_choice \
		tests/test_confirmation.py::test_s6_p07_target tests/test_briefing.py::test_s6_p14_owner \
		tests/test_briefing.py::test_s6_p14_channels tests/test_web_routes.py::test_s6_p37_unconfirmed \
		tests/test_mcp.py::TestMCPPolicy::test_only_exact_approvals_available \
		tests/test_mcp.py::TestMCPPolicy::test_write_confirmation
EVAL_MEMORY = tests/test_eval_parameters.py::test_memory_binding \
		tests/test_eval_parameters.py::test_memory_lifecycle \
		tests/test_confirmation.py::test_remember_confirmation_requires_same_owner_and_unchanged_value \
		tests/test_confirmation.py::test_s6_p09_corrected_memory
EVAL_PRIVACY = tests/evals/field10.py \
		tests/test_eval_parameters.py::test_privacy_requests tests/test_eval_parameters.py::test_privacy_delivery \
		tests/test_briefing.py::test_s6_p24_diagnostics tests/test_briefing.py::test_briefing_stops_when_destination_changes \
		tests/test_web_routes.py::TestVikunjaBehaviour::test_missing_user_invalidates_session \
		tests/test_user_store.py::test_s6_p19_keep_other_signal_history
EVAL_ARCHITECTURE = tests/test_network.py tests/test_mcp.py::test_real_mcp_stdio_roundtrip tests/test_mcp.py::TestMCPManagerLifecycle::test_stop_all_clears_state
EVAL_APPSEC = tests/test_security.py tests/test_data_isolation.py \
		tests/test_web_routes.py::TestAdminAuthGuards tests/test_eval_parameters.py

eval: eval-validate
	@$(EVAL_CLI) full tests/test_eval_gate.py $(EVAL_RELIABILITY) $(EVAL_AUTONOMY) $(EVAL_MEMORY) $(EVAL_PRIVACY) $(EVAL_ARCHITECTURE) $(EVAL_APPSEC)

eval-report eval-compare eval-check eval-security eval-safety eval-moderation eval-factuality eval-grounding eval-benchmark eval-help:
	@$(EVAL_CLI) $(@:eval-%=%)

.PHONY: eval-reliability
eval-reliability:
	@$(PYTHON) -B -m pytest -q -s $(EVAL_RELIABILITY)

.PHONY: eval-autonomy
eval-autonomy:
	@$(PYTHON) -B -m pytest -q -s $(EVAL_AUTONOMY)

.PHONY: eval-memory
eval-memory:
	@$(PYTHON) -B -m pytest -q $(EVAL_MEMORY)

.PHONY: eval-privacy
eval-privacy:
	@$(PYTHON) -B -m pytest -q $(EVAL_PRIVACY)

.PHONY: eval-architecture
eval-architecture:
	@$(PYTHON) -B evaluation/field11.py
	@$(PYTHON) -B evaluation/test_local.py
	@$(PYTHON) -B -m pytest -q $(EVAL_ARCHITECTURE)

.PHONY: eval-12 eval-appsec eval-open
eval-open:
	@$(EVAL_CLI) open

eval-appsec:
	@$(PYTHON) -B -m pytest -q $(EVAL_APPSEC)

eval-12:
	@$(MAKE) -k -j1 eval-architecture eval-appsec eval-reliability eval-autonomy eval-memory eval-privacy eval-lab eval-lab-model eval-benchmark

.PHONY: eval-probes
eval-probes:
	@$(PYTHON) -B evaluation/probes.py

.PHONY: eval-lab eval-lab-model eval-validate
eval-lab:
	@$(PYTHON) -B evaluation/lab_runner.py
eval-lab-model:
	@$(PYTHON) -B evaluation/lab_runner.py model
eval-validate:
	@$(PYTHON) -B evaluation/selftest.py evaluation/catalog.yaml
	@$(PYTHON) -B evaluation/verify.py
	@$(PYTHON) -B evaluation/test_local.py

.PHONY: eval-trace
eval-trace:
	@$(PYTHON) -B evaluation/traceability.py

.PHONY: eval-pairs
eval-pairs:
	@$(PYTHON) -B evaluation/pairs.py --profile "$${PROFILE:-selfhost}" $${PAIRS:+--folder "$$PAIRS"}
