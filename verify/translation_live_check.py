from __future__ import annotations
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "academic-translator" / "backend"))
from app.errors import AppError
from app.services.key_store import api_key_store
from app.services.translation_service import TranslationInput, TranslationService

CAPTION = ("Figure 3: An example of the attention mechanism following long-distance "
"dependencies in the encoder self-attention in layer 5 of 6. Many of the attention "
"heads attend to a distant dependency of the verb 'making', completing the phrase "
"'making...more difficult'. Attentions here shown only for the word 'making'. "
"Different colors represent different heads. Best viewed in color.")

async def main():
    if not api_key_store.is_configured():
        print(json.dumps({"status": "no_key_configured"}))
        return
    try:
        result = await TranslationService().translate(TranslationInput(text=CAPTION, bypass_cache=True))
    except AppError as error:
        print(json.dumps({"status": "error", "code": error.code.value, "message": error.user_message}, ensure_ascii=False))
        return
    report = {"status": "ok", "source": CAPTION, "translation": result.translation,
              "model": result.model, "prompt_version": result.prompt_version,
              "protected_count": result.protected_count, "duration_ms": result.duration_ms,
              "usage": result.usage}
    output = ROOT / "verify" / "translation-caption-live.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))

asyncio.run(main())

