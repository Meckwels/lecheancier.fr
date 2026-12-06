"""Met à jour data/indicateurs.json à partir de sources officielles, sans IA.

  - Gaz : grille du prix repère publiée par la CRE (zone GRDF, profil chauffage, TTC).
  - Smic : décret de revalorisation publié au Journal officiel.
  - Livret A : arrêté relatif aux taux de l'épargne réglementée publié au Journal officiel.
Les textes du JO sont ceux déjà repérés par fetch_jorf.py (data/jorf.json), lus en
entier via l'API Légifrance. L'électricité (Tarif Bleu) reste mise à jour à la main.

Chaque valeur passe des garde-fous avant d'être écrite : écart maximal de 40 %,
date d'application plausible, jamais plus ancienne que la valeur en place.
Variables : PISTE_CLIENT_ID, PISTE_CLIENT_SECRET (pour lire les textes du JO).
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
CRE_GAZ = ("https://www.cre.fr/consommateurs/prix-reperes-et-references/"
           "prix-repere-de-vente-de-gaz-naturel-a-destination-des-clients-residentiels.html")
MOIS = {m: i + 1 for i, m in enumerate(["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet",
                                         "aout", "septembre", "octobre", "novembre", "decembre"])}
NB = r"(\d+(?:[.,]\d+)?)"


def nombre(s: str) -> float:
    return float(s.replace(" ", "").replace(",", "."))


def texte_page(url: str) -> str:
    r = requests.get(url, timeout=60, headers={"User-Agent": "lecheancier.fr (site d'information)"})
    r.raise_for_status()
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", r.text)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"\s+", " ", t)


def date_premier(texte: str) -> str | None:
    """Cherche « à compter du 1er janvier 2027 » (ou « 1 er »)."""
    m = re.search(r"compter du\s+1\s?er\s+([a-z]+)\s+(\d{4})", jo.norm(texte))
    if m and m.group(1) in MOIS:
        return f"{m.group(2)}-{MOIS[m.group(1)]:02d}-01"
    return None


def gaz() -> dict | None:
    t = texte_page(CRE_GAZ)
    mois = re.search(r"prix rep[eè]re de vente du gaz pour ([a-zéû]+) (\d{4}) sur la zone de GRDF", t, re.I)
    kwh = re.search(r"Prix par kWh moyen[^0-9]*" + r"\s+".join([NB] * 4), t)
    abo = re.search(r"Abonnement \(en €/an\)\s+" + r"\s+".join([NB] * 4), t)
    if not (mois and kwh):
        print("  Gaz : grille introuvable sur la page de la CRE.")
        return None
    m = MOIS.get(jo.norm(mois.group(1)))
    if not m:
        return None
    res = {"valeur": nombre(kwh.group(4)), "depuis": f"{mois.group(2)}-{m:02d}-01", "source_url": CRE_GAZ,
           "citation": kwh.group(0)[:160]}
    if abo:
        res["detail"] = f"Zone GRDF, abonnement {abo.group(4)} € par an (profil chauffage)."
    return res


def textes_jo(mots: list) -> list:
    f = ROOT / "data" / "jorf.json"
    textes = json.loads(f.read_text("utf-8")) if f.exists() else []
    return [t for t in textes if any(m in jo.norm(t["titre"]) for m in mots)]


def smic(tok: str) -> dict | None:
    for t in textes_jo(["salaire minimum de croissance", "smic"]):
        contenu = texte_brut(t["id"], tok)
        m = re.search(r"port[ée]\s+[àa]\s+" + NB + r"\s?(?:€|euros?)(?:\s+brut)?\s+(?:de l'heure|l'heure|par heure)", contenu, re.I)
        d = date_premier(contenu)
        if m and d:
            return {"valeur": nombre(m.group(1)), "depuis": d, "source_url": t["lien"], "citation": m.group(0)}
    return None


def livret_a(tok: str) -> dict | None:
    for t in textes_jo(["epargne reglementee", "livret a", "taux d'interet des produits"]):
        contenu = texte_brut(t["id"], tok)
        m = re.search(r"livret A[^%]{0,250}?" + NB + r"\s?%", contenu, re.I)
        d = date_premier(contenu)
        if m and d:
            return {"valeur": nombre(m.group(1)), "depuis": d, "source_url": t["lien"], "citation": m.group(0)[-160:]}
    return None


def refus(nouveau: dict, actuel: dict) -> str | None:
    v, d = nouveau["valeur"], dt.date.fromisoformat(nouveau["depuis"])
    ancien = float(actuel["valeur"])
    if ancien and abs(v - ancien) / ancien > 0.4:
        return f"écart trop grand ({ancien} → {v})"
    if not (dt.date.today() - dt.timedelta(days=120) <= d <= dt.date.today() + dt.timedelta(days=75)):
        return "date d'application hors de la fenêtre attendue"
    if d < dt.date.fromisoformat(actuel["depuis"]):
        return "plus ancien que la valeur en place"
    if abs(v - ancien) < 1e-9 and nouveau["depuis"] == actuel["depuis"]:
        return "inchangé"
    return None


def variation(ancien: float, v: float) -> str:
    if not ancien:
        return ""
    p = (v - ancien) / ancien * 100
    return f"{'+' if p >= 0 else '−'}{abs(p):.1f} %".replace(".", ",")


def appliquer(ind: dict, cle: str, nouveau: dict | None) -> bool:
    if not nouveau or cle not in ind:
        return False
    s = ind[cle]
    raison = refus(nouveau, s)
    if raison:
        print(f"  {cle} : {raison}")
        return False
    hist = [h for h in s.get("historique", []) if h[0] != nouveau["depuis"]]
    if not any(h[0] == s["depuis"] for h in hist):
        hist.append([s["depuis"], s["valeur"]])
    hist.append([nouveau["depuis"], nouveau["valeur"]])
    s.update({"variation": variation(float(s["valeur"]), nouveau["valeur"]), "valeur": nouveau["valeur"],
              "depuis": nouveau["depuis"], "historique": sorted(hist)[-24:], "url": nouveau["source_url"]})
    if nouveau.get("detail"):
        s["detail"] = nouveau["detail"]
    s["prochain"] = ""
    print(f"  {cle} mis à jour : {s['valeur']} depuis le {s['depuis']} – « {nouveau['citation']} »")
    return True


def main() -> int:
    ind = json.loads(FICHIER.read_text("utf-8"))
    changes = 0
    try:
        changes += appliquer(ind, "gaz", gaz())
    except requests.RequestException as e:
        print(f"  Gaz : page de la CRE illisible ({e})")
    if os.environ.get("PISTE_CLIENT_ID"):
        try:
            tok = jo.jeton()
            changes += appliquer(ind, "smic", smic(tok))
            changes += appliquer(ind, "livret_a", livret_a(tok))
        except requests.RequestException as e:
            print(f"  Journal officiel illisible ({e})")
    if changes:
        FICHIER.write_text(json.dumps(ind, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"{changes} indicateur(s) mis à jour.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
