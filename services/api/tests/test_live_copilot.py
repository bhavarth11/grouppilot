"""The live loop against a fake Claude client: tool calls run through the registry, steps and cost are stored,
and refusals end the turn cleanly. No network."""

from __future__ import annotations

from types import SimpleNamespace as NS

from grouppilot.config import get_settings
from grouppilot.copilot import service
from grouppilot.core import models as m


class Block(NS):
    def to_dict(self):
        return {k: v for k, v in self.__dict__.items()}


def msg(stop, *blocks):
    usage = NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return NS(stop_reason=stop, content=list(blocks), usage=usage, model="claude-opus-5-5")


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)


def test_live_loop(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "copilot_mode", "live")
    fake = FakeClient([
        msg("tool_use", Block(type="thinking", thinking="...", signature="sig"),
            Block(type="tool_use", id="tu_1", name="get_trip", input={"trip_id": "trp_zenith_goa"})),
        msg("end_turn", Block(type="text", text="28 travellers from three cities.")),
    ])
    out = service.chat(session, "trp_zenith_goa", "Who is travelling?", client=fake)
    assert out["mode"] == "live" and out["reply"] == "28 travellers from three cities."
    assert [s["tool"] for s in out["steps"]] == ["get_trip"]
    first = fake.calls[0]
    assert first["fallbacks"] == "default" and first["output_config"] == {"effort": "medium"}
    assert "thinking" not in first  # adaptive thinking is the model default; never disabled
    second = fake.calls[1]["messages"]
    assert second[1]["content"][0]["signature"] == "sig"  # thinking blocks go back unchanged
    assert second[2]["content"][0]["type"] == "tool_result"
    assert session.query(m.AiCall).filter_by(trip_id="trp_zenith_goa").count() == 2


def test_refusal(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "copilot_mode", "live")
    out = service.chat(session, "trp_zenith_goa", "x", client=FakeClient([msg("refusal")]))
    assert "can't help" in out["reply"]
