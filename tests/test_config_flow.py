"""Verify connection validation, retry errors, and existing host handling."""

from importlib import import_module
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

from homeassistant.const import CONF_HOST, CONF_MONITORED_CONDITIONS, CONF_NAME
from homeassistant.core import HomeAssistant
import pytest

config_flow = import_module("custom_components.4heat.config_flow")
const = import_module("custom_components.4heat.const")
transport = import_module("custom_components.4heat.transport")
HOST = "simulated.invalid"
INPUT = {CONF_NAME: "Test Stove", CONF_HOST: HOST}


def make_flow(tmp_path, entries=()):
    flow = config_flow.FourHeatConfigFlow()
    flow.hass = HomeAssistant(str(tmp_path))
    flow.hass.config_entries = SimpleNamespace(async_entries=Mock(return_value=entries))
    flow.flow_id = "test-config"
    flow.handler = const.DOMAIN
    return flow


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", ["", '["ERR"]', '["SEL","0"]', '["not","a","stove","reply"]'])
async def test_setup_rejects_empty_or_malformed_reply_and_clears_retry_error(tmp_path, monkeypatch, reply):
    exchange = Mock(side_effect=[reply, '[ "SEL", "1", "B20364000000000003" ]'])
    monkeypatch.setattr(config_flow, "exchange", exchange)
    flow = make_flow(tmp_path)

    result = await flow.async_step_user(INPUT)
    assert result["errors"] == {CONF_HOST: "cannot_connect"}
    assert result["data_schema"]({})[CONF_HOST] == HOST

    result = await flow.async_step_user(INPUT)
    assert result["data"] == {
        CONF_HOST: HOST,
        const.CONF_MODE: False,
        CONF_MONITORED_CONDITIONS: ["B20364000000000003"],
    }
    assert [call.args for call in exchange.call_args_list] == [(HOST, const.DATA_QUERY)] * 2


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [ConnectionRefusedError(), TimeoutError(), b'["SEL","\xff"]'])
async def test_socket_failure_is_translated_and_connection_is_closed(tmp_path, monkeypatch, failure):
    factory = MagicMock()
    socket = factory.return_value.__enter__.return_value
    if isinstance(failure, OSError):
        socket.connect.side_effect = failure
    else:
        socket.recv.return_value = failure
    socket_api = Mock(wraps=transport.socket, socket=factory)
    socket_api.gethostbyname.return_value = "192.0.2.1"
    monkeypatch.setattr(transport, "socket", socket_api)
    monkeypatch.setattr(transport, "sleep", Mock())

    result = await make_flow(tmp_path).async_step_user(INPUT)
    assert result["errors"] == {CONF_HOST: "cannot_connect"}
    socket.connect.assert_called_once_with(("192.0.2.1", const.TCP_PORT))
    factory.return_value.__exit__.assert_called_once()


@pytest.mark.asyncio
async def test_import_preserves_sensor_tokens_from_sel(tmp_path, monkeypatch):
    exchange = Mock(return_value='["SEL","2","J30001000000000000","J30017000000000021"]')
    monkeypatch.setattr(config_flow, "exchange", exchange)
    result = await make_flow(tmp_path).async_step_import(INPUT)
    assert result["data"][CONF_MONITORED_CONDITIONS] == [
        "J30001000000000000", "J30017000000000021",
    ]
    exchange.assert_called_once_with(HOST, const.DATA_QUERY, exchange_timeout=4.5)


@pytest.mark.asyncio
async def test_rejected_sel_does_not_send_a_fallback_request(tmp_path, monkeypatch):
    exchange = Mock(return_value='["ERR"]')
    monkeypatch.setattr(config_flow, "exchange", exchange)
    assert (await make_flow(tmp_path).async_step_user(INPUT))["errors"] == {
        CONF_HOST: "cannot_connect",
    }
    exchange.assert_called_once_with(HOST, const.DATA_QUERY, exchange_timeout=4.5)


@pytest.mark.asyncio
async def test_duplicate_stove_does_not_probe(tmp_path, monkeypatch):
    exchange = Mock()
    monkeypatch.setattr(config_flow, "exchange", exchange)
    flow = make_flow(tmp_path, [SimpleNamespace(data={CONF_HOST: HOST})])
    assert (await flow.async_step_user(INPUT))["errors"] == {CONF_HOST: "host_exists"}
    assert (await flow.async_step_import(INPUT))["reason"] == "host_exists"
    exchange.assert_not_called()
