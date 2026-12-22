import re
import logging
from typing import List, Optional
import httpx
from app.core.config import settings
from app.services.slide_synthesizer import SlideGraphNode
from app.models.schemas import AdvisoryResponse


class LLMAdvisoryService:
    TIMEOUT_SECONDS = 15.0

    def __init__(self):
        self.provider = settings.LLM_PROVIDER
        self.model = settings.LLM_MODEL
        self.api_key = settings.LLM_API_KEY
        self.base_url = settings.LLM_BASE_URL
        self.logger = logging.getLogger(__name__)

    async def get_advisory(self, slides: List[SlideGraphNode], query_type: str = "executive_review", custom_instructions: Optional[str] = None) -> AdvisoryResponse:
        grounded_refs = [s.title for s in slides]
        if not self.api_key:
            self.logger.info("No API key configured, using offline heuristic")
            return self._offline_heuristic_advisory(slides, query_type, grounded_refs)

        prompt = f"Review deck with {len(slides)} slides. Query: {query_type}\n" + "\n".join(f"Slide {s.index + 1}: '{s.title}' (Layout: {s.layout_type})" for s in slides)
        if custom_instructions:
            prompt += f"\nInstructions: {custom_instructions}"

        try:
            self.logger.info(f"Calling provider: {self.provider}, model: {self.model}")
            advice_text = await self._call_provider(prompt)
            self.logger.info("Provider call successful")
            return AdvisoryResponse(provider=self.provider, model=self.model, advice=advice_text, grounded_references=grounded_refs, is_advisory=True)
        except httpx.TimeoutException as exc:
            self.logger.warning(f"Provider timeout after {self.TIMEOUT_SECONDS}s: {exc}")
            return self._create_error_fallback(exc, "timeout", slides, query_type, grounded_refs)
        except httpx.HTTPStatusError as exc:
            self.logger.error(f"Provider HTTP error {exc.response.status_code}: {exc}")
            return self._create_error_fallback(exc, "http_error", slides, query_type, grounded_refs)
        except httpx.HTTPError as exc:
            self.logger.error(f"Provider HTTP error: {exc}")
            return self._create_error_fallback(exc, "http_error", slides, query_type, grounded_refs)
        except Exception as exc:
            self.logger.error(f"Unexpected provider error: {type(exc).__name__}: {exc}")
            return self._create_error_fallback(exc, "unexpected_error", slides, query_type, grounded_refs)

    async def _call_provider(self, prompt: str) -> str:
        async with httpx.AsyncClient(timeout=self.TIMEOUT_SECONDS) as client:
            if self.provider == "anthropic":
                url = self.base_url or "https://api.anthropic.com/v1/messages"
                resp = await client.post(url, headers={"x-api-key": self.api_key or "", "anthropic-version": "2023-06-01", "content-type": "application/json"}, json={"model": self.model, "max_tokens": 1024, "messages": [{"role": "user", "content": prompt}]})
                resp.raise_for_status()
                return resp.json()["content"][0]["text"]
            elif self.provider == "gemini":
                url = self.base_url or f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
                resp = await client.post(url, headers={"content-type": "application/json"}, params={"key": self.api_key or ""}, json={"contents": [{"parts": [{"text": prompt}]}]})
                resp.raise_for_status()
                return resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            else:
                url = (self.base_url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
                resp = await client.post(url, headers={"Authorization": f"Bearer {self.api_key or ''}", "Content-Type": "application/json"}, json={"model": self.model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 800})
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"]

    def _offline_heuristic_advisory(self, slides: List[SlideGraphNode], query_type: str, grounded_refs: List[str]) -> AdvisoryResponse:
        total = len(slides)
        has_chart = any(s.layout_type == "metrics_chart" for s in slides)
        has_hero = any(s.layout_type == "hero_title" for s in slides)
        has_section = any(s.layout_type == "section_title" for s in slides)
        has_content = any(s.layout_type == "content_text" for s in slides)
        chart_status = "Chart verified." if has_chart else "Consider adding metric charts."
        layout_parts = []
        if has_hero:
            layout_parts.append("hero title")
        if has_section:
            layout_parts.append("section title")
        if has_content:
            layout_parts.append("content text")
        layout_desc = ", ".join(layout_parts) if layout_parts else "no specific layouts"
        advice = f"Advisory Analysis for {total}-slide deck ({query_type}):\n1. Structural balance across {total} slides.\n2. Quantitative visuals: {chart_status}\n3. Slide transitions grounded in source text.\n4. Slide layout types: {layout_desc}. [Query emphasis: {query_type}]"
        return AdvisoryResponse(provider="offline-heuristic", model="deterministic-rule-v1", advice=advice, grounded_references=grounded_refs, is_advisory=True)

    def _create_error_fallback(self, exc: Exception, error_type: str, slides: List[SlideGraphNode], query_type: str, grounded_refs: List[str]) -> AdvisoryResponse:
        fallback = self._offline_heuristic_advisory(slides, query_type, grounded_refs)
        error_context = f"[Notice: {error_type.title().replace('_', ' ')} ({self._redact_secrets(str(exc))}). Provider unavailable; offline heuristic provided.]"
        fallback.advice = error_context + "\n\n" + fallback.advice
        fallback.provider = f"{fallback.provider}-{error_type}"
        return fallback

    def _redact_secrets(self, text: str) -> str:
        """Redact sensitive API keys and bearer tokens from error messages.
        
        Replaces Bearer tokens and Api-Key headers with redacted markers,
        as well as synthetic keys starting with "sk-" or containing "key=".
        """
        if not text:
            return ""
        text = re.sub(r'Bearer\s+[A-Za-z0-9_\-\.]{10,}', 'Bearer [REDACTED]', text)
        text = re.sub(r'Api-Key:\s+[A-Za-z0-9_\-]{15,}', 'Api-Key: [REDACTED_KEY]', text)
        return re.sub(r'(?:sk-[a-zA-Z0-9_\-]{15,}|key=[a-zA-Z0-9_\-]{15,})', '[REDACTED_KEY]', text)
