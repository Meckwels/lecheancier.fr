"""Appel à un modèle d'IA, gratuitement via GitHub Models.

Dans GitHub Actions, le jeton GITHUB_TOKEN donne accès à GitHub Models
(permission « models: read » dans le workflow) : aucune clé à créer, rien à payer.
Si une clé ANTHROPIC_API_KEY est présente, elle est utilisée à la place.
"""
import os

import requests

GITHUB_URL = "https://models.github.ai/inference/chat/completions"
MODELE_GITHUB = os.environ.get("GITHUB_MODEL", "openai/gpt-4o-mini")


def disponible() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("GITHUB_TOKEN"))


def demander(systeme: str, message: str, max_tokens: int = 800) -> str | None:
    """Renvoie le texte de la réponse, ou None en cas d'échec."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"].strip(), "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5"), "max_tokens": max_tokens,
                  "system": systeme, "messages": [{"role": "user", "content": message}]},
            timeout=180,
        )
        if r.status_code >= 400:
            print(f"  IA (Anthropic) HTTP {r.status_code} : {r.text[:200]}")
            return None
        return "".join(b.get("text", "") for b in r.json().get("content", []))

    jeton = os.environ.get("GITHUB_TOKEN")
    if not jeton:
        return None
    messages = [{"role": "system", "content": systeme}, {"role": "user", "content": message}]
    essais = [
        (GITHUB_URL, MODELE_GITHUB, {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}),
        ("https://models.inference.ai.azure.com/chat/completions", MODELE_GITHUB.split("/")[-1], {"Accept": "application/json"}),
    ]
    for url, modele, entetes in essais:
        try:
            r = requests.post(
                url,
                headers={"Authorization": f"Bearer {jeton}", "Content-Type": "application/json", **entetes},
                json={"model": modele, "max_tokens": max_tokens, "temperature": 0, "messages": messages},
                timeout=180,
            )
        except requests.RequestException as e:
            print(f"  IA ({url}) injoignable : {e}")
            continue
        if r.status_code >= 400:
            print(f"  IA ({url}) HTTP {r.status_code} : {r.text[:200]}")
            continue
        try:
            return r.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError):
            print(f"  IA ({url}) réponse inattendue (HTTP {r.status_code}, {r.headers.get('content-type')}) : {r.text[:200]}")
    return None
