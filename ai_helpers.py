# -*- coding: utf-8 -*-
"""
Hugging Face Inference API – pénzügyi tranzakció kategória-besorolás.

Használat: HUGGINGFACE_API_TOKEN környezeti változó szükséges.
Kísérleti funkció. Lásd: README.md
"""
import os
import re

HF_API_URL = "https://api-inference.huggingface.co/models/mistralai/Mistral-7B-Instruct-v0.2"
# Alternatíva (ha Mistral nincs): "google/flan-t5-large" vagy "HuggingFaceH4/zephyr-7b-beta"


def ai_suggest_category(tranzakcio_szoveg: str, kategoria_lista: list) -> str | None:
    """
    AI javaslat kategóriára a tranzakció megjegyzése alapján.

    Args:
        tranzakcio_szoveg: pl. "WOLT MAGYARORSZAG"
        kategoria_lista: pl. ["Rezsi", "Bevásárlás", "Étterem/Rendelés", ...]

    Returns:
        A javasolt kategória neve, vagy None hiba esetén.
    """
    token = os.environ.get("HUGGINGFACE_API_TOKEN") or os.environ.get("HF_TOKEN")
    if not token:
        return None

    kat_str = ", ".join(kategoria_lista)
    prompt = (
        f"Te egy pénzügyi asszisztens vagy. Melyik kategóriába tartozik ez a tranzakció: "
        f"'{tranzakcio_szoveg}'? Választható kategóriák: [{kat_str}]. "
        "Csak a kategória nevét írd le, semmi mást!"
    )

    try:
        import requests
        resp = requests.post(
            HF_API_URL,
            headers={"Authorization": f"Bearer {token}"},
            json={
                "inputs": prompt,
                "parameters": {"max_new_tokens": 30, "temperature": 0.1},
            },
            timeout=60,
        )
        if resp.status_code != 200:
            return None

        data = resp.json()
        if isinstance(data, list):
            text = data[0].get("generated_text", "") if data else ""
        elif isinstance(data, dict):
            text = data.get("generated_text", "") or data.get("error", "")
        else:
            text = str(data)

        # Kivonjuk a választ: csak a kategória nevét
        result = _extract_category_from_response(text, kategoria_lista)
        return result
    except Exception:
        return None


def _extract_category_from_response(text: str, kategoria_lista: list) -> str | None:
    """A válasz szövegből kategória nevét próbálja kinyerni."""
    if not text or not kategoria_lista:
        return None

    text_clean = text.strip().split("\n")[0]
    text_lower = text_clean.lower()

    # Pontos egyezés
    for k in kategoria_lista:
        if k.lower() in text_lower or text_lower.endswith(k.lower()):
            return k

    # Részleges egyezés (pl. "Étterem/Rendelés" -> "Étterem/Rendelés")
    for k in kategoria_lista:
        if k.lower() in text_lower:
            return k

    # Utolsó szó/szavak (az AI gyakran csak a nevet írja)
    words = re.split(r"[\s,\.]+", text_clean)
    for w in reversed(words):
        w = w.strip("'\"")
        for k in kategoria_lista:
            if k.lower() == w.lower():
                return k

    return None

def ai_ocr_bevasarlo(image_bytes: bytes) -> list:
    """
    Kép alapján elkészíti a bevásárlólistát. Ha van HuggingFace token, használható
    VLM modell (pl. llava) vagy OCR API (pl. DONUT). Ideiglenesen, mivel az API
    képekre limitált lehet, használunk egy alap Pytesseract fallbacket.
    """
    import base64
    from io import BytesIO
    from PIL import Image

    tetelek = []
    token = os.environ.get("HUGGINGFACE_API_TOKEN") or os.environ.get("HF_TOKEN")

    # 1. Próba: HuggingFace LLAVA (Vision Language Model) a bevásárlólistához
    if token:
        try:
            import requests
            b64_img = base64.b64encode(image_bytes).decode("utf-8")
            # Használjuk a moondream vagy imp-v1-3b-v0 modellt (elég kis méretű és intelligens)
            url = "https://api-inference.huggingface.co/models/vikhyatk/moondream2"

            prompt = "Question: Milyen bevásárló lista tételek láthatók ezen a képen? Sorold fel őket soronként, pontos vesszők nélkül! Answer:"

            payload = {
                "inputs": {
                    "image": b64_img,
                    "prompt": prompt
                },
                "parameters": {"max_new_tokens": 100}
            }

            resp = requests.post(url, headers={"Authorization": f"Bearer {token}"}, json=payload, timeout=60)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and len(data) > 0:
                    text_out = data[0].get("generated_text", "")
                    # A model általában az Answer: után válaszol, vagy csak felsorol.
                    lines = [ln.strip() for ln in text_out.replace(prompt, '').split("\n") if ln.strip()]
                    for item in lines:
                        # Tisztítás
                        tiszta = re.sub(r'^[-\*\d\.]+\s*', '', item).capitalize()
                        if len(tiszta) > 1 and tiszta not in tetelek:
                            tetelek.append(tiszta[:50])
                    if tetelek:
                        return tetelek
        except Exception:
            pass # Folytatás a fallbackkel

    # 2. Próba: Pytesseract fallback (nem garantált kézírásra, de alapvetően működik nyomtatott listákra)
    try:
        import pytesseract
        img = Image.open(BytesIO(image_bytes))
        # Kép optimalizálása (fekete-fehér)
        img = img.convert("L")
        text = pytesseract.image_to_string(img, lang="hun")

        lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
        for ln in lines:
            tiszta = re.sub(r'^[-\*\d\.]+\s*', '', ln).capitalize()
            # Kiszűrünk minden furcsa vagy túl rövid szöveget
            if len(tiszta) > 2 and len(tiszta) < 50 and not tiszta.isdigit():
                tetelek.append(tiszta)
    except Exception:
        pass

    return tetelek
