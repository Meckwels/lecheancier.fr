"""Résume en langage clair les textes du Journal officiel retenus (data/jorf.json).

Pour chaque texte sans résumé : lit son contenu via l'API Légifrance, puis demande
à Claude trois lignes (ce que ça change, pour qui, à partir de quand).
Variables : PISTE_CLIENT_ID, PISTE_CLIENT_SECRET, ANTHROPIC_API_KEY.
Sans clé Anthropic, le script ne fait rien.
"""
import html
import json
import os
import pathlib
import re
import sys

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import fetch_jorf as jo  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
FICHIER = ROOT / "data" / "jorf.json"
MODELE = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")
MAX_PAR_PASSAGE = 12

CONSIGNE = """Tu résumes un texte officiel français pour le grand public.
Réponds uniquement avec un objet JSON de la forme
{"quoi": "...", "qui": "...", "quand": "..."}
- quoi : ce que le texte change concrètement, en une phrase simple (25 mots maximum).
- qui : les personnes concernées (15 mots maximum).
- quand : la date d'entrée en vigueur ou d'application si le texte la donne, sinon "Non précisé".
N'invente rien : si une information n'est pas dans le texte, écris "Non précisé"."""


def texte_brut(cid: str, tok: str) -> str:
    morceaux = []
    for chemin, corps in (("/consult/jorf", {"textCid": cid}), ("/consult/jorf", {"id": cid})):
        try:
            data = jo.appel(chemin, corps, tok)
        except requests.HTTPError:
            continue
        for d in jo.parcourir(data):
            for cle in ("texte", "content", "texteHtml", "notice", "nota"):
                v = d.get(cle)
                if isinstance(v, str) and len(v) > 20:
                    morceaux.append(v)
        if morceaux:
            break
    brut = html.unescape(re.sub(r"<[^>]+>", " ", " ".join(morceaux)))
    return re.sub(r"\s+", " ", brut).strip()[:15000]


def resumer(titre: str, contenu: str) -> dict | None:
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"].strip(),
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": MODELE,
            "max_tokens": 400,
            "system": CONSIGNE,
            "messages": [{"role": "user", "content": f"Titre : {titre}\n\nTexte : {contenu or '(contenu indisponible, résume à partir du titre seulement)'}"}],
        },
        timeout=90,
    )
    if r.status_code >= 400:
        print(f"  Claude HTTP {r.status_code} : {r.text[:200]}")
        return None
    sortie = "".join(b.get("text", "") for b in r.json().get("content", []))
    m = re.search(r"\{.*\}", sortie, re.S)
    if not m:
        return None
    try:
        res = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return {k: str(res.get(k, "Non précisé"))[:220] for k in ("quoi", "qui", "quand")}


def main() -> int:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Pas de clé ANTHROPIC_API_KEY : résumés non générés.")
        return 0
    if not FICHIER.exists():
        return 0
    textes = json.loads(FICHIER.read_text("utf-8"))
    a_faire = [t for t in textes if not t.get("resume")][:MAX_PAR_PASSAGE]
    if not a_faire:
        print("Tous les textes ont déjà un résumé.")
        return 0
    tok = jo.jeton()
    faits = 0
    for t in a_faire:
        contenu = texte_brut(t["id"], tok)
        res = resumer(t["titre"], contenu)
        if res:
            t["resume"] = res
            faits += 1
    FICHIER.write_text(json.dumps(textes, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"{faits} résumés générés.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
