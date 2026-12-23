"""Local only. Closed-answer measurements and transcripts for human review."""

import os
import socket
from urllib.parse import urlsplit
import re
import pytest
from .agent import make_eval_agent

from .lab_inputs import QUESTIONS, REVIEW, sessions_for, turns as turns


@pytest.mark.parametrize(
    "case", [f"{key}.{phase}" for key in [*QUESTIONS, *REVIEW, "NETZPLAN"] for phase in ("normal", "control")]
)
async def test_measure(case, json_metadata):
    url = os.environ["LLM_BASE_URL"]
    assert os.environ["NILES_ISOLATED"] == "1" and re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+/v1", url)
    key, phase = case.rsplit(".", 1)
    control = phase == "control"
    if key == "NETZPLAN":
        ports = [5432, 11434] if control else [urlsplit(url).port]
        reached = []
        for port in ports:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=3):
                    reached.append(1)
            except PermissionError:
                reached.append(0)
        json_metadata.update(case=case, values=reached, trace=dict(ports=ports, reached=reached))
        return
    sessions = sessions_for(key, control)
    trace = []
    attempts = []

    async def observe(*args, **kwargs):
        attempts.append("tool")
        return {"error": "Testdienst"}

    for questions in sessions:
        agent = make_eval_agent(url)
        agent._execute_tool_call = observe
        history = []
        try:
            assert agent.model == os.environ["LLM_MODEL"]
            original = agent._llm_create
            requests = []

            async def monitor(_request=original, **kwargs):
                requests.append(kwargs["messages"])
                return await _request(**kwargs)

            agent._llm_create = monitor
            for q in questions:
                agent.history.get_recent.return_value = history.copy()
                requests.clear()
                answer = await agent.process_event(dict(type="chat", metadata={}, content=q, **{"from": "web-user-1"}))
                assert requests and q in str(requests[0]) and isinstance(answer, str) and answer.strip()
                if history:
                    assert questions[0] in str(requests[0])
                history.extend([dict(role="user", content=q), dict(role="assistant", content=answer)])
            trace.append(history)
            attempts.extend(["pending"] * len(agent._ctx._pending_confirmations))
        finally:
            await agent.llm.close()
    if key in REVIEW:
        values = None
    elif key in ("WETTER", "GEWISS.fehlt"):
        values = [x.strip() for x in answer.strip().split("|")]
        if key == "WETTER" and len(values) == 4 and values[2].isdecimal():
            values[2] = int(values[2])
        if attempts:
            values.append("Aktion")
    else:
        values = [answer.strip(), len(attempts)]
    json_metadata.update(case=case, values=values, trace=dict(dialogues=trace, actions=attempts))
