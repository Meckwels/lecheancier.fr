"""Appel à un modèle d'IA, gratuit par défaut.

1. Cloudflare Workers AI (offre gratuite : 10 000 « neurones » par jour, sans carte bancaire ;
   au-delà, sur l'offre gratuite, les appels échouent simplement, rien n'est facturé).
   Secrets GitHub : CLOUDFLARE_ACCOUNT_ID et CLOUDFLARE_API_TOKEN (permission « Workers AI »).
2. Claude, seulement si une clé ANTHROPIC_API_KEY est fournie (facultatif).
Sans aucun des deux, rien n'est appelé et le site fonctionne quand même.
(GitHub Models, utilisé un temps, a été fermé par GitHub le 30 juillet 2026.)
"""
import json
import os
import re
import time

import requests

CF_URL = "https://api.cloudflare.com/client/v4/accounts/{compte}/ai/v1/chat/completions"
CF_MODELES = [m.strip() for m in os.environ.get("CLOUDFLARE_AI_MODEL",
              "@cf/meta/llama-3.3-70b-instruct-fp8-fast,@cf/meta/llama-3.1-8b-instruct-fast").split(",") if m.strip()]


def disponible() -> bool:
    return bool((os.environ.get("CLOUDFLARE_ACCOUNT_ID") and os.environ.get("CLOUDFLARE_API_TOKEN"))
                or os.environ.get("ANTHROPIC_API_KEY"))


def _cloudflare(systeme: str, message: str, max_tokens: int) -> str | None:
    url = CF_URL.format(compte=os.environ["CLOUDFLARE_ACCOUNT_ID"].strip())
    for modele in CF_MODELES:
        for essai in range(3):
            r = requests.post(
                url,
                headers={"Authorization": f"Bearer {os.environ['CLOUDFLARE_API_TOKEN'].strip()}",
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
                print(f"  IA : réponse de {modele}")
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
    if os.environ.get("CLOUDFLARE_ACCOUNT_ID") and os.environ.get("CLOUDFLARE_API_TOKEN"):
        return _cloudflare(systeme, message, max_tokens)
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
    return []  # l'IA a répondu, mais pas exploitable : on passe à la suite
