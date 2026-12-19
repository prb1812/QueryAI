"""Show which models your API keys can use, and whether your .env choices are valid."""
import config

SKIP = ("whisper", "orpheus", "guard", "tts", "embedding")


def show(title: str, models: list, chosen: str) -> None:
    print(f"\n{title} ({len(models)} text models)")
    for name in models:
        print(f"  {'*' if name == chosen else ' '} {name}")
    status = "available" if chosen in models else "NOT FOUND - pick a model from the list above"
    print(f"  Your setting: {chosen} -> {status}")


if config.GROQ_API_KEY:
    try:
        from groq import Groq

        client = Groq(api_key=config.GROQ_API_KEY)
        names = sorted(m.id for m in client.models.list().data if not any(s in m.id for s in SKIP))
        show("Groq", names, config.GROQ_MODEL)
    except Exception as exc:
        print(f"\nGroq: could not list models -> {type(exc).__name__}: {str(exc)[:200]}")
else:
    print("\nGroq: GROQ_API_KEY is missing from .env")

if config.GEMINI_API_KEY:
    try:
        from google import genai

        gclient = genai.Client(api_key=config.GEMINI_API_KEY)
        found = []
        for m in gclient.models.list():
            actions = m.supported_actions or []
            name = (m.name or "").replace("models/", "")
            if "generateContent" in actions and any(k in name for k in ("flash", "lite", "gemma")):
                found.append(name)
        show("Gemini", sorted(found), config.GEMINI_MODEL)
    except Exception as exc:
        print(f"\nGemini: could not list models -> {type(exc).__name__}: {str(exc)[:200]}")
else:
    print("\nGemini: GEMINI_API_KEY is missing from .env")