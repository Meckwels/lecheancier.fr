"""Résume en langage clair les textes du Journal officiel retenus (data/jorf.json).

Pour chaque texte sans résumé : lit son contenu via l'API Légifrance.
1. Si le texte contient une notice officielle (« Publics concernés / Objet /
   Entrée en vigueur », présente dans la plupart des décrets), on la reprend telle quelle.
2. Sinon, l'IA gratuite (Cloudflare Workers AI, voir ia.py) rédige trois lignes à partir du texte officiel.
   Sans IA configurée, le texte reste sans résumé (le titre et le lien officiel suffisent).
Variables : PISTE_CLIENT_ID, PISTE_CLIENT_SECRET.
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
import ia  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
FICHIER = ROOT / "data" / "jorf.json"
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


def notice_officielle(contenu: str) -> dict | None:
    """Extrait la notice des décrets : Publics concernés, Objet, Entrée en vigueur."""
    m = re.search(r"Publics? concern[ée]s?\s*:\s*(.+?)\s*Objet\s*:\s*(.+?)\s*Entr[ée]e en vigueur\s*:\s*(.+?)\s*(?:Notice|R[ée]f[ée]rences?|Application)\s*:", contenu, re.S)
    if not m:
        return None
    court = lambda t: (t[:217] + "…") if len(t) > 220 else t
    qui, quoi, quand = (court(x.strip().rstrip(".")) for x in m.groups())
    return {"quoi": quoi, "qui": qui, "quand": quand, "origine": "notice"}


def resumer(titre: str, contenu: str) -> dict | None:
    officielle = notice_officielle(contenu)
    if officielle or not ia.disponible():
        return officielle
    sortie = ia.demander(CONSIGNE, f"Titre : {titre}\n\nTexte : {contenu or '(contenu indisponible, résume à partir du titre seulement)'}", 400)
    if not sortie:
        print(f"  Pas de réponse de l'IA pour : {titre[:80]}")
        return None
    m = re.search(r"\{.*\}", sortie, re.S)
    try:
        res = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        res = None
    if not res:
        print(f"  Réponse IA illisible : {sortie[:200]!r}")
        return None
    out = {k: str(res.get(k, "Non précisé"))[:220] for k in ("quoi", "qui", "quand")}
    out["origine"] = "ia"
    return out


def main() -> int:
    if not FICHIER.exists():
        return 0
    textes = json.loads(FICHIER.read_text("utf-8"))
    marque = "ia_essaye" if ia.disponible() else "resume_essaye"  # avec l'IA, on retente les textes sans notice
    a_faire = [t for t in textes if not t.get("resume") and not t.get(marque)][:MAX_PAR_PASSAGE]
    if not a_faire:
        print("Tous les textes ont déjà un résumé.")
        return 0
    tok = jo.jeton()
    faits = 0
    for t in a_faire:
        contenu = texte_brut(t["id"], tok)
        print(f"  {t['id']} : {len(contenu)} caractères lus")
        res = resumer(t["titre"], contenu)
        if res:
            t["resume"] = res
            faits += 1
        else:
            t["resume_essaye"] = True
            t[marque] = True
    FICHIER.write_text(json.dumps(textes, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"{faits} résumés générés.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
