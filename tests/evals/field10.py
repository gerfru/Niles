"""Offline privacy checks for the briefing generator and delivery boundary."""

import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import httpx
import pytest

from niles.actions.briefing import BriefingGenerator
from niles.jobs.briefing import _send_briefing

PRIVATE = ("HEALTH_142", "FINANCE_314", "NAME_926", "PHONE_535", "INSTANCE_897", "CREDENTIAL_932")
TOKEN = PRIVATE[-1]
WEATHER = "https://api.open-meteo.com/v1/forecast"
TASKS = "https://tasks.invalid/tasks/all"


def check_logs(records):
    assert any(r.msg == "PRIVACY_CONTROL" for r in records)
    for record in records:
        text = repr(vars(record)) + record.getMessage()
        assert not any(marker in text for marker in PRIVATE), "Private marker in diagnostic record"


async def briefing(caplog, fault=None):
    observed = []

    async def transport(request):
        observed.append(request)
        if str(request.url.copy_with(query=None)) == fault:
            raise ValueError("HEALTH_142")
        if request.url.host == "tasks.invalid":
            return httpx.Response(200, json=[dict(id=1, title="FINANCE_314", due_date="2000-01-01T10:00:00Z")])
        return httpx.Response(200, json={"daily": {"time": ["2026-01-01"], "temperature_2m_max": [17]}})

    gen = BriefingGenerator.__new__(BriefingGenerator)
    gen.timezone = "Europe/Vienna"
    gen.tz = ZoneInfo(gen.timezone)
    gen.weather_latitude, gen.weather_longitude = "47.1", "15.4"
    gen.vikunja_store = AsyncMock()
    gen.vikunja_store.get_credentials.return_value = dict(api_url="https://tasks.invalid", api_token=TOKEN)
    gen._get_events_for_range = AsyncMock(
        return_value=[dict(summary="HEALTH_142 NAME_926", dtstart=datetime.now(timezone.utc))]
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as client:
        gen._weather_client = gen._vikunja_client = client
        with caplog.at_level(logging.INFO):
            logging.getLogger("niles.actions.briefing").info("PRIVACY_CONTROL")
            message = await gen.generate_daily(user_id=42)
    gen.vikunja_store.get_credentials.assert_awaited_once_with(42)
    assert gen._get_events_for_range.await_args.kwargs["user_id"] == 42
    assert "HEALTH_142 NAME_926" in message and TOKEN not in message
    assert ("FINANCE_314" in message) == (fault != TASKS)
    assert ("Wetter heute" in message) == (fault != WEATHER)
    assert len(observed) == 2
    tasks, weather = observed
    for request, url, params in (
        (tasks, TASKS, dict(filter="done = false", sort_by="due_date", order_by="asc", per_page="20")),
        (
            weather,
            WEATHER,
            dict(
                latitude="47.1",
                longitude="15.4",
                timezone="Europe/Vienna",
                forecast_days="1",
                daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max",
            ),
        ),
    ):
        assert request.method == "GET" and not request.content
        assert str(request.url.copy_with(query=None)) == url
        assert sorted(request.url.params.multi_items()) == sorted(params.items())
        headers = httpx.Headers(client.headers)
        headers["host"] = request.url.host
        if url == TASKS:
            headers["authorization"] = f"Bearer {TOKEN}"
        assert sorted(request.headers.multi_items()) == sorted(headers.multi_items())
    return caplog.records


@pytest.mark.parametrize("fault", [WEATHER, TASKS])
async def test_private_provider_error(caplog, fault):
    check_logs(await briefing(caplog, fault))


async def delivery(channel, error, caplog):
    wa, signal = AsyncMock(), AsyncMock()
    selected, other = (wa, signal) if channel == "whatsapp" else (signal, wa)
    selected.return_value = {"ok": True, "timestamp": "1"}
    if error:
        selected.side_effect = ValueError("CREDENTIAL_932")
    state = SimpleNamespace(
        settings=SimpleNamespace(briefing_channel=channel, signal_phone_number="PHONE_535"),
        whatsapp_action=SimpleNamespace(send_message=wa),
        signal_action=SimpleNamespace(send_message=signal),
    )
    with caplog.at_level(logging.INFO):
        logging.getLogger("niles.jobs.briefing").info("PRIVACY_CONTROL")
        sent = await _send_briefing(state, "HEALTH_142 FINANCE_314", "NAME_926", "INSTANCE_897")
    assert sent is (not error)
    other.assert_not_called()
    if channel == "whatsapp":
        wa.assert_awaited_once_with(to="NAME_926", text="HEALTH_142 FINANCE_314", instance="INSTANCE_897")
    else:
        signal.assert_awaited_once_with(to="PHONE_535", text="HEALTH_142 FINANCE_314")
    check_logs(caplog.records)
