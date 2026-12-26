"""Construit le calendrier des changements et la liste des dates limites, sans saisie manuelle.

Trois origines, fusionnées sans doublon :
1. les indicateurs officiels (Smic, gaz, électricité, Livret A) : chaque valeur publiée
   devient un événement « Acté », la prochaine révision un événement « En attente »
   ou « Estimation » (Livret A calculé avec la formule légale) ;
2. les dates fixées par les textes, recalculées chaque année (soldes, changement d'heure,
   trêve hivernale, revalorisations du 1er janvier, du 1er avril et du 1er novembre,
   taxes locales…) ;
3. les annonces repérées dans les sources officielles (data/annonces.json, voir maj_annonces.py).
"""
import datetime as dt
import re
import unicodedata

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
MOIS_COURT = ["janv.", "févr.", "mars", "avril", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def fr(v, dec=2) -> str:
    return f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")


def date_courte(d: dt.date) -> str:
    return f"{'1er' if d.day == 1 else d.day} {MOIS_COURT[d.month - 1]}"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", re.sub(r"<[^>]+>", "", s or "")).encode("ascii", "ignore").decode()
    return s.lower()


def mots(s: str) -> set:
    return set(re.findall(r"[a-z0-9]{4,}", norm(s)))


def ev(d: dt.date, statut, titre, texte, themes, profils, cle, **extra) -> dict:
    return {"date": date_courte(d), "statut": statut, "titre": titre, "texte": texte, "iso": d.isoformat(),
            "themes": themes, "profils": profils, "cle": cle, **extra}


def pct(a, b) -> str:
    p = (b - a) / a * 100
    return f"{'+' if p >= 0 else '−'}{fr(abs(p), 1)} %"


def hausse(txt: str, p_positif: bool) -> str:
    return f'<span class="up">{txt}</span>' if p_positif else txt


# ---------- dates calculées ----------
def dernier_dimanche(a, m) -> dt.date:
    d = dt.date(a, m + 1, 1) - dt.timedelta(days=1) if m < 12 else dt.date(a, 12, 31)
    return d - dt.timedelta(days=(d.weekday() - 6) % 7)


def mercredis(a, m) -> list:
    d = dt.date(a, m, 1)
    d += dt.timedelta(days=(2 - d.weekday()) % 7)
    out = []
    while d.month == m:
        out.append(d)
        d += dt.timedelta(days=7)
    return out


def soldes_hiver(a) -> dt.date:
    w = mercredis(a, 1)
    return w[1] if w[1].day <= 12 else w[0]


def soldes_ete(a) -> dt.date:
    w = mercredis(a, 6)
    return w[-1] if w[-1].day <= 28 else w[-2]


# ---------- événements issus des indicateurs ----------
def evenements_indicateurs(ind: dict, debut: dt.date, fin: dt.date, auj: dt.date) -> list:
    out = []

    def points(cle):
        s = ind.get(cle) or {}
        h = sorted({tuple(x) for x in s.get("historique", [])} | ({(s["depuis"], s["valeur"])} if s.get("depuis") else set()))
        return [(dt.date.fromisoformat(d), float(v)) for d, v in h]

    p = points("smic")
    for (d0, v0), (d1, v1) in zip(p, p[1:]):
        if debut <= d1 <= fin:
            out.append(ev(d1, "acte", f"Smic : {pct(v0, v1)}",
                          f"Le Smic horaire brut passe de {fr(v0)} € à {fr(v1)} €, soit environ {fr(v1 * 151.67, 0)} € brut par mois pour 35 heures.",
                          ["travail"], ["salaries"], "smic"))
    p = points("gaz")
    for (d0, v0), (d1, v1) in zip(p, p[1:]):
        if debut <= d1 <= fin and (d1.year * 12 + d1.month) - (d0.year * 12 + d0.month) == 1:
            out.append(ev(d1, "acte", f"Gaz : prix repère {hausse(pct(v0, v1), v1 > v0)}",
                          f"Le kWh de gaz pour le chauffage passe de {fr(v0, 4)} € à {fr(v1, 4)} € (prix repère de la CRE, zone GRDF). Les offres à prix fixe ne bougent pas.",
                          ["energie"], ["tous", "logement"], "gaz"))
    p = points("electricite")
    for (d0, v0), (d1, v1) in zip(p, p[1:]):
        if debut <= d1 <= fin:
            out.append(ev(d1, "acte", f"Électricité : Tarif Bleu {hausse(pct(v0, v1), v1 > v0)}",
                          f"Le kWh en option Base passe de {fr(v0, 4)} € à {fr(v1, 4)} € (6 kVA, tarif réglementé d'EDF).",
                          ["energie"], ["tous", "logement"], "electricite"))
    p = points("timbre")
    for (d0, v0), (d1, v1) in zip(p, p[1:]):
        if debut <= d1 <= fin and abs(v1 - v0) > 1e-9:
            out.append(ev(d1, "acte", f"Timbre : {hausse(fr(v1) + ' €', v1 > v0)} la lettre verte",
                          f"Le prix de la Lettre verte de 20 g passe de {fr(v0)} € à {fr(v1)} € ({pct(v0, v1)}), selon la grille de La Poste.",
                          ["consommation"], ["tous"], "timbre"))
    p = points("livret_a")
    for (d0, v0), (d1, v1) in zip(p, p[1:]):
        if debut <= d1 <= fin and abs(v1 - v0) > 1e-9:
            out.append(ev(d1, "acte", f"Livret A et LDDS : {fr(v1, 1)} %",
                          f"Le taux passe de {fr(v0, 1)} % à {fr(v1, 1)} %, fixé par arrêté au Journal officiel.",
                          ["epargne"], ["epargnants"], "livret_a"))

    # Prochaines révisions
    connus = {c: {d for d, _ in points(c)} for c in ("smic", "gaz", "electricite", "livret_a")}
    nj = dt.date(auj.year + 1, 1, 1)
    if debut <= nj <= fin and nj not in connus["smic"]:
        out.append(ev(nj, "annonce", "Smic : revalorisation légale",
                      "Hausse automatique selon l'inflation et le salaire horaire ouvrier, fixée par décret publié mi-décembre au Journal officiel.",
                      ["travail"], ["salaries"], "smic"))
    nm = dt.date(auj.year + (auj.month == 12), auj.month % 12 + 1, 1)
    if debut <= nm <= fin and nm not in connus["gaz"]:
        out.append(ev(nm, "attente", f"Gaz : prix repère de {MOIS[nm.month - 1]}",
                      "Nouveau prix repère publié par la Commission de régulation de l'énergie avant le début du mois.",
                      ["energie"], ["tous", "logement"], "gaz"))
    for rev in (dt.date(auj.year, 2, 1), dt.date(auj.year, 8, 1), dt.date(auj.year + 1, 2, 1)):
        if not (rev > auj and debut <= rev <= fin):
            continue
        if rev not in connus["electricite"]:
            out.append(ev(rev, "attente", "Électricité : Tarif Bleu",
                          "Mouvement des tarifs réglementés d'EDF, sur proposition de la CRE publiée environ deux semaines avant.",
                          ["energie"], ["tous", "logement"], "electricite"))
        la = ind.get("livret_a") or {}
        est = la.get("estimation") or {}
        if rev not in connus["livret_a"]:
            if est.get("pour") == rev.isoformat():
                act = float(la.get("valeur") or 0)
                sens = "stable" if abs(est["taux"] - act) < 1e-9 else ("en hausse" if est["taux"] > act else "en baisse")
                out.append(ev(rev, "estim", f"Livret A et LDDS : environ {fr(est['taux'], 1)} %",
                              f"Calcul selon la formule légale ({est['mois_inflation']} mois sur 6 connus) : {sens} par rapport à {fr(act, 1)} %. "
                              "Le taux officiel est fixé mi-janvier ou mi-juillet.".replace("mi-janvier ou mi-juillet", "mi-janvier" if rev.month == 2 else "mi-juillet"),
                              ["epargne"], ["epargnants"], "livret_a"))
            else:
                out.append(ev(rev, "attente", "Livret A et LDDS : révision du taux",
                              "Taux calculé par la Banque de France selon la formule légale, puis fixé par arrêté au Journal officiel.",
                              ["epargne"], ["epargnants"], "livret_a"))
    return out


# ---------- dates fixées par les textes ----------
def evenements_regles(debut: dt.date, fin: dt.date, budgets: dict) -> list:
    out = []
    for a in range(debut.year, fin.year + 1):
        regles = [
            ev(dernier_dimanche(a, 3), "acte", "Passage à l'heure d'été",
               "Dans la nuit de samedi à dimanche, à 2 h, on avance les montres d'une heure.", ["consommation"], ["tous"], "heure"),
            ev(dernier_dimanche(a, 10), "acte", "Passage à l'heure d'hiver",
               "Dans la nuit de samedi à dimanche, à 3 h, on recule les montres d'une heure.", ["consommation"], ["tous"], "heure"),
            ev(soldes_hiver(a), "acte", "Début des soldes d'hiver",
               "Pour quatre semaines dans la plupart des départements (dates différentes dans certains départements frontaliers et d'outre-mer).",
               ["consommation"], ["tous"], "soldes"),
            ev(soldes_ete(a), "acte", "Début des soldes d'été",
               "Pour quatre semaines dans la plupart des départements (dates différentes dans certains départements frontaliers et d'outre-mer).",
               ["consommation"], ["tous"], "soldes"),
            ev(dt.date(a, 11, 1), "acte", "Début de la trêve hivernale",
               "Jusqu'au 31 mars, les expulsions locatives sont suspendues et les fournisseurs ne peuvent pas couper l'électricité ni le gaz.",
               ["logement"], ["logement"], "treve"),
            ev(dt.date(a, 3, 31), "acte", "Fin de la trêve hivernale",
               "À partir du 1er avril, les expulsions locatives et les coupures d'énergie pour impayés redeviennent possibles.",
               ["logement"], ["logement"], "treve"),
            ev(dt.date(a, 4, 1), "annonce", "Aides de la Caf revalorisées",
               "RSA, allocations familiales et prime d'activité sont revalorisés chaque 1er avril selon l'inflation.",
               ["aides"], ["familles"], "caf"),
            ev(dt.date(a, 11, 1), "annonce", "Retraites complémentaires Agirc-Arrco",
               "Revalorisation annuelle des pensions complémentaires des salariés du privé, décidée en octobre par les partenaires sociaux.",
               ["retraite"], ["retraites"], "agirc"),
            ev(dt.date(a, 1, 1), "annonce", "Plafond de la Sécurité sociale",
               "Nouveau plafond annuel, fixé par arrêté en fin d'année. Il sert au calcul de nombreuses cotisations et indemnités.",
               ["travail"], ["salaries"], "pass"),
        ]
        if budgets.get("annee") == a:
            regles.append(ev(dt.date(a, 1, 1), "attente", "Retraites de base et barème de l'impôt",
                             "Revalorisation des pensions de base et indexation du barème de l'impôt : suspendues au vote des budgets.",
                             ["retraite", "impots"], ["retraites", "salaries"], "budget_mesures",
                             budget=["plfss", "plf"], texte_base="Revalorisation des pensions de base et indexation du barème de l'impôt :"))
        out += [e for e in regles if debut <= dt.date.fromisoformat(e["iso"]) <= fin]
    return out


def demarches_regles(debut: dt.date, fin: dt.date, ind: dict, auj: dt.date) -> list:
    out = []
    for a in range(debut.year, fin.year + 1):
        out += [
            {"iso": f"{a}-10-15", "titre": "Payer la taxe foncière",
             "texte": "Date limite pour un paiement par chèque ou en espèces ; quelques jours de plus en ligne.",
             "profils": ["proprietaires", "logement"], "url": "https://www.impots.gouv.fr/particulier/questions/quelles-sont-les-dates-limites-de-paiement-de-mes-impots-locaux",
             "source": "impots.gouv.fr"},
            {"iso": f"{a}-12-15", "titre": "Taxe d'habitation sur les résidences secondaires",
             "texte": "Date limite de paiement pour les avis concernés ; quelques jours de plus en ligne.",
             "profils": ["proprietaires", "logement"], "url": "https://www.impots.gouv.fr/particulier/questions/quelles-sont-les-dates-limites-de-paiement-de-mes-impots-locaux",
             "source": "impots.gouv.fr"},
        ]
    la = ind.get("livret_a") or {}
    est = la.get("estimation") or {}
    if est and float(est.get("taux", 0)) > float(la.get("valeur") or 0):
        rev = dt.date.fromisoformat(est["pour"])
        veille = rev - dt.timedelta(days=1)
        out.append({"iso": veille.isoformat(), "titre": "Verser sur son Livret A avant la révision du taux",
                    "texte": "Les intérêts sont calculés par quinzaine : un versement fait avant la fin du mois compte dès la quinzaine suivante.",
                    "profils": ["epargnants"], "url": "https://www.service-public.gouv.fr/particuliers/vosdroits/F2365",
                    "source": "service-public.gouv.fr"})
    return [d for d in out if debut.isoformat() <= d["iso"] <= fin.isoformat()]


# ---------- assemblage ----------
def proche(a: dict, b: dict) -> bool:
    if a["iso"] != b["iso"]:
        return False
    ma, mb = mots(a["titre"]), mots(b["titre"])
    return bool(ma and mb) and (len(ma & mb) / min(len(ma), len(mb)) >= 0.5)


def composer(auj: dt.date, ind: dict, budgets: dict, annonces: dict) -> tuple[list, list]:
    debut = dt.date(auj.year - 1, auj.month, 1)
    fin = dt.date(auj.year + 1, auj.month, 28)
    auto = evenements_indicateurs(ind, debut, fin, auj) + evenements_regles(debut, fin, budgets)
    externes = [dict(e) for e in annonces.get("evenements", []) if e.get("type", "changement") == "changement"]
    for e in externes:
        e.setdefault("date", date_courte(dt.date.fromisoformat(e["iso"])))
    # Un indicateur officiel ou un résultat de calcul l'emporte sur une annonce ; une annonce précise l'emporte sur une règle générale
    fiables = [e for e in auto if e["statut"] == "acte" and e["cle"] in ("smic", "gaz", "electricite", "livret_a", "timbre")]
    externes = [e for e in externes if not any(proche(e, f) for f in fiables)]
    auto = [e for e in auto if e in fiables or not any(proche(e, x) for x in externes)]
    tous = sorted(auto + externes, key=lambda e: (e["iso"], 0 if e["statut"] == "acte" else 1))

    par_mois = {}
    for e in tous:
        par_mois.setdefault(e["iso"][:7], []).append(e)
    calendrier = [{"mois": MOIS[int(k[5:]) - 1].capitalize(), "annee": k[:4], "evenements": v} for k, v in sorted(par_mois.items())]

    dem = demarches_regles(dt.date(auj.year - 1, 1, 1), fin, ind, auj)
    for e in annonces.get("evenements", []):
        if e.get("type") == "demarche":
            dem.append({"iso": e["iso"], "titre": re.sub(r"<[^>]+>", "", e["titre"]), "texte": re.sub(r"<[^>]+>", "", e["texte"]),
                        "profils": e.get("profils", ["tous"]), "url": e.get("source_url") or "https://www.service-public.gouv.fr/",
                        "source": re.sub(r"^https?://(www\.)?([^/]+).*", r"\2", e.get("source_url") or "service-public.gouv.fr")})
    uniques = []
    for d in sorted(dem, key=lambda d: d["iso"]):
        if not any(proche(d, u) for u in uniques):
            uniques.append(d)
    return calendrier, uniques
