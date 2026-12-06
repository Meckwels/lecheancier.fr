"""Prix moyens des carburants en France, depuis le flux officiel
« Prix des carburants en France – Flux instantané v2 » (data.economie.gouv.fr).

Calcule chaque jour la moyenne nationale et par région de chaque carburant,
en ne gardant que les prix mis à jour depuis moins de 8 jours.
Sortie : data/carburants.json  {"maj": ..., "national": {...}, "regions": {...}, "historique": [...]}
"""
import datetime as dt
import json
import pathlib
import sys

import requests

API = ("https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
       "prix-des-carburants-en-france-flux-instantane-v2/records")
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "carburants.json"
CARBURANTS = ["gazole", "sp95", "e10", "sp98", "e85", "gplc"]
GARDER_JOURS = 400


def requete(params: dict) -> list:
    r = requests.get(API, params=params, timeout=90)
    if r.status_code >= 400:
        print(f"  HTTP {r.status_code} : {r.text[:300]}")
    r.raise_for_status()
    return r.json().get("results", [])


def moyenne(carb: str, group_by: str | None):
    params = {
        "select": f"avg({carb}_prix) as prix, count({carb}_prix) as n",
        "where": f"{carb}_prix > 0.5 and {carb}_prix < 4 and {carb}_maj >= now(days=-8)",
        "limit": 100,
    }
    if group_by:
        params["group_by"] = group_by
    try:
        return requete(params)
    except requests.HTTPError:
        # Repli sans filtre de fraîcheur si la syntaxe de date est refusée
        params["where"] = f"{carb}_prix > 0.5 and {carb}_prix < 4"
        return requete(params)


def main() -> int:
    ancien = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {}
    national, regions = {}, {}
    champ_region = "region"

    for carb in CARBURANTS:
        try:
            res = moyenne(carb, None)
        except requests.RequestException as e:
            print(f"{carb} : échec ({e})")
            continue
        if res and res[0].get("prix"):
            national[carb] = {"prix": round(float(res[0]["prix"]), 3), "stations": int(res[0].get("n") or 0)}
        if champ_region:
            try:
                for ligne in moyenne(carb, champ_region):
                    nom = ligne.get(champ_region)
                    if nom and ligne.get("prix"):
                        regions.setdefault(nom, {})[carb] = round(float(ligne["prix"]), 3)
            except requests.RequestException as e:
                print(f"Regroupement par « {champ_region} » impossible : {e}")
                try:
                    print("Champs disponibles :", list(requete({"limit": 1})[0].keys()))
                except Exception:
                    pass
                champ_region = None

    if not national:
        print("Aucune donnée carburant récupérée : fichier inchangé.")
        return 0

    aujourd_hui = dt.date.today().isoformat()
    hist = [h for h in ancien.get("historique", []) if h["date"] != aujourd_hui]
    hist.append({"date": aujourd_hui, **{c: v["prix"] for c, v in national.items()}})
    hist.sort(key=lambda h: h["date"])
    hist = hist[-GARDER_JOURS:]

    OUT.write_text(json.dumps({
        "maj": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "national": national,
        "regions": dict(sorted(regions.items())),
        "historique": hist,
    }, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print("Carburants :", {c: v["prix"] for c, v in national.items()}, f"– {len(regions)} régions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
