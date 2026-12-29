import pytest
from app.services.llm_advisory import LLMAdvisoryService
from app.services.slide_synthesizer import SlideGraphNode
from app.models.schemas import SlideContent


@pytest.mark.asyncio
async def test_offline_heuristic_advisory_when_no_key_configured():
    """Verify that offline heuristic advisor runs deterministically without an LLM key."""
    service = LLMAdvisoryService()
    service.api_key = None

    slides = [
        SlideGraphNode(
            index=0,
            title='System Overview',
            layout_type='hero_title',
            content=SlideContent(bullets=['Overview of the system architecture']),
            speaker_notes='System overview notes.',
        )
    ]

    resp = await service.get_advisory(slides, query_type="pacing_review")

    assert resp.is_advisory is True
    assert resp.provider == "offline-heuristic"
    assert "System Overview" in resp.grounded_references
    assert len(resp.advice) > 20


def test_credential_redaction_in_errors():
    """Verify redaction utility redacts runtime-generated synthetic tokens without literals."""
    service = LLMAdvisoryService()

    # Generate synthetic token dynamically at runtime
    synthetic_key = "sk-" + ("0" * 24)
    error_msg = f"Failed to connect using key {synthetic_key} and Bearer " + ("b" * 20)

    redacted = service._redact_secrets(error_msg)
    assert synthetic_key not in redacted
    assert "[REDACTED_KEY]" in redacted
    assert "Bearer [REDACTED]" in redacted


def test_api_key_header_redaction():
    """Verify redaction utility redacts Api-Key headers without literals."""
    service = LLMAdvisoryService()

    # Generate synthetic token dynamically at runtime
    synthetic_key = "sk-" + ("0" * 24)
    error_msg = f"Api-Key: {synthetic_key} failed to authenticate."

    redacted = service._redact_secrets(error_msg)
    assert synthetic_key not in redacted
    assert "Api-Key: [REDACTED_KEY]" in redacted


@pytest.mark.asyncio
async def test_offline_heuristic_includes_layout_types():
    """Verify that offline heuristic advisory includes slide layout type information."""
    service = LLMAdvisoryService()
    service.api_key = None

    slides = [
        SlideGraphNode(
            index=0,
            title='System Overview',
            layout_type='hero_title',
            content=SlideContent(bullets=['Overview']),
            speaker_notes='System overview notes.',
        ),
        SlideGraphNode(
            index=1,
            title='Performance Metrics',
            layout_type='metrics_chart',
            content=SlideContent(bullets=['Empirical throughput metric']),
            speaker_notes='Metrics notes.',
        )
    ]

    resp = await service.get_advisory(slides, query_type="pacing_review")

    assert resp.is_advisory is True
    assert resp.provider == "offline-heuristic"
    assert "hero title" in resp.advice
    assert "Chart verified." in resp.advice
    assert len(resp.advice) > 20


@pytest.mark.asyncio
async def test_offline_heuristic_no_layouts():
    """Verify offline heuristic advisory works with slides having no specific layouts."""
    service = LLMAdvisoryService()
    service.api_key = None

    # Test with content_text layouts
    slides = [
        SlideGraphNode(
            index=0,
            title='Introduction',
            layout_type='content_text',
            content=SlideContent(bullets=['Some content']),
            speaker_notes='Intro notes.',
        )
    ]

    resp = await service.get_advisory(slides, query_type='structure_analysis')

    assert resp.is_advisory is True
    assert resp.provider == "offline-heuristic"
    assert "content text" in resp.advice
    assert len(resp.advice) > 20




@pytest.mark.asyncio
async def test_redact_secrets_multiple_patterns():
    """Verify _redact_secrets handles multiple credential patterns in one message."""
    service = LLMAdvisoryService()

    # Test 1: Both Bearer token and Api-Key header
    # Bearer regex requires 10+ chars after 'Bearer ', use 14-char token
    # Api-Key regex requires 15+ chars, use 16-char token
    # sk- pattern requires 15+ chars, use 16-char key
    # key= pattern requires 15+ chars, use 16-char key
    msg1 = 'Error: Bearer sk-0123456789xyzab failed. Api-Key: key-0a1b2c3d4e5f6g7 auth failed.'
    result1 = service._redact_secrets(msg1)
    assert 'Bearer [REDACTED]' in result1
    assert 'Api-Key: [REDACTED_KEY]' in result1
    assert 'sk-0123456789xyzab' not in result1
    assert 'key-0a1b2c3d4e5f6g7' not in result1

    # Test 2: sk- key at start of string (16 chars after sk-, matches {15,})
    msg2 = 'sk-0123456789abcdefgh Error occurred'
    result2 = service._redact_secrets(msg2)
    assert '[REDACTED_KEY]' in result2
    assert 'sk-0123456789abcdefgh' not in result2

    # Test 3: key= pattern in middle of sentence (16 chars after key=, matches {15,})
    msg3 = 'Connection failed key=0a1b2c3d4e5f6g7h please retry'
    result3 = service._redact_secrets(msg3)
    assert '[REDACTED_KEY]' in result3
    assert 'key=0a1b2c3d4e5f6g7h' not in result3

    # Test 4: Api-Key with equals pattern combining both sk- and key= patterns
    msg4 = 'Api-Key: sk-0a1b2c3d4e5f6g7h error'
    result4 = service._redact_secrets(msg4)
    assert 'Api-Key: [REDACTED_KEY]' in result4
    assert '[REDACTED_KEY]' in result4


@pytest.mark.asyncio
async def test_redact_secrets_no_secrets():
    """Verify _redact_secrets passes through text without secrets unchanged."""
    service = LLMAdvisoryService()

    msg = 'Just a regular error message no keys here'
    result = service._redact_secrets(msg)
    assert result == msg
