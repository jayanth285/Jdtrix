"""Optional writing help from Ollama, a free program that runs AI models on this computer.

Only the local Ollama address is used, and models that Ollama would run on its cloud are left out, so what
the user types never leaves the computer. The model only fills in text; a person reviews it before it is used.
"""
from __future__ import annotations

import json
import re
import threading

import httpx

from . import design

URL = "http://127.0.0.1:11434"
TONES = ("Friendly", "Professional", "Playful", "Inspiring")
LIMITS = {"headline": 200, "subtitle": 240, "cta": 80, "caption": 1800}      # what the design tool and Instagram accept
TITLE_MAX, TEXT_MAX, TAGS_MAX = 120, 240, 8


class AIError(RuntimeError):
    pass


class BadAnswer(AIError):
    pass


def _schema(slides: int) -> dict:
    s = {"type": "string"}
    point = {"type": "object", "properties": {"title": s, "text": s}, "required": ["title", "text"]}
    props = {"headline": s, "subtitle": s, "points": {"type": "array", "items": point, "minItems": slides, "maxItems": slides},
             "cta": s, "caption": s, "hashtags": {"type": "array", "items": s, "maxItems": TAGS_MAX}}
    return {"type": "object", "properties": props, "required": list(props)}


def _prompt(brand: dict, topic: str, tone: str, slides: int, language: str) -> str:
    about = "; ".join(f"{k}: {v}" for k, v in (("name", brand["name"]), ("tagline", brand["tagline"]), ("website", brand["website"])) if v)
    return f"""Write one social media post for Facebook and Instagram.

Business: {about}
Topic: {topic}
Tone: {tone}
Language: {language}

Return only a JSON object with these keys:
- "headline": the main text on the image, 3 to 9 words
- "subtitle": one short supporting line, at most 12 words
- "points": exactly {slides} items{', one per carousel slide, each with "title" (2 to 6 words) and "text" (one sentence, at most 18 words)' if slides else ' (an empty list)'}
- "cta": a call to action, 2 to 5 words
- "caption": 2 to 4 short paragraphs, without hashtags
- "hashtags": 4 to {TAGS_MAX} relevant hashtags

Rules: use only facts given above. Never invent prices, discounts, dates, statistics, awards, reviews, phone numbers or guarantees.
Do not say anything about ingredients, suppliers, origin, quality rankings ("best", "freshest"), history or services unless it is stated above.
Do not use emoji or markdown in headline, subtitle, points or cta.
If {language} is not written in the Latin alphabet, write headline, subtitle, points and cta in English, and only the caption in {language}."""


def _drawable(text: str) -> str:
    """Text for the design font: symbols it lacks (such as emoji) are dropped, letters it lacks are an error."""
    text = text.translate(str.maketrans({"\u2011": "-", "\u202f": " ", "\u00a0": " "})).replace("**", "")
    missing = {c for c in text if not design._drawable(c)}
    if any(c.isalpha() for c in missing):
        raise BadAnswer("The model used letters the design font does not have.")
    return " ".join("".join(c for c in text if c not in missing).split())


def clean(raw: str, slides: int) -> dict:
    """Check a model's answer. Anything unusable is refused as a whole, never cut short."""
    try:
        d = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        out = {k: str(d.get(k) or "").strip() for k in LIMITS}
        points = [{"title": _drawable(str(p["title"])), "text": _drawable(str(p.get("text") or ""))} for p in (d.get("points") or [])][:slides]
        words = d.get("hashtags") or []
        words = words.split() if isinstance(words, str) else [str(w) for w in words]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise BadAnswer("The model did not answer in the expected form.") from None
    for k in ("headline", "subtitle", "cta"):
        out[k] = _drawable(out[k])
    if not out["headline"] or not out["caption"] or len(points) < slides or not all(p["title"] for p in points):
        raise BadAnswer("The model left something out.")
    if any(len(out[k]) > n for k, n in LIMITS.items()) or any(len(p["title"]) > TITLE_MAX or len(p["text"]) > TEXT_MAX for p in points):
        raise BadAnswer("The model wrote too much.")
    tags = list(dict.fromkeys("#" + t for w in words if (t := re.sub(r"[^\w]", "", w))))[:TAGS_MAX]
    return {**out, "points": points, "hashtags": " ".join(tags)}


class Writer:
    patience = 45.0      # seconds to wait for an earlier request to stop

    def __init__(self, transport: httpx.BaseTransport | None = None):
        # trust_env off: a proxy setting must not carry this traffic off the computer
        self.http = httpx.Client(base_url=URL, transport=transport, trust_env=False, timeout=httpx.Timeout(300, connect=3))
        self._busy, self._stop = threading.Lock(), threading.Event()

    def models(self) -> list[dict] | None:
        """Local models that can write text, smallest first. None = Ollama is not running."""
        try:
            r = self.http.get("/api/tags", timeout=4)
            r.raise_for_status()
            found = r.json().get("models") or []
        except (httpx.HTTPError, ValueError):
            return None
        keep = [{"name": m["name"], "size": m.get("size") or 0} for m in found
                if not m.get("remote_host") and not m.get("remote_model") and not m["name"].endswith("cloud")
                and "completion" in (m.get("capabilities") or ["completion"]) and not re.search("embed", m["name"])]
        return sorted(keep, key=lambda m: (bool(re.search("code", m["name"])), m["size"]))      # programming models last

    def cancel(self) -> None:
        self._stop.set()

    def write(self, model: str, brand: dict, topic: str, tone: str, slides: int, language: str) -> dict:
        self._stop.set()      # a newer request replaces one left behind, for example by a page reload
        if not self._busy.acquire(timeout=self.patience):
            raise AIError("The AI is still busy with an earlier request. Try again in a moment.")
        try:
            self._stop.clear()
            known = self.models()
            if known is None:
                raise AIError("Ollama is not running. Start it, then try again.")
            if model not in [m["name"] for m in known]:      # also keeps cloud models out
                raise AIError("Choose an installed model first.")
            prompt = _prompt(brand, topic, tone, slides, language)
            for attempt in (1, 2):
                try:
                    return clean(self._ask(model, prompt, _schema(slides)), slides)
                except BadAnswer as exc:
                    if attempt == 2:
                        raise AIError(f"{exc} Try again, or choose another model.") from None
                    prompt += f"\n\nYour previous answer was refused: {exc} Follow the instructions exactly."
        finally:
            self._busy.release()

    def _ask(self, model: str, prompt: str, schema: dict) -> str:
        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "format": schema, "stream": True,
                "think": "low" if model.startswith("gpt-oss") else False, "options": {"temperature": 0.7, "num_ctx": 4096, "num_predict": 2500}}
        text = ""
        try:
            with self.http.stream("POST", "/api/chat", json=body) as r:
                if r.status_code >= 400:
                    r.read()
                    raise AIError(f"Ollama says: {self._reason(r)}")
                for line in r.iter_lines():
                    if self._stop.is_set():
                        raise AIError("Cancelled.")      # leaving the block closes the connection
                    if not line.strip():
                        continue
                    d = json.loads(line)
                    if d.get("error"):
                        raise AIError(f"Ollama says: {str(d['error'])[:200]}")
                    text += (d.get("message") or {}).get("content") or ""
        except httpx.TimeoutException:
            raise AIError("The model took too long to answer. A smaller model is faster.") from None
        except (httpx.HTTPError, ValueError):
            raise AIError("Ollama stopped answering. Check that it is running, then try again.") from None
        return text

    @staticmethod
    def _reason(r: httpx.Response) -> str:
        try:
            return str(r.json()["error"])[:200]
        except (ValueError, KeyError, TypeError):
            return f"error {r.status_code}"
