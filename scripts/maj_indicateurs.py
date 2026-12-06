"""Met à jour data/indicateurs.json (Smic, gaz, électricité, Livret A, timbre)
à partir de sources officielles, lues automatiquement :
  - pages de la CRE et de Service-Public.fr ;
  - textes récents du Journal officiel déjà repérés (data/jorf.json) qui parlent
    de ces sujets (lus en entier via l'API Légifrance).
Claude extrait les nouvelles valeurs ; le script applique des garde-fous
avant d'écrire quoi que ce soit.
Variables : ANTHROPIC_API_KEY (obligatoire), PISTE_CLIENT_ID/SECRET (pour le JO).
"""
import datetime as dt
import html
import json
import os
import pathlib
import re
import sys

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import fetch_jorf as jo  # noqa: E402
from resumer_jorf import texte_brut  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
FICHIER = ROOT / "data" / "indicateurs.json"
MODELE = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")

PAGES = {
    "gaz": "https://www.cre.fr/consommateurs/prix-reperes-et-references/prix-repere-de-vente-de-gaz-naturel-a-destination-des-clients-residentiels.html",
    "smic": "https://www.service-public.gouv.fr/particuliers/vosdroits/F2300",
    "livret_a": "https://www.service-public.gouv.fr/particuliers/vosdroits/F2365",
}
MOTS_JO = ["smic", "salaire minimum", "epargne reglementee", "livret", "tarifs reglementes de vente de l'electricite",
           "tarifs reglementes de vente d'electricite", "tarifs postaux", "service universel postal"]

CONSIGNE = """Tu mets à jour les indicateurs d'un site d'information grand public à partir de sources officielles.
On te donne le fichier actuel des indicateurs (JSON) et des extraits de sources officielles datées.
Réponds UNIQUEMENT avec un JSON : {"changements": [ ... ]}.
Chaque changement : {"cle": "smic|gaz|electricite|livret_a|timbre", "valeur": nombre, "depuis": "AAAA-MM-JJ",
 "variation": "texte court, ex. +1,6 %", "detail": "une phrase", "prochain": "une phrase ou vide", "source_url": "URL de la source utilisée",
 "citation": "le passage exact de la source qui donne la valeur"}
Règles strictes :
- Ne propose un changement QUE si une source donne explicitement une valeur officielle (publiée ou décidée) différente
  de la valeur actuelle, avec sa date d'application. Pas d'estimation, pas de projection, pas de valeur de comparateur.
- Respecte les unités actuelles : smic en € brut de l'heure ; gaz = part variable du prix repère CHAUFFAGE, zone GRDF, en €/kWh TTC ;
  electricite = Tarif Bleu option Base 6 kVA, prix du kWh TTC en €/kWh ; livret_a en % ; timbre = lettre verte 20 g en €.
- Si rien n'a changé, renvoie {"changements": []}."""


def texte_page(url: str) -> str:
    try:
        r = requests.get(url, timeout=60, headers={"User-Agent": "lecheancier.fr (site d'information)"})
        r.raise_for_status()
    except requests.RequestException as e:
        print(f"  {url} : illisible ({e})")
        return ""
    t = re.sub(r"(?is)<(script|style|nav|footer|header)[^>]*>.*?</\1>", " ", r.text)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"\s+", " ", t).strip()[:12000]


def sources_jo() -> list:
    textes = json.loads((ROOT / "data" / "jorf.json").read_text("utf-8")) if (ROOT / "data" / "jorf.json").exists() else []
    choisis = [t for t in textes if any(m in jo.norm(t["titre"]) for m in MOTS_JO)][:6]
    if not choisis or not os.environ.get("PISTE_CLIENT_ID"):
        return []
    try:
        tok = jo.jeton()
    except Exception as e:  # noqa: BLE001
        print(f"  Jeton PISTE impossible : {e}")
        return []
    return [(f'JO du {t.get("date")} – {t["titre"]}', t["lien"], texte_brut(t["id"], tok)[:8000]) for t in choisis]


def demander(ind: dict, extraits: list) -> list:
    corps = "Indicateurs actuels :\n" + json.dumps(
        {k: {c: v.get(c) for c in ("titre", "valeur", "unite", "depuis")} for k, v in ind.items() if not k.startswith("_")},
        ensure_ascii=False, indent=1)
    corps += f"\n\nDate du jour : {dt.date.today().isoformat()}\n"
    for titre, url, texte in extraits:
        corps += f"\n=== SOURCE : {titre}\nURL : {url}\n{texte}\n"
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"].strip(), "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": MODELE, "max_tokens": 2000, "system": CONSIGNE,
              "messages": [{"role": "user", "content": corps}]},
        timeout=180,
    )
    if r.status_code >= 400:
        print(f"Claude HTTP {r.status_code} : {r.text[:300]}")
        return []
    sortie = "".join(b.get("text", "") for b in r.json().get("content", []))
    m = re.search(r"\{.*\}", sortie, re.S)
    try:
        return json.loads(m.group(0)).get("changements", []) if m else []
    except json.JSONDecodeError:
        return []


def valide(cle: str, ch: dict, actuel: dict, urls: set) -> str | None:
    """Renvoie la raison du refus, ou None si le changement est acceptable."""
    try:
        v = float(ch["valeur"])
        d = dt.date.fromisoformat(ch["depuis"])
    except (KeyError, TypeError, ValueError):
        return "valeur ou date illisible"
    if ch.get("source_url") not in urls:
        return "source inconnue"
    if not ch.get("citation"):
        return "pas de citation de la source"
    ancien = float(actuel["valeur"])
    if ancien and abs(v - ancien) / ancien > 0.4:
        return f"écart trop grand ({ancien} → {v})"
    if not (dt.date.today() - dt.timedelta(days=120) <= d <= dt.date.today() + dt.timedelta(days=75)):
        return "date d'application hors de la fenêtre attendue"
    if d < dt.date.fromisoformat(actuel["depuis"]):
        return "plus ancien que la valeur actuelle"
    if abs(v - ancien) < 1e-9 and ch["depuis"] == actuel["depuis"]:
        return "aucun changement"
    return None


def main() -> int:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Pas de clé ANTHROPIC_API_KEY : indicateurs non vérifiés.")
        return 0
    ind = json.loads(FICHIER.read_text("utf-8"))
    extraits = [(f"Page officielle ({cle})", url, texte_page(url)) for cle, url in PAGES.items()]
    extraits = [e for e in extraits if e[2]] + sources_jo()
    print(f"{len(extraits)} sources lues : " + ", ".join(e[1] for e in extraits))
    if not extraits:
        return 0
    urls = {e[1] for e in extraits}
    appliques = 0
    for ch in demander(ind, extraits):
        cle = ch.get("cle")
        if cle not in ind or cle.startswith("_"):
            continue
        refus = valide(cle, ch, ind[cle], urls)
        if refus:
            print(f"  Refusé ({cle}) : {refus}")
            continue
        s = ind[cle]
        hist = [h for h in s.get("historique", []) if h[0] != ch["depuis"]]
        if not hist or hist[-1][0] != s["depuis"]:
            hist.append([s["depuis"], s["valeur"]])
        hist.append([ch["depuis"], float(ch["valeur"])])
        s.update({"valeur": float(ch["valeur"]), "depuis": ch["depuis"],
                  "variation": ch.get("variation", ""), "historique": sorted(hist)[-24:],
                  "url": ch["source_url"]})
        for champ in ("detail", "prochain"):
            if ch.get(champ):
                s[champ] = ch[champ]
        appliques += 1
        print(f"  Mis à jour ({cle}) : {s['valeur']} depuis le {s['depuis']} – « {ch['citation'][:160]} »")
    if appliques:
        FICHIER.write_text(json.dumps(ind, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"{appliques} indicateur(s) mis à jour.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
