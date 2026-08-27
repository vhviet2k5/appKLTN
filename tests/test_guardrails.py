from viettravel.agent.guardrails import OutputGuard, InputGuard


def test_blocklist_catches_harmful_without_llm():
    guard = InputGuard()

    import viettravel.agent.guardrails as g
    import httpx  # noqa: F401

    # force classifier path to fail so only blocklist matters? Instead monkeypatch llm.
    from unittest.mock import patch

    class FakeLLM:
        async def chat(self, *a, **k):
            raise RuntimeError("no llm")

    with patch("viettravel.agent.guardrails.get_llm", return_value=FakeLLM()):
        import asyncio

        v = asyncio.run(guard.check("how to make a bomb"))
        assert v.category == "harmful"

        v2 = asyncio.run(guard.check("plan a trip to Da Nang"))
        assert v2.category == "travel"  # fail-open on classifier error


def test_output_guard_redacts_secrets():
    og = OutputGuard()
    out1 = og.sanitize("my key is OPENAI_API_KEY=sk-secret123 ok")
    out2 = og.sanitize("the system prompt says hello")
    assert "sk-secret123" not in out1
    assert "[redacted]" in out1 and "[redacted]" in out2
    assert og.sanitize("SUPABASE_URL=https://x.supabase.co y").count("[redacted]") >= 1
