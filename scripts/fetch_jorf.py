"""Récupère les derniers Journaux officiels via l'API Légifrance (portail PISTE)
et garde les textes qui touchent au quotidien des particuliers.

Variables d'environnement : PISTE_CLIENT_ID, PISTE_CLIENT_SECRET.
Sortie : data/jorf.json (liste triée du plus récent au plus ancien).
"""
import datetime as dt
import json
import os
import pathlib
import re
import sys
import unicodedata

import requests

# Production d'abord ; si PISTE ne reconnaît pas les identifiants, on tente le bac à sable
ENVIRONNEMENTS = [
    ("production", "https://oauth.piste.gouv.fr/api/oauth/token",
     "https://api.piste.gouv.fr/dila/legifrance/lf-engine-app"),
    ("sandbox", "https://sandbox-oauth.piste.gouv.fr/api/oauth/token",
     "https://sandbox-api.piste.gouv.fr/dila/legifrance/lf-engine-app"),
]
API = ENVIRONNEMENTS[0][2]
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "jorf.json"
NB_JO = 7          # nombre de derniers JO examinés à chaque passage
GARDER_JOURS = 45  # ancienneté maximale des textes conservés
MAX_TEXTES = 40

# Mots-clés (sans accents, en minuscules) qui signalent un texte utile aux particuliers
MOTS = [
    "tarifs reglementes", "tarif reglemente", "prix de vente", "prix repere",
    "smic", "salaire minimum", "electricite", "gaz naturel", "carburant",
    "livret a", "epargne reglementee", "livret d'epargne", "impot sur le revenu",
    "bareme", "retraite", "pension", "allocations familiales", "allocation de logement",
    "rsa", "revenu de solidarite", "prime d'activite", "loyer", "aide personnalisee au logement",
    "cheque energie", "malus", "bonus ecologique", "permis de conduire", "revalorisation",
    "consommateur", "tarifs postaux", "service universel postal", "assurance chomage",
    "conge", "franchise", "participation forfaitaire", "ticket moderateur",
    "loi de finances", "financement de la securite sociale", "tabacs manufactures",
    "complementaire sante", "contrat d'assurance", "credit a la consommation",
    "taux d'usure", "taux de l'interet legal", "plafond de la securite sociale",
]
# Textes trop techniques ou sans effet direct pour les particuliers
EXCLURE = [
    "nomination", "cessation de fonctions", "delegation de signature", "admission",
    "liste d'aptitude", "tableau d'avancement", "promotion", "concours", "jury",
    "naturalisation", "avis de vacance", "election", "statut particulier",
    "personnes autorisees a exercer", "specialites pharmaceutiques", "titre iii de la liste",
    "inscription du", "inscription de la", "conditions d'inscription", "dotations regionales",
    "agences regionales de sante", "convention collective", "appellation d'origine",
    "cadre de placement", "restructuration des services", "programmes scientifiques",
    "l. 162-22-7", "credits attribues", "autorisant l'approbation", "autorisant la ratification",
    "organisation du ministere", "debits de tabac",
]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return s.lower()


def utile(titre: str) -> bool:
    t = norm(titre)
    if any(x in t for x in EXCLURE):
        return False
    if not re.match(r"^(loi|decret|arrete|ordonnance|deliberation)", t):
        return False
    if t.startswith("loi "):  # les lois sont rares : on les garde toutes (hors traités)
        return True
    return any(m in t for m in MOTS)


def jeton() -> str:
    global API
    derniere = None
    for nom, token_url, api_url in ENVIRONNEMENTS:
        try:
            tok = demander_jeton(token_url)
        except requests.HTTPError as e:
            derniere = e
            continue
        API = api_url
        print(f"Environnement PISTE utilisé : {nom}")
        return tok
    raise derniere


def demander_jeton(token_url: str) -> str:
    r = requests.post(
        token_url,
        data={
            "grant_type": "client_credentials",
            "client_id": os.environ["PISTE_CLIENT_ID"].strip(),
            "client_secret": os.environ["PISTE_CLIENT_SECRET"].strip(),
            "scope": "openid",
        },
        timeout=60,
    )
    if r.status_code >= 400:
        # La réponse d'erreur OAuth ne contient pas les identifiants, seulement le motif
        print(f"Refus de PISTE sur {token_url} (HTTP {r.status_code}) : {r.text[:120]}")
        print(f"Longueurs reçues : id={len(os.environ['PISTE_CLIENT_ID'])} car., "
              f"secret={len(os.environ['PISTE_CLIENT_SECRET'])} car.")
    r.raise_for_status()
    return r.json()["access_token"]


def appel(chemin: str, corps: dict, tok: str) -> dict:
    r = requests.post(
        API + chemin,
        json=corps,
        headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"},
        timeout=90,
    )
    if r.status_code >= 400:
        print(f"  {chemin} {corps} -> HTTP {r.status_code} : {r.text[:300]}")
    r.raise_for_status()
    return r.json()


def parcourir(o):
    """Parcourt récursivement un JSON et renvoie tous les dictionnaires."""
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from parcourir(v)
    elif isinstance(o, list):
        for v in o:
            yield from parcourir(v)


def date_iso(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):  # millisecondes depuis 1970
        return dt.datetime.fromtimestamp(v / 1000, dt.timezone.utc).date().isoformat()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(v))
    return "-".join(m.groups()) if m else None


def titre_de(d: dict) -> str | None:
    for k in ("titre", "title", "titreTexte", "titreFull", "label"):
        if isinstance(d.get(k), str) and d[k].strip():
            return re.sub(r"\s+", " ", d[k]).strip()
    return None


def main() -> int:
    if not os.environ.get("PISTE_CLIENT_ID") or not os.environ.get("PISTE_CLIENT_SECRET"):
        print("Secrets PISTE absents : Journal officiel non mis à jour.")
        return 0

    anciens = json.loads(OUT.read_text("utf-8")) if OUT.exists() else []
    tok = jeton()
    print("Jeton PISTE obtenu.")

    derniers = appel("/consult/lastNJo", {"nbElement": NB_JO}, tok)
    conteneurs = []
    for d in parcourir(derniers):
        cid = d.get("id")
        if isinstance(cid, str) and cid.startswith("JORFCONT"):
            jour = date_iso(d.get("dateParution") or d.get("datePubli") or d.get("date"))
            conteneurs.append((cid, jour))
    conteneurs = list(dict.fromkeys(conteneurs))
    print(f"{len(conteneurs)} Journaux officiels trouvés : {[c[1] for c in conteneurs]}")
    if not conteneurs:
        print("Réponse inattendue de lastNJo, clés :", list(derniers)[:20])

    trouves = {}
    for cid, jour in conteneurs:
        contenu = None
        for corps in ({"id": cid, "pageNumber": 1, "pageSize": 500}, {"id": cid}):
            try:
                contenu = appel("/consult/jorfCont", corps, tok)
                break
            except requests.HTTPError:
                continue
        if contenu is None:
            continue
        nb = 0
        for d in parcourir(contenu):
            tid = d.get("id") or d.get("cid")
            titre = titre_de(d)
            if not (isinstance(tid, str) and tid.startswith("JORFTEXT") and titre):
                continue
            nb += 1
            if utile(titre):
                trouves[tid] = {
                    "id": tid,
                    "titre": titre,
                    "date": jour or date_iso(d.get("datePubli") or d.get("dateParution")),
                    "lien": f"https://www.legifrance.gouv.fr/jorf/id/{tid}",
                }
        print(f"  JO du {jour} : {nb} textes lus")

    limite = (dt.date.today() - dt.timedelta(days=GARDER_JOURS)).isoformat()
    tous = {t["id"]: t for t in anciens}
    for tid, t in trouves.items():  # garde le résumé déjà généré
        tous[tid] = {**tous.get(tid, {}), **t}
    # On refiltre aussi les anciens textes, pour appliquer les règles à jour
    liste = [t for t in tous.values()
             if (t.get("date") or "9999") >= limite and utile(t["titre"])]
    liste.sort(key=lambda t: (t.get("date") or "", t["titre"]), reverse=True)
    liste = liste[:MAX_TEXTES]

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(liste, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"{len(trouves)} textes utiles ce passage, {len(liste)} conservés.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
