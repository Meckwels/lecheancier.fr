"""Électricité et Livret A, depuis des données publiques officielles, sans IA.

- Tarif Bleu d'EDF (option Base, 6 kVA) : historique publié par la CRE sur data.gouv.fr.
- Timbre (Lettre verte 20 g) : grille officielle de La Poste (laposte.fr), y compris les tarifs
  annoncés pour le 1er janvier suivant.
- Livret A : estimation du prochain taux avec la formule réglementaire
  (moyenne semestrielle de l'inflation hors tabac de l'Insee et de l'€STR de la BCE,
  arrondie au dixième, plancher 0,5 %). Le taux officiel reste lu au Journal officiel
  par maj_indicateurs.py ; l'estimation est affichée comme telle.
Sortie : data/indicateurs.json.
"""
import csv
import html
import datetime as dt
import io
import json
import math
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent
FICHIER = ROOT / "data" / "indicateurs.json"
UA = {"User-Agent": "lecheancier.fr (site d'information)"}
CRE_ORG = "5b85546b634f41167d62ce37"
# IPC mensuel, ensemble des ménages, France, ensemble hors tabac. L'identifiant change avec la base
# de l'indice (base 2025 depuis janvier 2026) : il est retrouvé automatiquement sur le site de l'Insee.
INSEE_PLAN = "https://www.insee.fr/fr/plan-du-site/famille-bdm/129209311"
INSEE_SERIES_CONNUES = ["001763852"]  # base 2015 (arrêtée), dernier recours
INSEE_URLS = ["https://api.insee.fr/series/BDM/data/SERIES_BDM/{id}",
              "https://api.insee.fr/series/BDM/V1/data/SERIES_BDM/{id}"]
ESTR_URL = "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT?format=csvdata&startPeriod={debut}"


def date_iso(s: str) -> str | None:
    s = (s or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", s)
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None


def nombre(s) -> float | None:
    try:
        return float(str(s).replace(" ", "").replace(",", "."))
    except ValueError:
        return None


# ---------- Électricité ----------
def ressources_cre() -> list[str]:
    r = requests.get("https://www.data.gouv.fr/api/1/datasets/",
                     params={"organization": CRE_ORG, "q": "tarifs réglementés de vente électricité", "page_size": 50},
                     headers=UA, timeout=60)
    r.raise_for_status()
    urls = []
    for d in r.json().get("data", []):
        titre = (d.get("title") or "").lower()
        if "lectricit" not in titre or ("bleu" not in titre and "résidentiel" not in titre and "residentiel" not in titre):
            continue
        for res in d.get("resources", []):
            if (res.get("format") or "").lower() in ("csv", "text/csv") or res.get("url", "").lower().endswith(".csv"):
                urls.append(res["url"])
        print(f"  CRE : jeu « {d.get('title')} »")
    return urls


def tarif_bleu_base() -> dict | None:
    lignes = []
    for url in ressources_cre():
        try:
            r = requests.get(url, headers=UA, timeout=120)
            r.raise_for_status()
        except requests.RequestException:
            continue
        texte = r.content.decode("utf-8-sig", errors="replace")
        sep = ";" if texte.count(";") > texte.count(",") else ","
        rows = list(csv.DictReader(io.StringIO(texte), delimiter=sep))
        if not rows:
            continue
        cols = {c.lower().strip(): c for c in rows[0].keys() if c}
        c_deb = next((cols[c] for c in cols if "date_debut" in c or c == "date"), None)
        c_p = next((cols[c] for c in cols if "souscrite" in c or c.startswith("p_")), None)
        c_var = next((cols[c] for c in cols if "variable" in c and "ttc" in c and "hp" not in c and "hc" not in c
                      and "bleu" not in c and "blanc" not in c and "rouge" not in c), None)
        c_fixe = next((cols[c] for c in cols if "fixe" in c and "ttc" in c), None)
        print(f"  CRE : {url.rsplit('/', 1)[-1]} : colonnes {list(cols)[:12]}")
        if not (c_deb and c_p and c_var):
            continue
        for row in rows:
            if nombre(row.get(c_p)) != 6:
                continue
            d, v = date_iso(row.get(c_deb)), nombre(row.get(c_var))
            if d and v:
                lignes.append((d, v, nombre(row.get(c_fixe)) if c_fixe else None))
        if lignes:
            break
    if not lignes:
        print("  Électricité : aucun tarif Base 6 kVA trouvé.")
        return None
    lignes.sort()
    d, v, fixe = lignes[-1]
    v = v / 1000 if v > 5 else v  # €/MWh → €/kWh si besoin
    hist = [[x[0], round(x[1] / 1000 if x[1] > 5 else x[1], 4)] for x in lignes if x[0] >= "2023-01-01"]
    return {"valeur": round(v, 4), "depuis": d, "abonnement": fixe, "historique": hist[-24:]}


def appliquer_electricite(ind: dict) -> bool:
    try:
        n = tarif_bleu_base()
    except Exception as e:
        print(f"  Électricité : données de la CRE illisibles ({e})")
        return False
    if not n or "electricite" not in ind:
        return False
    s = ind["electricite"]
    ancien = float(s.get("valeur") or 0)
    if ancien and abs(n["valeur"] - ancien) / ancien > 0.4:
        print(f"  Électricité : écart trop grand ({ancien} → {n['valeur']}), ignoré.")
        return False
    if n["depuis"] < s.get("depuis", ""):
        print("  Électricité : donnée plus ancienne que la valeur en place, ignorée.")
        return False
    avant = json.dumps(s, sort_keys=True)
    if n["depuis"] != s.get("depuis") or abs(n["valeur"] - ancien) > 1e-6:
        p = (n["valeur"] - ancien) / ancien * 100 if ancien else 0
        s["variation"] = f"{'+' if p >= 0 else '−'}{abs(p):.1f} %".replace(".", ",") if ancien else ""
    s.update({"valeur": n["valeur"], "depuis": n["depuis"], "historique": n["historique"],
              "source": "Commission de régulation de l'énergie (data.gouv.fr)",
              "url": f"https://www.data.gouv.fr/organizations/{CRE_ORG}/"})
    if n.get("abonnement"):
        abo = f"{n['abonnement']:.2f}".replace(".", ",")
        s["detail"] = f"Tarif réglementé de vente d'électricité, puissance 6 kVA, abonnement {abo} € par an."
    changed = json.dumps(s, sort_keys=True) != avant
    if changed:
        print(f"  Électricité : {s['valeur']} €/kWh depuis le {s['depuis']}.")
    return changed


# ---------- Livret A ----------
def prochaine_revision(auj: dt.date) -> dt.date:
    for d in (dt.date(auj.year, 2, 1), dt.date(auj.year, 8, 1), dt.date(auj.year + 1, 2, 1)):
        if d > auj:
            return d
    return dt.date(auj.year + 1, 2, 1)


def semestre(rev: dt.date) -> list[str]:
    """Mois pris en compte (AAAA-MM) : juillet-décembre pour février, janvier-juin pour août."""
    if rev.month == 2:
        return [f"{rev.year - 1}-{m:02d}" for m in range(7, 13)]
    return [f"{rev.year}-{m:02d}" for m in range(1, 7)]


def serie_insee(idbank: str) -> dict:
    for url in INSEE_URLS:
        try:
            r = requests.get(url.format(id=idbank), headers={**UA, "Accept": "application/xml"}, timeout=60)
        except requests.RequestException:
            continue
        if r.status_code != 200:
            print(f"  Insee {url.split('/series/')[1][:20]}… : HTTP {r.status_code}")
            continue
        racine = ET.fromstring(r.content)
        titre = ""
        vals = {}
        for el in racine.iter():
            tag = el.tag.split("}")[-1]
            if tag == "Series":
                titre = el.attrib.get("TITLE_FR", titre)
            if tag == "Obs" and el.attrib.get("OBS_VALUE"):
                vals[el.attrib["TIME_PERIOD"]] = float(el.attrib["OBS_VALUE"])
        print(f"  Insee : « {titre[:110]} », {len(vals)} mois.")
        if titre and "tabac" not in titre.lower():
            print("  Insee : la série ne correspond pas à l'inflation hors tabac, ignorée.")
            return {}
        return vals
    return {}


def idbanks_hors_tabac(ind: dict) -> list:
    """Identifiants candidats : celui déjà trouvé, puis ceux lus sur le plan du site Insee (base la plus récente)."""
    ids = [ind.get("livret_a", {}).get("_insee_idbank")] if ind.get("livret_a", {}).get("_insee_idbank") else []
    try:
        r = requests.get(INSEE_PLAN, headers=UA, timeout=90)
        r.raise_for_status()
        for m in re.finditer(r'serie/(\d{9})[^>]*>\s*Indice des prix à la consommation - Base (\d{4}) - Ensemble des ménages - France - '
                             r'Ensemble hors tabac\s*<', r.text, re.I):
            ids.append((int(m.group(2)), m.group(1)))
    except requests.RequestException as e:
        print(f"  Insee : plan du site illisible ({e.__class__.__name__})")
    trouves = [i for _, i in sorted((x for x in ids if isinstance(x, tuple)), reverse=True)]
    print(f"  Insee : séries hors tabac trouvées sur le plan du site : {trouves}")
    return list(dict.fromkeys([x for x in ids if isinstance(x, str)] + trouves + INSEE_SERIES_CONNUES))


def estr_mensuel(debut: str) -> dict:
    r = requests.get(ESTR_URL.format(debut=debut), headers=UA, timeout=60)
    r.raise_for_status()
    par_mois = {}
    for row in csv.DictReader(io.StringIO(r.text)):
        v = nombre(row.get("OBS_VALUE"))
        if v is not None and row.get("TIME_PERIOD"):
            par_mois.setdefault(row["TIME_PERIOD"][:7], []).append(v)
    return par_mois


def arrondi_dixieme(x: float) -> float:
    return math.floor(x * 10 + 0.5) / 10


def appliquer_livret(ind: dict, auj: dt.date) -> bool:
    if "livret_a" not in ind:
        return False
    s = ind["livret_a"]
    rev = prochaine_revision(auj)
    mois = semestre(rev)
    avant = json.dumps(s.get("estimation"), sort_keys=True)
    if s.get("depuis") == rev.isoformat():  # taux officiel déjà publié pour cette date
        s.pop("estimation", None)
        return avant != "null"
    try:
        estr = estr_mensuel(f"{mois[0]}-01")
    except Exception as e:
        print(f"  Livret A : €STR illisible ({e})")
        return False
    ipc = {}
    for idb in idbanks_hors_tabac(ind):
        try:
            ipc = serie_insee(idb)
        except Exception as e:
            print(f"  Insee {idb} : illisible ({e.__class__.__name__})")
            ipc = {}
        if any(m in ipc for m in mois):  # série vivante qui couvre le semestre
            s["_insee_idbank"] = idb
            break
    infl = []
    for m in mois:
        a, mm = int(m[:4]), m[5:]
        prec = f"{a - 1}-{mm}"
        if m in ipc and prec in ipc:
            infl.append((ipc[m] / ipc[prec] - 1) * 100)
    jours = [v for m in mois for v in estr.get(m, [])]
    if not infl or not jours:
        print(f"  Livret A : données insuffisantes (inflation {len(infl)} mois, €STR {len(jours)} jours).")
        return False
    i_moy, e_moy = sum(infl) / len(infl), sum(jours) / len(jours)
    taux = max(0.5, arrondi_dixieme((i_moy + e_moy) / 2))
    s["estimation"] = {"taux": taux, "pour": rev.isoformat(), "inflation": round(i_moy, 2), "estr": round(e_moy, 2),
                       "mois_inflation": len(infl), "mois_estr": len({m for m in mois if m in estr}),
                       "periode": [mois[0], mois[-1]], "calcule_le": auj.isoformat()}
    print(f"  Livret A : formule = ({i_moy:.2f} + {e_moy:.2f}) / 2 → {taux} % au {rev} "
          f"({len(infl)} mois d'inflation connus sur 6).")
    ancien = json.loads(avant) or {}
    if {k: v for k, v in ancien.items() if k != "calcule_le"} == {k: v for k, v in s["estimation"].items() if k != "calcule_le"}:
        s["estimation"]["calcule_le"] = ancien.get("calcule_le", auj.isoformat())  # rien n'a bougé : pas de commit
        return False
    return True


# ---------- Timbre ----------
LAPOSTE = ["https://www.laposte.fr/tarifs-postaux-courrier-lettres-timbres-2023",  # adresse historique, tableau des deux années
           "https://www.laposte.fr/tarifs-postaux-courrier-lettres-timbres-{a1}",
           "https://www.laposte.fr/tarifs-postaux-courrier-lettres-timbres-{a0}",
           "https://www.laposte.fr/tarifs-postaux-courrier-lettres-timbres",
           "https://www.laposte.fr/tarif-lettre-verte"]


def page_laposte(url: str) -> str | None:
    try:
        r = requests.get(url, headers={**UA, "User-Agent": "Mozilla/5.0 (compatible; lecheancier.fr)"}, timeout=60)
        if r.status_code == 200:
            return r.text
        print(f"  La Poste {url.rsplit('/', 1)[-1]} : HTTP {r.status_code}")
        if r.status_code in (403, 429):
            sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
            from maj_annonces import lire_par_cloudflare  # navigateur de Cloudflare si GitHub est refusé
            return lire_par_cloudflare(url)
    except requests.RequestException as e:
        print(f"  La Poste : {e.__class__.__name__}")
    return None


def tarifs_lettre_verte(html_: str) -> dict:
    """{année: prix de la Lettre verte 20 g} lus dans les tableaux « Tarifs Lettre verte AAAA »."""
    out = {}
    for table in re.findall(r"(?is)<table.*?</table>", html_):
        lignes = []
        for tr in re.findall(r"(?is)<tr.*?</tr>", table):
            cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).replace("\xa0", " ").strip()
                     for c in re.findall(r"(?is)<t[hd][^>]*>(.*?)</t[hd]>", tr)]
            if cells:
                lignes.append(cells)
        if len(lignes) < 2:
            continue
        entetes = lignes[0][1:]
        annees = []
        for h in entetes:
            m = re.search(r"lettre verte (\d{4})", h, re.I)
            if not m or re.search(r"suivi|imprim|en ligne|international", h, re.I):
                annees = []
                break
            annees.append(int(m.group(1)))
        if not annees:
            continue
        for l in lignes[1:]:
            if re.match(r"20\s*g", l[0], re.I):
                for a, c in zip(annees, l[1:]):
                    m = re.search(r"(\d+,\d{2})\s*€", c)
                    if m:
                        out[a] = float(m.group(1).replace(",", "."))
    return out


def appliquer_timbre(ind: dict, auj: dt.date) -> bool:
    if "timbre" not in ind:
        return False
    tarifs = {}
    for modele in LAPOSTE:
        h = page_laposte(modele.format(a0=auj.year, a1=auj.year + 1))
        if h:
            tarifs.update(tarifs_lettre_verte(h))
        if auj.year + 1 in tarifs or (auj.month < 7 and auj.year in tarifs):
            break
    if not tarifs:
        print("  Timbre : grille de La Poste illisible.")
        return False
    print(f"  Timbre : tarifs lus {tarifs}")
    s = ind["timbre"]
    avant = json.dumps(s, sort_keys=True)
    hist = {d: v for d, v in s.get("historique", [])}
    for a, v in tarifs.items():
        if 0.5 < v < 5:
            hist[f"{a}-01-01"] = v
    pts = sorted(hist.items())
    # Valeur affichée : le dernier tarif en vigueur ou annoncé pour le prochain 1er janvier
    d, v = pts[-1]
    if v != s.get("valeur") and s.get("valeur") and abs(v - s["valeur"]) / s["valeur"] > 0.4:
        print("  Timbre : écart trop grand, ignoré.")
        return False
    s.update({"valeur": v, "depuis": d, "historique": [list(x) for x in pts[-6:]],
              "source": "La Poste, grille tarifaire officielle", "url": "https://www.laposte.fr/tarifs-postaux"})
    if len(pts) >= 2:
        v0 = pts[-2][1]
        p = (v - v0) / v0 * 100
        s["variation"] = f"{'+' if p >= 0 else '−'}{abs(p):.0f} %"
        s["detail"] = f"Contre {f'{v0:.2f}'.replace('.', ',')} € en {pts[-2][0][:4]}."
    return json.dumps(s, sort_keys=True) != avant


def main() -> int:
    ind = json.loads(FICHIER.read_text("utf-8"))
    avant = json.dumps(ind, ensure_ascii=False, sort_keys=True)
    appliquer_electricite(ind)
    appliquer_timbre(ind, dt.date.today())
    appliquer_livret(ind, dt.date.today())
    if json.dumps(ind, ensure_ascii=False, sort_keys=True) != avant:
        FICHIER.write_text(json.dumps(ind, ensure_ascii=False, indent=2) + "\n", "utf-8")
        print("Indicateurs de marché mis à jour.")
    else:
        print("Indicateurs de marché : rien de nouveau.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
