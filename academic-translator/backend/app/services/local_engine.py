"""Bundled English-to-Chinese OPUS-MT inference. All model data stays on disk locally."""

from __future__ import annotations

import asyncio
import os
import re
import sys
import threading
from contextlib import suppress
from importlib.util import find_spec
from pathlib import Path

from anyio import CancelScope

from app.errors import AppError, ErrorCode
from app.utils.text import SENT_CLOSE, SENT_OPEN

LOCAL_MODEL = "OPUS-MT 英译中"
LOCAL_PROFILE = "argos-en-zh-1.9-int8-v1"
_ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
_MODEL_DIR = _ROOT / "models" / "argos-en-zh-1.9"
_FILES = ("model/model.bin", "model/config.json", "model/shared_vocabulary.json", "sentencepiece.model")
_VERBATIM = re.compile(rf"({re.escape(SENT_OPEN)}\d+{re.escape(SENT_CLOSE)}|\n+)")
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(])")
_SOURCE_LIMIT = 180  # leaves room for expansion during decoding
_load_lock = threading.Lock()
_runtime = None


def local_model_available() -> bool:
    return (
        all((_MODEL_DIR / name).is_file() for name in _FILES)
        and find_spec("ctranslate2") is not None
        and find_spec("sentencepiece") is not None
    )


def _get_runtime():
    global _runtime
    with _load_lock:
        if _runtime is None:
            try:
                import ctranslate2
                import sentencepiece

                # Python handles Unicode installation paths on Windows. Native
                # loaders may interpret narrow path strings with the system codepage.
                tokenizer = sentencepiece.SentencePieceProcessor(
                    model_proto=(_MODEL_DIR / "sentencepiece.model").read_bytes()
                )
                model_files = {
                    Path(name).name: (_MODEL_DIR / name).read_bytes()
                    for name in _FILES if name.startswith("model/")
                }
                translator = ctranslate2.Translator(
                    LOCAL_PROFILE,
                    files=model_files,
                    device="cpu",
                    compute_type="auto",
                    inter_threads=1,
                    intra_threads=min(4, os.cpu_count() or 1),
                )
            except Exception as exc:
                raise AppError(ErrorCode.LOCAL_MODEL_UNAVAILABLE, type(exc).__name__) from exc
            _runtime = tokenizer, translator
        return _runtime


def _translate(text: str, cancelled: threading.Event) -> str:
    tokenizer, translator = _get_runtime()
    # Keep markers outside the neural model. Its target vocabulary cannot reliably
    # emit arbitrary formula/reference identifiers. Reassemble in source order.
    output: list[str] = []
    batches: list[list[str]] = []
    positions: list[int] = []
    for part in _VERBATIM.split(text):
        if not part:
            continue
        if _VERBATIM.fullmatch(part) or not re.search("[a-zA-Z]", part):
            output.append(part)
            continue
        for sentence in _SENTENCE_BOUNDARY.split(part):
            pieces = tokenizer.encode(sentence, out_type=str)
            for start in range(0, len(pieces), _SOURCE_LIMIT):
                positions.append(len(output))
                output.append("")
                batches.append(pieces[start:start + _SOURCE_LIMIT])
    for start in range(0, len(batches), 8):
        if cancelled.is_set():
            raise AppError(ErrorCode.CANCELLED)
        results = translator.translate_batch(
            batches[start:start + 8],
            beam_size=3,
            max_decoding_length=512,
            max_input_length=0,
        )
        for position, result in zip(positions[start:start + 8], results, strict=True):
            # The packaged tokenizer is for English. Decode the Chinese target
            # vocabulary's SentencePiece strings directly (as in Argos Translate).
            translated = "".join(result.hypotheses[0]).replace("▁", " ").strip()
            if not translated:
                raise AppError(ErrorCode.BAD_RESPONSE, "Local model returned empty text")
            output[position] = re.sub(
                r"(?<=[\u3400-\u9fff])([.,!?])(?=\s|[\u3400-\u9fff]|$)",
                lambda match: {".": "。", ",": "，", "!": "！", "?": "？"}[match[1]],
                translated,
            )
    return "".join(output)


async def translate_local(text: str) -> str:
    cancelled = threading.Event()
    worker = asyncio.create_task(asyncio.to_thread(_translate, text, cancelled))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        cancelled.set()
        # 当前原生推理批次只能自行结束。结束前仍占用翻译许可。
        with CancelScope(shield=True), suppress(Exception):
            await asyncio.shield(worker)
        raise
