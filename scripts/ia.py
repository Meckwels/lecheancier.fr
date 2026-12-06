"""Appel facultatif à un modèle d'IA (Claude), uniquement si une clé ANTHROPIC_API_KEY
est fournie. Sans clé, rien n'est appelé et le site fonctionne normalement :
les résumés reprennent alors la notice officielle des décrets."""
import os

import requests


def disponible() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def demander(systeme: str, message: str, max_tokens: int = 800) -> str | None:
    if not disponible():
        return None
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
