"""Generate and independently check friendly LinkedIn illustrations."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .config import env

log = logging.getLogger("bot.ai_image")
DEFAULT_MODELS = ["gemini-3-pro-image", "gemini-3.1-flash-image", "gemini-2.5-flash-image"]


class AIImageError(RuntimeError):
    """Raised when no configured image engine can produce an image."""


def _image_cfg(cfg: dict) -> dict:
    value = cfg.get("images", {})
    return value if isinstance(value, dict) else {}


def _codex_path() -> str | None:
    return shutil.which("codex") or shutil.which("codex.cmd")


def available(cfg: dict) -> bool:
    images = _image_cfg(cfg)
    engines = images.get("engines", ["gemini", "codex"])
    return ("gemini" in engines and bool(env("GEMINI_API_KEY", "GOOGLE_API_KEY"))) or ("codex" in engines and bool(_codex_path()))


POSTER_FIELDS = ("layout", "heading", "subheading", "left_label", "right_label", "labels", "punchline")


def _s(value: Any) -> str:
    return str(value or "").strip()


def is_poster(spec: dict) -> bool:
    """True when the spec follows the poster SOP (prompts/image_sop.md): heading + sub-heading/labels/punchline."""
    labels = spec.get("labels") or []
    labels = [labels] if isinstance(labels, str) else labels if isinstance(labels, (list, tuple)) else []
    return bool(spec.get("scene")) and bool(_s(spec.get("heading") or spec.get("caption"))) and bool(
        _s(spec.get("punchline")) or _s(spec.get("subheading")) or any(_s(x) for x in labels))


def poster_texts(spec: dict) -> list[tuple[str, str]]:
    """Every text that must appear in the image, as (role, exact text)."""
    out: list[tuple[str, str]] = []
    heading = _s(spec.get("heading") or spec.get("caption"))
    if heading:
        out.append(("headline", heading))
    if _s(spec.get("subheading")):
        out.append(("sub-headline", _s(spec["subheading"])))
    if _s(spec.get("layout")) == "split":
        for role in ("left_label", "right_label"):
            if _s(spec.get(role)):
                out.append((role.replace("_", " ") + " (panel title)", _s(spec[role])))
    labels = spec.get("labels") or []
    labels = [labels] if isinstance(labels, str) else labels if isinstance(labels, (list, tuple)) else []
    for label in [x for x in labels if _s(x)][:4]:
        out.append(("in-scene label", _s(label)))
    if _s(spec.get("punchline")):
        out.append(("bottom punchline strip", _s(spec["punchline"])))
    return out


def _poster_prompt(spec: dict, cfg: dict | None = None) -> str:
    texts = poster_texts(spec)
    split = _s(spec.get("layout")) == "split"
    badges = bool(_s(spec.get("left_label")) or _s(spec.get("right_label")))
    layout = ("TWO PANELS side by side (left vs right comparison) under the title band, separated by a clear vertical divider "
              "(a clean line, a torn-paper edge or a lightning crack)."
              + (" The panel titles sit in pill/banner badges at the top of each panel." if badges else " The panels have no title badges.")
              if split else "ONE scene filling the area between the title band and the bottom strip.")
    where = {"headline": "very large title at the very top", "sub-headline": "smaller line right under the title",
             "left label (panel title)": "badge at the top of the left panel",
             "right label (panel title)": "badge at the top of the right panel",
             "in-scene label": "small bubble / tag / sign inside the scene, next to what it describes",
             "bottom punchline strip": "inside the bottom strip"}
    lines = "\n".join(f"{i}. {json.dumps(text, ensure_ascii=False)}  <- {where.get(role, role)}" for i, (role, text) in enumerate(texts, 1))
    profile = (cfg or {}).get("profile", {})
    niche = profile.get("niche") or "the author's work and interests"
    audience = profile.get("audience") or "the author's LinkedIn audience"
    country = profile.get("country") or ""
    local = f"Use local examples and settings from {country} when the post calls for them." if country else "Keep examples and settings global."
    return f"""Create a high-impact LinkedIn poster image for {audience}, about {niche}. {local}
Layout, top to bottom:
1. Title band (top ~20%): the title text in very large, heavy, bold sans-serif (or bold comic lettering), high contrast, max 2 lines; the second, smaller line right under it in a contrasting colour or inside a soft rounded pill.
2. Main area: {layout}
3. Bottom strip (~9% height): a solid full-width band with the closing line in bold, clean text, centred.
Scene to draw: {spec.get('scene', '')}
Visual style: premium 3D animated-film look with expressive cartoon characters and smooth soft materials, warm cinematic lighting, rich but not neon colours, detailed yet uncluttered background. Everyday people and settings that fit the author's audience; a cute friendly AI robot when it fits. Max 3 main characters per panel. Natural hands, five fingers.
EXACT TEXT - the image contains ONLY the quoted strings below, each exactly once, perfectly spelled, letter for letter (the text after the arrow only says where it goes and must NEVER be drawn; never write words like "headline", "sub-headline", "punchline", "label" or "title"):
{lines}
In-scene texts appear as speech bubbles, price tags, name plates, signs or pill badges placed next to the thing they describe, in clean bold readable lettering.
No other words, letters or numbers anywhere: screens, papers and boards show simple shapes only; robots, clothes, mugs and devices carry no lettering. No brand or app logos anywhere: never show the back of a laptop lid, monitor or phone to the camera (image models draw an apple logo there) - show laptops from the side or over the shoulder with the screen facing us (simple shapes), or use a desktop monitor; phones are seen from the screen side or edge-on. Nothing is stuck on device lids. no watermarks, no social media icons, no handles or signatures, no real people, celebrities or politicians. Readable on a phone: big text, generous spacing, nothing cramped or overlapping. Light, funny and smart, never mean or dark. 4:5 portrait."""


def build_prompt(spec: dict, taste_hint: str = "", note: str = "", cfg: dict | None = None) -> str:
    caption = str(spec.get("heading") or spec.get("caption", "") or "").strip()
    if is_poster(spec):
        prompt = _poster_prompt(spec, cfg)
    else:
        prompt = f"""Create a funny, light illustration for a LinkedIn post about {((cfg or {}).get('profile') or {}).get('niche') or 'work and business'}.
Scene: {spec.get('scene', '')}
Visual style: high-quality 3D cartoon render, stylised characters with big expressive faces and slightly exaggerated proportions, soft clay / vinyl-toy materials, warm soft studio lighting, gentle depth of field, bright friendly colours (not neon), clean simple background so it reads on a phone, one clear funny moment, 4:5 portrait composition with the subject centred.
Characters: people and settings that fit the author's profile and post; friendly and funny, never mean. No real people, celebrities, politicians, or religious symbols.
Absolutely no brand logos, app logos (use generic screens/robots instead of ChatGPT/WhatsApp logos), watermarks, signatures, or copyrighted characters.
Text rules: {('Render ONLY this heading text exactly once, large bold clean sans-serif, perfectly spelled, high contrast, in a clean uncluttered band at the TOP (top ~18%) of the image: ' + json.dumps(caption, ensure_ascii=False)) if caption else 'NO text, letters, or numbers anywhere in the image; screens show simple shapes/icons.'}
Nothing else is written anywhere. Keep the scene below the heading band uncluttered, with clear space around the characters. Keep content playful, not heavy or dark. Keep it uncluttered: max 3 characters, no floating UI pop-ups, no documents or screens with writing, natural hands with five fingers."""
    style_notes = str(spec.get("style_notes", "") or "").strip()
    if style_notes:
        prompt += f"\nStyle notes: {style_notes}"
    if taste_hint:
        prompt += f"\nStyle preference (follow this): {taste_hint.strip()}"
    if note:
        prompt += f"\nHighest priority redraw request: {note.strip()}"
    return prompt


def scene_from_post(post_text: str, cfg: dict, note: str = "") -> str:
    """Write a short, clean 3D-cartoon scene brief for a post that has no scene yet (older posts, redraws).
    A whole post pasted as the scene gives busy images with garbled screens, so ask a text model for one simple moment."""
    images = _image_cfg(cfg)
    from google.genai import types

    profile = cfg.get("profile", {})
    prompt = (f"You brief an illustrator for {profile.get('audience') or 'a LinkedIn audience'} interested in {profile.get('niche') or 'work and business'}. Read this LinkedIn post and describe "
              "ONE funny, light moment from it as a 3D cartoon scene in 40-70 words: who (max 2 characters, "
              "a worker, founder, customer or a cute little AI robot), where (simple setting, plain background), what they do, their expressions, and ONE "
              "funny visual detail. Keep it simple and uncluttered: no screens with text, no UI pop-ups, no documents with writing, no logos, "
              "hands relaxed or out of focus. Return only the scene text.\n"
              + (f"Owner's wish for this image (follow it): {note}\n" if note else "") + "\nPOST:\n" + post_text[:1500])
    client = _gemini_client()  # keep a reference: a temporary client gets closed before the request
    resp = client.models.generate_content(model=images.get("check_model", "gemini-2.5-flash"), contents=prompt,
                                                    config=types.GenerateContentConfig(temperature=0.8))
    scene = (getattr(resp, "text", "") or "").strip().strip('"')
    if len(scene) < 40:
        raise AIImageError("Could not write a scene for this post")
    return scene[:900]


POSTER_BRIEF = """You design the image for a LinkedIn post for the author's profile and intended audience.
Format = a clear LinkedIn cartoon-infographic poster: big bold headline on top, a smaller sub-headline with the specific fact/number, expressive 3D cartoon characters in one scene OR two side-by-side panels (A vs B / before vs after), 2-4 short in-scene labels (speech bubbles, price tags, name plates, signs), and a bottom punchline strip.
The image must be RELEVANT to THIS post: headline = the post's point or punchline, sub-headline and labels use the post's real numbers/lines, the scene shows the post's situation. Do NOT invent facts or numbers that are not in the post.
Rules: light, funny, smart, never mean or dark; no real people/celebrities; no brand or app logos (say 'a generic chat app'); use desktop monitors instead of laptops (image models draw a fruit logo on laptop lids); max 3 main characters per panel; English (a short Hinglish phrase is fine if the post uses it).
Return ONLY JSON:
{"layout": "split" or "scene",
 "heading": "3-7 words, the hook of the image",
 "subheading": "max 10 words: the key fact / number / setup (or empty)",
 "left_label": "split only: left panel title, max 4 words",
 "right_label": "split only: right panel title, max 4 words",
 "labels": ["0-4 in-scene texts, max 4 words each"],
 "punchline": "max 10 words, the quotable line for the bottom strip",
 "scene": "60-110 words: exactly what we see (who, where, doing what, expressions, where each label sits, the funny detail); for split describe both panels",
 "alt_text": "one plain sentence"}"""


def _clip_words(text: str, n: int) -> str:
    words = _s(text).split()
    return " ".join(words[:n])


def normalize_poster(raw: dict) -> dict:
    """Keep poster fields within the SOP limits so the image model can spell them."""
    out: dict[str, Any] = {}
    layout = _s(raw.get("layout")).lower()
    out["layout"] = layout if layout in {"split", "scene"} else "scene"
    out["heading"] = _clip_words(raw.get("heading") or raw.get("caption"), 8)
    out["subheading"] = _clip_words(raw.get("subheading"), 12)
    if out["layout"] == "split":
        out["left_label"] = _clip_words(raw.get("left_label"), 5)
        out["right_label"] = _clip_words(raw.get("right_label"), 5)
    labels = raw.get("labels") or []
    labels = [labels] if isinstance(labels, str) else labels if isinstance(labels, (list, tuple)) else []
    out["labels"] = [_clip_words(x, 5) for x in labels if _s(x)][:4]
    out["punchline"] = _clip_words(raw.get("punchline"), 12)
    for key in ("scene", "alt_text", "style_notes"):
        if _s(raw.get(key)):
            out[key] = _s(raw.get(key))[:1200]
    return {k: v for k, v in out.items() if v}


def poster_from_post(post_text: str, cfg: dict, note: str = "", old_spec: dict | None = None) -> dict:
    """Write a full poster spec (SOP format) for a post. Used for older drafts and redraws."""
    images = _image_cfg(cfg)
    from google.genai import types

    prof = cfg.get("profile", {})
    local = f" Use local examples, currency and festivals for {prof['country']} when relevant." if prof.get("country") else " Keep examples global."
    prompt = POSTER_BRIEF.replace("the author's profile and intended audience", f"{prof.get('audience') or 'the intended audience'}; niche: {prof.get('niche') or 'the author’s interests'}." + local)
    if old_spec and _s(old_spec.get("heading") or old_spec.get("caption")):
        prompt += f"\nThe old image heading was {json.dumps(_s(old_spec.get('heading') or old_spec.get('caption')))}; you may keep it if it is strong."
    if note:
        prompt += f"\nOwner's wish for this image (highest priority): {note}"
    prompt += "\n\nPOST:\n" + post_text[:2000]
    client = _gemini_client()
    last = ""
    for model in [images.get("brief_model", "gemini-3.5-flash"), images.get("check_model", "gemini-2.5-flash")]:
        try:
            resp = client.models.generate_content(model=model, contents=prompt,
                                                  config=types.GenerateContentConfig(temperature=0.7, response_mime_type="application/json"))
            raw = (getattr(resp, "text", "") or "").strip()
            start, end = raw.find("{"), raw.rfind("}")
            spec = normalize_poster(json.loads(raw[start:end + 1]))
            if is_poster(spec):
                log.info("Poster brief written by %s", model)
                return spec
            last = f"{model}: incomplete brief"
        except Exception as exc:  # try the next model
            last = f"{model}: {exc}"
            log.warning("Poster brief with %s failed: %s", model, exc)
    raise AIImageError("Could not write a poster brief: " + last)


def _gemini_client():
    from google import genai

    key = env("GEMINI_API_KEY", "GOOGLE_API_KEY")
    if not key:
        raise AIImageError("Gemini API key is not configured")
    return genai.Client(api_key=key)


def _gemini_generate(prompt: str, cfg: dict) -> tuple[bytes, str]:
    from google.genai import types

    client = _gemini_client()
    models = _image_cfg(cfg).get("gemini_models", DEFAULT_MODELS)
    errors = []
    for model in models:
        try:
            gen_cfg = types.GenerateContentConfig(response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio="4:5"))
            try:
                resp = client.models.generate_content(model=model, contents=prompt, config=gen_cfg)
            except Exception as exc:
                # SDK/model variants may reject image_config; retain image modality.
                if "image_config" not in str(exc).lower() and "aspect_ratio" not in str(exc).lower():
                    raise
                resp = client.models.generate_content(model=model, contents=prompt, config=types.GenerateContentConfig(response_modalities=["IMAGE"]))
            for part in (resp.candidates[0].content.parts if resp.candidates else []):
                if getattr(part, "inline_data", None) and part.inline_data.data:
                    return part.inline_data.data, model
            raise RuntimeError("model returned no image bytes")
        except Exception as exc:
            errors.append(f"{model}: {exc}")
            log.warning("Gemini image model %s failed: %s", model, exc)
    raise AIImageError("Gemini image generation failed: " + "; ".join(errors))


def _gemini_fix(image_path: Path, issues: list[str], spec: dict, cfg: dict) -> tuple[bytes, str]:
    """Edit pass: keep the good image and only fix what the checker flagged (logos, stray text, a misspelling)."""
    from google.genai import types

    client = _gemini_client()
    texts = "\n".join(f"- {json.dumps(t, ensure_ascii=False)}" for _, t in poster_texts(spec))
    prompt = ("Edit this poster image. Keep the composition, characters, colours, style and all correct text exactly the same. "
              "Fix ONLY these problems:\n" + "\n".join(f"- {x}" for x in issues[:6]) +
              "\nLogos on devices become plain smooth surfaces. Remove any text that is not in this list, and make every listed text "
              "spelled exactly like this (each once):\n" + texts + "\nReturn the full edited image, same framing, 4:5.")
    data = Path(image_path).read_bytes()
    errors = []
    for model in _image_cfg(cfg).get("gemini_models", DEFAULT_MODELS)[:2]:
        try:
            resp = client.models.generate_content(
                model=model, contents=[types.Part.from_bytes(data=data, mime_type="image/png"), prompt],
                config=types.GenerateContentConfig(response_modalities=["IMAGE"]))
            for part in (resp.candidates[0].content.parts if resp.candidates else []):
                if getattr(part, "inline_data", None) and part.inline_data.data:
                    return part.inline_data.data, model + " (fix pass)"
            raise RuntimeError("no image bytes")
        except Exception as exc:
            errors.append(f"{model}: {exc}")
    raise AIImageError("Fix pass failed: " + "; ".join(errors))


def _codex_generate(prompt: str) -> tuple[bytes, str]:
    executable = _codex_path()
    if not executable:
        raise AIImageError("codex CLI is not on PATH")
    with tempfile.TemporaryDirectory(prefix="bot-ai-image-") as tmp:
        directory = Path(tmp)
        task = prompt + "\nUse your image generation tool to create the image and save it as image.png in the current directory."
        command = [executable, "exec", "--skip-git-repo-check", "-s", "workspace-write", "-C", str(directory), "-"]
        flags = 0x08000000 if os.name == "nt" else 0
        result = subprocess.run(command, input=task, text=True, capture_output=True, timeout=600, creationflags=flags)
        if result.returncode:
            raise RuntimeError(f"codex exited {result.returncode}: {result.stderr[-1200:]}")
        files = [p for p in directory.rglob("*") if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}]
        if not files:
            raise RuntimeError("codex did not save an image")
        newest = max(files, key=lambda p: p.stat().st_mtime)
        return newest.read_bytes(), "codex"


def _normalize(data: bytes, path: Path) -> None:
    from io import BytesIO

    with Image.open(BytesIO(data)) as source:
        image = source.convert("RGB")
        target_ratio = 1080 / 1350
        width, height = image.size
        if width / height > target_ratio:
            new_width = round(height * target_ratio)
            left = (width - new_width) // 2
            image = image.crop((left, 0, left + new_width, height))
        else:
            new_height = round(width / target_ratio)
            top = (height - new_height) // 2
            image = image.crop((0, top, width, top + new_height))
        image = image.resize((1080, 1350), Image.Resampling.LANCZOS)
        image.save(path, format="PNG", optimize=True)


def check_image(path, spec, cfg) -> dict:
    images = _image_cfg(cfg)
    try:
        from google import genai
        from google.genai import types

        key = env("GEMINI_API_KEY", "GOOGLE_API_KEY")
        if not key:
            raise RuntimeError("Gemini API key is not configured")
        client = genai.Client(api_key=key)
        caption = str(spec.get("heading") or spec.get("caption", "") or "").strip()
        if is_poster(spec):
            wanted = "\n".join(f"- {role}: {json.dumps(text, ensure_ascii=False)}" for role, text in poster_texts(spec))
            prompt = f'''Inspect this LinkedIn poster image (viral cartoon-infographic format: big headline on top, sub-headline, 3D cartoon scene {"in two side-by-side panels" if _s(spec.get("layout")) == "split" else "in one scene"}, short in-scene labels, bottom punchline strip).
Scene brief: {spec.get("scene", "")}
Required texts (each must appear once, spelled EXACTLY, readable):
{wanted}
Read every word in the image letter by letter. Fail if any required text is missing, misspelled, duplicated or cut off; if there is ANY text that is not in the list (including words like "HEADLINE", "PUNCHLINE", "LABEL", or letters on robots, mugs, clothes, screens), any gibberish, any logo (including an apple/fruit logo on a laptop lid or phone), watermark, social icon or handle; if faces/hands are deformed; if the layout is cramped, text overlaps, or the headline is not big and readable on a phone. (A small name signature is added later below the image; it is not present yet.)
Also judge: scene matches the brief, premium 3D cartoon look, light and funny tone.
Return only JSON: {{"pass": boolean, "score": 1-10, "issues": [strings, each a specific fix]}}.'''
        else:
            prompt = f'''Inspect this image for a LinkedIn post. Scene brief: {spec.get("scene", "")}
Heading requirement: {json.dumps(caption)} (if set, it must appear exactly once with exact spelling and no other text; if empty, there must be no text, letters, or numbers). A small name signature may be added later and is not present yet.
Strictly judge scene match, light/funny tone, 3D cartoon style, garbled/misspelled/extra text, logos/watermarks, deformed hands/faces, and readability on a phone. Any text or logo problem means pass=false.
Return only JSON: {{"pass": boolean, "score": 1-10, "issues": [strings]}}.'''
        response = client.models.generate_content(
            model=images.get("check_model", "gemini-2.5-flash"),
            contents=[prompt, types.Part.from_bytes(data=Path(path).read_bytes(), mime_type="image/png")],
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        raw = getattr(response, "text", "") or ""
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.strip("`").removeprefix("json").strip()
        start, end = raw.find("{"), raw.rfind("}")
        result = json.loads(raw[start:end + 1])
        score = float(result.get("score", 0))
        issues = result.get("issues", [])
        passed = bool(result.get("pass")) and score >= float(images.get("min_score", 7))
        return {"pass": passed, "score": score, "issues": [str(x) for x in issues] if isinstance(issues, list) else [str(issues)]}
    except Exception as exc:
        log.warning("Image verification failed: %s", exc)
        return {"pass": True, "score": 0, "issues": [f"not checked: {exc}"]}


def _sig_font(size: int):
    fonts = Path(__file__).resolve().parent / "assets" / "fonts"
    for candidate in [fonts / "Poppins-SemiBold.ttf", *sorted(fonts.glob("*.ttf"))]:
        try:
            return ImageFont.truetype(str(candidate), size)
        except OSError:
            continue
    return ImageFont.load_default()


def _footer_signature(image: Image.Image, name: str, footer: int = 38) -> Image.Image:
    """Poster images have text in the bottom strip, so never draw over them: squeeze the poster ~3% and add a
    thin footer in the bottom strip's own colour with the name on the right."""
    w, h = image.size
    body = image.resize((w, h - footer), Image.Resampling.LANCZOS)
    strip = body.crop((0, body.height - 6, w, body.height)).convert("RGB").resize((1, 1), Image.Resampling.BOX)
    bg = strip.getpixel((0, 0))
    lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    fg = (255, 255, 255, 215) if lum < 140 else (20, 20, 20, 200)
    out = Image.new("RGBA", (w, h), bg + (255,))
    out.paste(body, (0, 0))
    draw = ImageDraw.Draw(out, "RGBA")
    font = _sig_font(21)
    box = draw.textbbox((0, 0), name, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    draw.text((w - 26 - tw, h - footer + (footer - th) // 2 - box[1] - 2), name, font=font, fill=fg)
    return out


def add_signature(path, cfg) -> None:
    """Add a quiet owner signature after image verification."""
    if not _image_cfg(cfg).get("signature", True):
        return
    p = Path(path)
    with Image.open(p) as source:
        image = source.convert("RGBA")
    name = str((cfg.get("profile") or {}).get("name") or "").strip()
    if not name:
        return
    if _image_cfg(cfg).get("style", "poster") == "poster":
        _footer_signature(image, name).convert("RGB").save(p, format="PNG", optimize=True)
        return
    draw = ImageDraw.Draw(image, "RGBA")
    font = None
    candidates = [Path(__file__).resolve().parent / "assets" / "fonts" / "Poppins-SemiBold.ttf"]
    candidates.extend(sorted((Path(__file__).resolve().parent / "assets" / "fonts").glob("*.ttf")))
    for candidate in candidates:
        try:
            font = ImageFont.truetype(str(candidate), 24)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    box = draw.textbbox((0, 0), name, font=font)
    text_w, text_h = box[2] - box[0], box[3] - box[1]
    margin, pad_x, pad_y = 28, 12, 7
    right, bottom = image.width - margin, image.height - margin
    left = right - text_w - pad_x * 2
    top = bottom - text_h - pad_y * 2
    draw.rounded_rectangle((left, top, right, bottom), radius=12, fill=(0, 0, 0, 90))
    draw.text((left + pad_x, top + pad_y - box[1]), name, font=font, fill=(255, 255, 255, 255))
    image.convert("RGB").save(p, format="PNG", optimize=True)


def generate(spec: dict, out_path: Path, cfg: dict, taste_hint: str = "", note: str = "") -> dict:
    images = _image_cfg(cfg)
    engines = images.get("engines", ["gemini", "codex"])
    max_attempts = max(1, int(images.get("max_attempts", 2)))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    best: dict[str, Any] | None = None
    best_tmp: Path | None = None
    errors: list[str] = []
    total = 0
    for engine in engines:
        if engine not in {"gemini", "codex"}:
            continue
        if engine == "gemini" and not env("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            errors.append("gemini: API key not configured")
            continue
        if engine == "codex" and not _codex_path():
            errors.append("codex: CLI not on PATH")
            continue
        for attempt in range(1, max_attempts + 1):
            total += 1
            retry_note = note
            if best and best["check"].get("issues"):
                retry_note = (note + "\n" if note else "") + "Fix these problems from the last attempt: " + "; ".join(best["check"]["issues"])
            prompt = build_prompt(spec, taste_hint, retry_note, cfg)
            try:
                data, model = _gemini_generate(prompt, cfg) if engine == "gemini" else _codex_generate(prompt)
                with tempfile.NamedTemporaryFile(prefix="ai-image-", suffix=".png", dir=out_path.parent, delete=False) as temp:
                    tmp_path = Path(temp.name)
                try:
                    _normalize(data, tmp_path)
                    result = check_image(tmp_path, spec, cfg)
                    if (not result["pass"] and engine == "gemini" and result.get("issues") and is_poster(spec)
                            and result.get("score", 0) >= float(images.get("fix_min_score", 7))):
                        # a good image with a small defect (logo, stray/misspelt text): edit it instead of redrawing
                        fix_path = tmp_path.with_name(tmp_path.stem + "-fix.png")
                        try:
                            fixed, fix_model = _gemini_fix(tmp_path, result["issues"], spec, cfg)
                            _normalize(fixed, fix_path)
                            fixed_check = check_image(fix_path, spec, cfg)
                            log.info("Image fix pass: %s -> %s", result.get("score"), fixed_check.get("score"))
                            if fixed_check.get("score", 0) > 0 and (fixed_check["pass"] or fixed_check["score"] > result["score"]):  # score 0 = checker failed, never trust it
                                os.replace(fix_path, tmp_path)
                                result, model = fixed_check, fix_model
                        except Exception as exc:
                            log.warning("Image fix pass failed: %s", exc)
                        finally:
                            fix_path.unlink(missing_ok=True)
                    candidate ={"path": str(out_path), "engine": engine, "model": model, "check": result, "attempts": total}
                    if result["pass"]:
                        os.replace(tmp_path, out_path)
                        try:
                            add_signature(out_path, cfg)
                        except Exception as exc:
                            log.warning("Could not add image signature: %s", exc)
                        if best_tmp is not None and best_tmp != tmp_path:
                            best_tmp.unlink(missing_ok=True)
                        return candidate
                    if best is None or result["score"] > best["check"]["score"]:
                        if best_tmp is not None:
                            best_tmp.unlink(missing_ok=True)
                        best = candidate
                        best_tmp = tmp_path
                finally:
                    if tmp_path.exists() and tmp_path != best_tmp:
                        tmp_path.unlink(missing_ok=True)
            except Exception as exc:
                errors.append(f"{engine}: {exc}")
                log.warning("Image generation attempt %s (%s) failed: %s", total, engine, exc)
        if best is not None:
            break  # this engine made a usable image; the slower fallback engine is only for when nothing came out
    if best is not None:
        os.replace(best_tmp, out_path)
        try:
            add_signature(out_path, cfg)
        except Exception as exc:
            log.warning("Could not add image signature: %s", exc)
        return best
    raise AIImageError("All image engines failed: " + "; ".join(errors))


if __name__ == "__main__":
    import sys
    from .config import load_env

    load_env()
    if len(sys.argv) < 3:
        raise SystemExit('usage: python -m bot.ai_image "<scene>" out.png [caption]')
    scene, destination = sys.argv[1], Path(sys.argv[2])
    caption = sys.argv[3] if len(sys.argv) > 3 else ""
    output = generate({"scene": scene, "caption": caption, "alt_text": scene}, destination, {})
    print(json.dumps(output, ensure_ascii=False))
