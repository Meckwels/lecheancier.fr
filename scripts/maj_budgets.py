"""Suit automatiquement l'avancement des deux budgets annuels
(loi de finances et loi de financement de la sécurité sociale).

Sources, toutes officielles et gratuites :
1. Données ouvertes de l'Assemblée nationale (dossiers législatifs) :
   dépôt, lectures, commission mixte paritaire, adoption définitive,
   saisine et décision du Conseil constitutionnel, promulgation.
2. Journal officiel (data/jorf.json, rempli par fetch_jorf.py) :
   publication de la loi, qui confirme la promulgation.

Règles :
- une étape ne recule jamais (un échec de lecture des sources ne casse rien) ;
- quand les deux lois de l'année sont promulguées et que les projets de
  l'année suivante sont déposés (en octobre), le suivi passe à l'année suivante.

Sortie : data/budgets.json (lu par build.py).
"""
import datetime as dt
import io
import json
import pathlib
import re
import sys
import unicodedata
import zipfile

import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent
FICHIER = ROOT / "data" / "budgets.json"
JORF = ROOT / "data" / "jorf.json"
LEGISLATURE = 17
URL_AN = ("https://data.assemblee-nationale.fr/static/openData/repository/{leg}/loi/"
          "dossiers_legislatifs/Dossiers_Legislatifs.json.zip")

ORDRE = ["depot", "lectures", "cmp", "adoption", "conseil", "promulgation"]
RANG = {"a_venir": 0, "en_cours": 1, "ko": 2, "fait": 2}
EXCLURE = ("rectificative", "fin de gestion", "approbation des comptes",
           "resultats de la gestion", "programmation")

MODELES = {
    "plfss": {"nom": "Budget de la Sécurité sociale", "nom_court": "budget de la Sécu",
              "sigle": "PLFSS", "titre_loi": "financement de la sécurité sociale pour"},
    "plf": {"nom": "Budget de l'État", "nom_court": "budget de l'État",
            "sigle": "PLF", "titre_loi": "de finances pour"},
}
DETAILS_DEFAUT = {
    "depot": "Projet présenté",
    "lectures": "Assemblée puis Sénat",
    "cmp": "Députés et sénateurs cherchent un accord",
    "adoption": "Vote final du Parlement",
    "conseil": "Contrôle de la loi",
    "promulgation": "Publication au Journal officiel",
}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower().replace("’", "'")).strip()


def motif(cle: str, annee: int) -> re.Pattern:
    if cle == "plf":
        return re.compile(rf"\bde finances pour (l'annee )?{annee}\b")
    return re.compile(rf"\bfinancement de la securite sociale pour (l'annee )?{annee}\b")


def correspond(titre: str, cle: str, annee: int) -> bool:
    t = norm(titre)
    return bool(motif(cle, annee).search(t)) and not any(x in t for x in EXCLURE)


def date10(v) -> str | None:
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(v or ""))
    return m.group(0) if m else None


def date_fr(iso: str) -> str:
    mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
            "septembre", "octobre", "novembre", "décembre"]
    d = dt.date.fromisoformat(iso)
    return f"{'1er' if d.day == 1 else d.day} {mois[d.month - 1]} {d.year}"


def nouveau_texte(cle: str) -> dict:
    return {"cle": cle, **MODELES[cle],
            "etapes": {e: {"etat": "a_venir", "date": None, "detail": DETAILS_DEFAUT[e]} for e in ORDRE}}


def avancer(texte: dict, etape: str, etat: str, date=None, detail=None, lien=None) -> None:
    """Applique une information sans jamais faire reculer l'étape."""
    cur = texte["etapes"].setdefault(etape, {"etat": "a_venir", "date": None, "detail": DETAILS_DEFAUT[etape]})
    if RANG[etat] < RANG.get(cur["etat"], 0):
        return
    if RANG[etat] == RANG.get(cur["etat"], 0) == 2 and etat != cur["etat"] and not date:
        return  # ne pas changer fait/ko sans information datée
    cur["etat"] = etat
    if date:
        cur["date"] = date
    if detail:
        cur["detail"] = detail
    if lien:
        cur["lien"] = lien


def completer(texte: dict) -> None:
    """Une étape franchie implique que les précédentes le sont aussi."""
    e = texte["etapes"]
    dernier = max((i for i, k in enumerate(ORDRE) if e[k]["etat"] in ("fait", "ko")), default=-1)
    for k in ORDRE[:dernier]:
        if e[k]["etat"] in ("a_venir", "en_cours"):
            e[k]["etat"] = "fait"


# ---------- Assemblée nationale ----------
def actes_aplatis(acte, chemin=()):
    if isinstance(acte, dict):
        acte = [acte]
    for a in acte or []:
        if not isinstance(a, dict):
            continue
        code = str(a.get("codeActe") or "")
        lib = a.get("libelleActe")
        lib = lib.get("nomCanonique") or lib.get("libelleCourt") if isinstance(lib, dict) else lib
        statut = a.get("statutConclusion") or a.get("decision")
        statut = statut.get("libelle") if isinstance(statut, dict) else statut
        info = a.get("infoJO") or a.get("infoJORect") or {}
        if isinstance(info, list):
            info = info[0] if info else {}
        yield {"code": code.upper(), "chemin": chemin + (code.upper(),), "date": date10(a.get("dateActe")),
               "libelle": lib or "", "statut": statut or "", "jo": date10(info.get("dateJO")) if isinstance(info, dict) else None,
               "url": info.get("urlLegifrance") if isinstance(info, dict) else None}
        yield from actes_aplatis((a.get("actesLegislatifs") or {}).get("acteLegislatif"), chemin + (code.upper(),))


def charger_an() -> list[dict]:
    """Renvoie la liste des dossiers parlementaires (titre + actes aplatis)."""
    dossiers = []
    for leg in (LEGISLATURE, LEGISLATURE + 1):  # la législature suivante est prise en compte d'office
        try:
            r = requests.get(URL_AN.format(leg=leg), timeout=300)
            r.raise_for_status()
            z = zipfile.ZipFile(io.BytesIO(r.content))
        except Exception as e:
            print(f"Législature {leg} : données indisponibles ({e.__class__.__name__}).")
            if leg == LEGISLATURE:
                raise
            continue
        dossiers += lire_zip(z)
    print(f"Assemblée nationale : {len(dossiers)} dossiers budgétaires lus.")
    return dossiers


def lire_zip(z: zipfile.ZipFile) -> list[dict]:
    dossiers = []
    for n in z.namelist():
        if "dossierparlementaire" not in n.lower() or not n.endswith(".json"):
            continue
        try:
            d = json.loads(z.read(n))
        except ValueError:
            continue
        dp = d.get("dossierParlementaire", d)
        titre = ((dp.get("titreDossier") or {}).get("titre") or "")
        if "finances" not in titre.lower() and "sécurité sociale" not in titre.lower():
            continue
        dossiers.append({"titre": titre, "uid": dp.get("uid"),
                         "actes": list(actes_aplatis((dp.get("actesLegislatifs") or {}).get("acteLegislatif")))})
    return dossiers


def dossier_pour(dossiers, cle, annee):
    cands = [d for d in dossiers if correspond(d["titre"], cle, annee)]
    return max(cands, key=lambda d: len(d["actes"]), default=None)


def appliquer_an(texte: dict, dossier: dict) -> None:
    actes = dossier["actes"]
    print(f"  {texte['sigle']} : « {dossier['titre']} » ({len(actes)} actes)")
    for a in actes:
        if a["date"] or a["jo"]:
            print(f"    {a['date'] or a['jo']}  {a['code']:<28} {a['libelle'][:50]} {a['statut'][:40]}")

    def dates(pred):
        return sorted(a["date"] for a in actes if a["date"] and pred(a))

    def rac(a):
        return a["chemin"][0] if a["chemin"] else a["code"]

    # Dépôt
    d = dates(lambda a: a["code"].endswith("-DEPOT") and rac(a) in ("AN1", "SN1"))
    if d:
        avancer(texte, "depot", "fait", d[0])

    # Première lecture dans les deux chambres
    suite = [a for a in actes if rac(a).startswith(("CMP", "ANNLEC", "SNNLEC", "ANLDEF", "CC", "PROM"))]
    sn1_dec = dates(lambda a: rac(a) == "SN1" and "DEC" in a["code"])
    l1 = dates(lambda a: rac(a) in ("AN1", "SN1") and not a["code"].endswith("-DEPOT"))
    if sn1_dec or suite:
        avancer(texte, "lectures", "fait", (sn1_dec or l1 or [None])[-1])
    elif l1:
        sn1 = any(rac(a) == "SN1" for a in actes if a["date"])
        avancer(texte, "lectures", "en_cours", l1[-1], "Examen au Sénat" if sn1 else "Examen à l'Assemblée")

    # Commission mixte paritaire
    cmp_d = dates(lambda a: rac(a).startswith("CMP"))
    nlec = [a for a in actes if rac(a).startswith(("ANNLEC", "SNNLEC", "ANLDEF"))]
    cmp_dec_d = dates(lambda a: rac(a).startswith("CMP") and a["code"].endswith("-DEC"))
    if cmp_d and nlec:
        avancer(texte, "cmp", "ko", (cmp_dec_d or cmp_d)[-1], "Pas d'accord, nouvelle lecture")
    elif cmp_d:
        dec = [a for a in actes if rac(a).startswith("CMP") and "DEC" in a["code"]]
        if dec:
            avancer(texte, "cmp", "fait", cmp_d[-1], "Accord entre députés et sénateurs")
        else:
            avancer(texte, "cmp", "en_cours", cmp_d[0], "Réunion des députés et sénateurs")

    # Adoption définitive
    ldef = dates(lambda a: rac(a) == "ANLDEF" and "DEBATS" in a["code"] and "DEC" in a["code"])
    # Avec le 49.3, le texte est adopté quand toutes les motions de censure sont rejetées
    votes = [a for a in actes if rac(a) == "ANLDEF" and a["code"].endswith("MOTION-VOTE") and a["date"]]
    if not ldef and votes and all("rejet" in norm(a["statut"]) for a in votes):
        ldef = sorted(a["date"] for a in votes)
    cmp_dec = dates(lambda a: rac(a).startswith("CMP") and "DEBATS" in a["code"] and "DEC" in a["code"])
    if ldef:
        avancer(texte, "adoption", "fait", ldef[-1],
                "Lecture définitive à l'Assemblée" + (" (49.3)" if votes else ""))
    elif any(rac(a) == "ANLDEF" for a in actes if a["date"]):
        avancer(texte, "adoption", "en_cours", dates(lambda a: rac(a) == "ANLDEF")[0], "Lecture définitive à l'Assemblée")
    elif cmp_dec and not nlec and len(cmp_dec) >= 2:
        avancer(texte, "adoption", "fait", cmp_dec[-1], "Texte de la CMP voté par les deux chambres")
    elif any(rac(a).startswith(("CC", "PROM")) for a in actes):
        avancer(texte, "adoption", "fait")

    # Conseil constitutionnel
    cc = [a for a in actes if rac(a).startswith("CC")]
    conc = sorted((a for a in cc if "CONCLUSION" in a["code"] and a["date"]), key=lambda a: a["date"])
    saisie = sorted(a["date"] for a in cc if "SAISIE" in a["code"] and a["date"])
    if conc:
        c = conc[-1]
        sens = (c["statut"] or "").strip()
        avancer(texte, "conseil", "fait", c["date"], f"Décision : {sens.lower()}" if sens else "Décision rendue")
    elif saisie:
        avancer(texte, "conseil", "en_cours", saisie[0], "Saisi, décision sous un mois")

    # Promulgation
    prom = [a for a in actes if rac(a).startswith("PROM") and (a["jo"] or a["date"])]
    if prom:
        p = max(prom, key=lambda a: a["jo"] or a["date"])
        avancer(texte, "promulgation", "fait", p["jo"] or p["date"], "Publiée au Journal officiel", p["url"])


# ---------- Journal officiel ----------
def appliquer_jorf(texte: dict, annee: int) -> None:
    if not JORF.exists():
        return
    for t in json.loads(JORF.read_text("utf-8")):
        titre = norm(t.get("titre", ""))
        if not titre.startswith("loi ") or not correspond(t.get("titre", ""), texte["cle"], annee):
            continue
        if texte["cle"] == "plf" and "securite sociale" in titre:
            continue
        num = re.search(r"\d{4}-\d+", titre)
        detail = f"Loi n° {num.group(0)}" if num else "Publiée au Journal officiel"
        avancer(texte, "promulgation", "fait", t.get("date"), detail, t.get("lien"))
        avancer(texte, "conseil", "fait", None, None)
        if texte["etapes"]["conseil"]["detail"].startswith(("Décision attendue", "Saisi", "Contrôle")):
            texte["etapes"]["conseil"]["detail"] = "Décision rendue"
        print(f"  {texte['sigle']} : loi publiée au JO du {t.get('date')}")


def promulgue(texte: dict) -> bool:
    return texte["etapes"]["promulgation"]["etat"] == "fait"


def main() -> int:
    data = json.loads(FICHIER.read_text("utf-8")) if FICHIER.exists() else {
        "annee": dt.date.today().year + 1, "textes": [nouveau_texte("plfss"), nouveau_texte("plf")]}
    annee = int(data["annee"])
    avant = json.dumps(data, ensure_ascii=False, sort_keys=True)

    try:
        dossiers = charger_an()
    except Exception as e:  # source indisponible : on garde l'existant
        print(f"Données de l'Assemblée indisponibles : {e}")
        dossiers = []

    # Passage à l'année suivante : lois de l'année promulguées + nouveaux projets déposés
    if dossiers and all(promulgue(t) for t in data["textes"]):
        suivants = [dossier_pour(dossiers, c, annee + 1) for c in ("plfss", "plf")]
        if any(suivants):
            print(f"Projets de budget {annee + 1} trouvés : le suivi passe à {annee + 1}.")
            annee += 1
            data = {"annee": annee, "textes": [nouveau_texte("plfss"), nouveau_texte("plf")]}

    for texte in data["textes"]:
        if dossiers:
            dossier = dossier_pour(dossiers, texte["cle"], annee)
            if dossier:
                appliquer_an(texte, dossier)
            else:
                print(f"  {texte['sigle']} {annee} : aucun dossier trouvé à l'Assemblée.")
        appliquer_jorf(texte, annee)
        completer(texte)

    data["annee"] = annee
    if json.dumps(data, ensure_ascii=False, sort_keys=True) == avant:
        print("Budgets : rien de nouveau.")
        return 0
    data["change_le"] = dt.date.today().isoformat()
    FICHIER.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print("Suivi des budgets mis à jour.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
