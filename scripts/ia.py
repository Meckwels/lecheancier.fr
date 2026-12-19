"""Appel à un modèle d'IA, gratuit par défaut.

1. GitHub Models (gratuit) : utilisé automatiquement dans GitHub Actions grâce au
   jeton GITHUB_TOKEN (le workflow doit déclarer « permissions: models: read »).
2. Claude, seulement si une clé ANTHROPIC_API_KEY est fournie (facultatif).
Sans aucun des deux, rien n'est appelé et le site fonctionne quand même.
"""
import json
import os
import re
import time

import requests

GITHUB_URL = "https://models.github.ai/inference/chat/completions"
GITHUB_MODELES = [m.strip() for m in os.environ.get("GITHUB_MODELS_MODEL", "openai/gpt-4.1,openai/gpt-4.1-mini").split(",") if m.strip()]


def disponible() -> bool:
    return bool(os.environ.get("GITHUB_TOKEN") or os.environ.get("ANTHROPIC_API_KEY"))


def _github(systeme: str, message: str, max_tokens: int) -> str | None:
    for modele in GITHUB_MODELES:
        for essai in range(3):
            r = requests.post(
                GITHUB_URL,
                headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN'].strip()}",
                         "Content-Type": "application/json", "Accept": "application/json"},
                json={"model": modele, "max_tokens": max_tokens, "temperature": 0,
                      "messages": [{"role": "system", "content": systeme}, {"role": "user", "content": message}]},
                timeout=180,
            )
            if r.status_code == 429 and essai < 2:  # quota gratuit : on patiente un peu
                time.sleep(int(r.headers.get("retry-after", "20") or 20) + 1)
                continue
            if r.status_code >= 400:
                print(f"  IA ({modele}) HTTP {r.status_code} : {r.text[:200]}")
                break
            try:
                contenu = r.json()["choices"][0]["message"]["content"]
            except (KeyError, IndexError, ValueError, TypeError):
                contenu = None
            if contenu:
                return contenu
            print(f"  IA ({modele}) : réponse inattendue : {r.text[:300]}")
            break
    return None


def _anthropic(systeme: str, message: str, max_tokens: int) -> str | None:
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"].strip(), "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5"), "max_tokens": max_tokens,
              "system": systeme, "messages": [{"role": "user", "content": message}]},
        timeout=180,
    )
    if r.status_code >= 400:
        print(f"  IA HTTP {r.status_code} : {r.text[:200]}")
        return None
    return "".join(b.get("text", "") for b in r.json().get("content", []))


def demander(systeme: str, message: str, max_tokens: int = 800) -> str | None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        rep = _anthropic(systeme, message, max_tokens)
        if rep:
            return rep
    if os.environ.get("GITHUB_TOKEN"):
        return _github(systeme, message, max_tokens)
    return None


def demander_json(systeme: str, message: str, max_tokens: int = 2000):
    """Renvoie la réponse décodée en JSON (objet ou liste), ou None."""
    rep = demander(systeme, message, max_tokens)
    if not rep:
        return None
    rep = re.sub(r"^```(?:json)?\s*|\s*```$", "", rep.strip())
    for debut, fin in (("{", "}"), ("[", "]")):
        i, j = rep.find(debut), rep.rfind(fin)
        if i != -1 and j > i:
            try:
                return json.loads(rep[i:j + 1])
            except ValueError:
                continue
    print("  IA : réponse non JSON ignorée.")
    return None
