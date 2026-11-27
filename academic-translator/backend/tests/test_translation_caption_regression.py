"""Regression cases for corrupted figure captions and protected-reference caches.

The fixture replays the user's figure caption. Fake upstream responses model
lost placeholder boundaries; no external translation service or API key is used.
"""

from __future__ import annotations

import asyncio

import pytest

from app.config import Settings
from app.errors import AppError, ErrorCode
from app.services.cache import translation_cache
from app.services.translation_service import TranslationInput, TranslationService
from app.utils.text import protect_non_translatable


CAPTION = (
    "Figure 3: An example of the attention mechanism following long-distance "
    "dependencies in the encoder self-attention in layer 5 of 6. Many of the "
    "attention heads attend to a distant dependency of the verb 'making', "
    "completing the phrase 'making...more difficult'. Attentions here shown "
    "only for the word 'making'. Different colors represent different heads. "
    "Best viewed in color."
)


class CaptionClient:
    def __init__(self, response: str) -> None:
        self.response = response
        self.sent: list[str] = []

    async def translate(self, selected_text: str, **_kwargs):
        self.sent.append(selected_text)
        return self.response, {}

    async def translate_stream(self, selected_text: str, **_kwargs):
        self.sent.append(selected_text)
        for offset in range(0, len(self.response), 3):
            yield self.response[offset : offset + 3], None


@pytest.mark.parametrize("stream", [False, True])
def test_malformed_caption_reference_is_not_a_successful_cached_translation(stream):
    # The visible "1:" is the ordinal of the protected "Figure 3" token,
    # not the figure number in the original. A model may drop token boundaries.
    client = CaptionClient("1: 注意力机制在编码器自注意力中追踪长距离依赖的示例。")
    service = TranslationService(settings=Settings(), client=client)
    payload = TranslationInput(text=CAPTION)

    async def translate():
        if stream:
            events = [event async for event in service.translate_stream(payload)]
            return events[-1]["data"]["translation"]
        return (await service.translate(payload)).translation

    try:
        translation = asyncio.run(translate())
    except AppError as error:
        assert error.code is ErrorCode.BAD_RESPONSE
        assert translation_cache.stats()["entries"] == 0
    else:
        # Repair is also acceptable, but silently accepting "1:" is not.
        assert "Figure 3" in translation, translation


@pytest.mark.parametrize("stream", [False, True])
def test_restored_caption_with_original_reference_is_accepted(stream):
    # Some models emit the original reference instead of the placeholder.
    # Valid lossless output must not be rejected merely for omitting the token.
    expected = "Figure 3：编码器第 5 层（共 6 层）自注意力追踪长距离依赖的示例。"
    client = CaptionClient(expected)
    service = TranslationService(settings=Settings(), client=client)

    async def translate():
        if stream:
            events = [event async for event in service.translate_stream(TranslationInput(text=CAPTION))]
            return events[-1]["data"]["translation"]
        return (await service.translate(TranslationInput(text=CAPTION))).translation

    assert asyncio.run(translate()) == expected


def test_different_figure_numbers_do_not_share_the_backend_cache_key():
    service = TranslationService(settings=Settings(), client=CaptionClient("unused"))
    figure_three = service.normalize(TranslationInput(text=CAPTION))
    figure_one = service.normalize(TranslationInput(text=CAPTION.replace("Figure 3", "Figure 1")))
    protected_three = protect_non_translatable(figure_three.text)
    protected_one = protect_non_translatable(figure_one.text)

    # Same token structure, different protected source reference.
    assert protected_three.text == protected_one.text
    assert service.build_cache_key(figure_three, protected_three.text) != service.build_cache_key(
        figure_one, protected_one.text,
    )


@pytest.mark.parametrize("stream", [False, True])
def test_changed_reference_reaches_upstream_instead_of_reusing_restored_cache(stream):
    class EchoClient:
        def __init__(self):
            self.calls = 0

        async def translate(self, selected_text: str, **_kwargs):
            self.calls += 1
            return selected_text, {}

        async def translate_stream(self, selected_text: str, **_kwargs):
            self.calls += 1
            yield selected_text, None

    client = EchoClient()
    service = TranslationService(settings=Settings(), client=client)

    async def translate():
        results = []
        for reference in ("Figure 3", "Figure 1"):
            payload = TranslationInput(text=f"As shown in {reference}, the mechanism follows dependencies.")
            if stream:
                events = [event async for event in service.translate_stream(payload)]
                results.append(events[-1]["data"]["translation"])
            else:
                results.append((await service.translate(payload)).translation)
        return results

    first, second = asyncio.run(translate())
    assert "Figure 3" in first
    assert "Figure 1" in second
    assert client.calls == 2
