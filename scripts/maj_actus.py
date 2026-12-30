"""Bloc « Actualités » des six sites du réseau ABD PARTNERS.

Chaque matin : lit les sources validées par le propriétaire (flux RSS, Journal officiel déjà
téléchargé, pages d'actualités), classe chaque nouvelle actualité par site avec l'IA gratuite de
Cloudflare, rédige une phrase de résumé pour les sources publiques (Licence Ouverte) et publie
`public/actus/<site>.json` (lu par les autres sites, CORS ouvert dans `public/_headers`).

Règles :
- presse et organismes privés : titre + lien seulement, jamais de résumé ;
- un résumé ne cite aucun chiffre absent du texte source ;
- 4 actualités maximum par site, jamais la même sur deux sites ;
- une actualité de plus de 60 jours disparaît.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import json
import pathlib
import re
import sys
import time
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ia  # noqa: E402
import maj_annonces as ma  # noqa: E402  (lecture de pages, navigateur Cloudflare, texte_html)

ROOT = pathlib.Path(__file__).resolve().parent.parent
ETAT = ROOT / "data" / "actus.json"
SORTIE = ROOT / "public" / "actus"
UA = ma.UA
AUJ = dt.date.today()
GARDER_JOURS = 60
PAR_SITE = 4
NOUVEAUX_PAR_SOURCE = 4
FIN = time.time() + 14 * 60  # budget de temps : le reste attend demain

SITES = {
    "cdj": ("CompteurDeJours", "jours ouvrés, congés payés, jours fériés, délais légaux et durée du travail",
            ["Jours fériés", "Congés", "Délais", "Temps de travail"]),
    "ce": ("ChoixEntreprises", "création d'entreprise, statuts juridiques, micro-entreprise, cotisations sociales des indépendants, fiscalité des entreprises",
           ["Création", "Statuts", "Micro-entreprise", "Cotisations", "Fiscalité", "Aides"]),
    "ech": ("L'Échéancier", "ce qui change pour les particuliers en France : logement, énergie, impôts, travail, santé, famille, retraite, transport, consommation",
            ["Logement", "Énergie", "Impôts", "Travail", "Santé", "Famille", "Retraite", "Transport", "Consommation", "Loi"]),
    "esn": ("ESNPilot", "marché des ESN et du conseil informatique, indice et convention Syntec, protection des données (RGPD), facturation électronique, obligations des sociétés de services",
            ["Marché", "Conjoncture", "Indice Syntec", "Convention Syntec", "Données", "Facturation", "Obligations"]),
    "abd": ("ABD PARTNERS", "emploi, marché du travail, chômage, tensions de recrutement, salaires, recrutement des cadres, obligations des employeurs",
            ["Emploi", "Marché du travail", "Chômage", "Cadres", "Salaires", "Employeurs"]),
    "izy": ("Izycopro", "copropriété : syndic, charges, assemblée générale, travaux et rénovation énergétique des immeubles, aides aux copropriétés, jurisprudence",
            ["Copropriété", "Syndic", "Travaux", "Aides", "Jurisprudence", "Assemblée générale", "Énergie"]),
}

SP_PART = "https://www.service-public.gouv.fr/abonnements/rss/actu-actualites-particuliers.rss"
SP_PRO = "https://www.service-public.gouv.fr/abonnements/rss/actu-actu-pro.rss"

# licence : "ouverte" (résumé autorisé, source citée) ou "lien" (titre + lien seulement)
SOURCES = [
    dict(id="sp-part", nom="Service-Public.fr", type="rss", urls=[SP_PART], licence="ouverte", sites=["cdj", "ech", "izy"]),
    dict(id="sp-pro", nom="Entreprendre.Service-Public.fr", type="rss", urls=[SP_PRO], licence="ouverte", sites=["ce", "esn", "abd", "cdj"]),
    dict(id="jorf", nom="Journal officiel", type="jorf", licence="ouverte", sites=["cdj", "esn", "izy"]),
    dict(id="annonces", nom="L'Échéancier", type="annonces", licence="ouverte", sites=["ech"]),
    dict(id="insee", nom="Insee", type="rss", urls=["https://www.insee.fr/fr/flux/2"], licence="ouverte", sites=["esn", "abd"]),
    dict(id="urssaf", nom="Urssaf", type="page", licence="ouverte", sites=["ce"],
         urls=["https://www.urssaf.org/accueil/espace-medias/communiques-et-dossiers-de-presse.html",
               "https://www.urssaf.fr/accueil/actualites/toute-l-actualite.html"]),
    dict(id="boss", nom="Bulletin officiel de la Sécurité sociale", type="page", licence="ouverte", sites=["ce", "abd"],
         urls=["https://boss.gouv.fr/portail/accueil/actualites.html", "https://boss.gouv.fr/portail/accueil.html"]),
    dict(id="impots", nom="impots.gouv.fr", type="page", licence="ouverte", sites=["ce"],
         urls=["https://www.impots.gouv.fr/professionnel", "https://www.impots.gouv.fr/actualites"]),
    dict(id="numeum", nom="Numeum", type="sitemap", licence="lien", sites=["esn"], tag="Marché",
         urls=["https://numeum.fr/post-sitemap.xml", "https://numeum.fr/post-sitemap2.xml", "https://numeum.fr/etudes-sitemap.xml"]),
    dict(id="syntec", nom="Fédération Syntec", type="unique", licence="lien", sites=["esn"],
         urls=["https://www.syntec.fr/indice-syntec/"]),
    dict(id="cnil", nom="CNIL", type="page", licence="ouverte", sites=["esn"], urls=["https://www.cnil.fr/fr/actualites"]),
    dict(id="francetravail", nom="France Travail", type="page", licence="ouverte", sites=["abd"], tag="Marché du travail",
         urls=["https://www.francetravail.org/statistiques-analyses/", "https://www.francetravail.org/statistiques-analyses/entreprises.html"]),
    dict(id="apec", nom="Apec", type="page", licence="lien", sites=["abd"], tag="Cadres",
         urls=["https://corporate.apec.fr/toutes-nos-etudes", "https://corporate.apec.fr/home/nos-etudes/toutes-nos-etudes.html"]),
    dict(id="anil", nom="ANIL", type="page", licence="ouverte", sites=["izy"], urls=["https://www.anil.org/actualites/", "https://www.anil.org/"]),
    dict(id="anah", nom="Anah", type="page", licence="ouverte", sites=["izy"], urls=["https://www.anah.gouv.fr/actualites", "https://www.anah.gouv.fr/"]),
    dict(id="logement", nom="Ministère du Logement", type="page", licence="ouverte", sites=["izy"],
         urls=["https://www.ecologie.gouv.fr/actualites", "https://www.ecologie.gouv.fr/"]),
]

JORF_MOTS = {
    "cdj": ("jour férié", "jours fériés", "congé", "délai", "durée du travail", "journée de solidarité", "repos"),
    "esn": ("1486", "syntec", "bureaux d'études techniques", "ingénieurs-conseils", "facturation électronique", "données à caractère personnel"),
    "izy": ("copropriét", "syndic", "immeubles bâtis", "fonds de travaux", "plan pluriannuel de travaux", "rénovation énergétique"),
}

MENU = ("accueil", "contact", "connexion", "mentions légales", "plan du site", "newsletter", "recrutement", "cookies",
        "accessibilité", "rechercher", "nous contacter", "faq", "en savoir plus", "lire la suite", "voir plus", "toutes les actualités")

MOIS_FR = ma.MOIS_FR
EVENEMENT = (r"podcast|episode|salon|edition|participants|anniversaire|\d+ ans d|\btour\b|webinaire|gitex|mentorat|"
             r"soiree|trophee|prix |remise|inscri|nomination|elu |election|assemblee generale|rejoignez|bilan carbone")
THEME_ECH = {"logement": "Logement", "energie": "Énergie", "impots": "Impôts", "travail": "Travail", "sante": "Santé",
             "famille": "Famille", "retraite": "Retraite", "transport": "Transport", "consommation": "Consommation",
             "aides": "Famille", "epargne": "Consommation"}


def cle(url: str) -> str:
    u = re.sub(r"[?#].*$", "", url.strip())
    return hashlib.sha1(u.encode()).hexdigest()[:12]


def propre(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


# ---------- lecture ----------

def bloque(page: str) -> bool:
    """Page de vérification anti-robots (courte, avec un captcha) plutôt que le vrai contenu."""
    t = ma.texte_html(page)
    return len(t) < 1500 and re.search(r"(?i)captcha|vérifi\w+ que vous|are you human|verify you are", t) is not None


def obtenir(url: str) -> str | None:
    """HTML brut : requête directe, sinon navigateur de Cloudflare (sites qui refusent GitHub)."""
    try:
        r = requests.get(url, headers=UA, timeout=25)
        if r.status_code == 200 and len(r.text) > 2000 and not bloque(r.text):
            return r.text
        print(f"  {url} : HTTP {r.status_code}, essai par le navigateur")
    except requests.RequestException as e:
        print(f"  {url} : {e.__class__.__name__}, essai par le navigateur")
    if time.time() > FIN:
        return None
    contenu = ma.lire_par_cloudflare(url)
    if contenu and not bloque(contenu):
        return contenu
    return None


def date_texte(s: str) -> str | None:
    s = ma.norm(s)
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b", s)
    if m:
        try:
            return dt.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        except ValueError:
            pass
    m = re.search(r"\b(\d{1,2})(?:er)? (" + "|".join(ma.MOIS) + r") (20\d\d)\b", s)
    if m:
        try:
            return dt.date(int(m[3]), ma.MOIS.index(m[2]) + 1, int(m[1])).isoformat()
        except ValueError:
            pass
    m = re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", s)
    if m:
        try:
            return dt.date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError:
            pass
    return None


def lire_rss(src: dict) -> list[dict]:
    for url in src["urls"]:
        try:
            r = requests.get(url, headers=UA, timeout=45)
            r.raise_for_status()
            racine = ET.fromstring(r.content)
        except Exception as e:  # flux indisponible
            print(f"  {src['id']} : flux {url} illisible ({e.__class__.__name__})")
            continue
        out = []
        for it in racine.iter("item"):
            titre, lien = propre(it.findtext("title") or ""), (it.findtext("link") or "").strip()
            if not (titre and lien):
                continue
            date = None
            pub = it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date")
            if pub:
                try:
                    date = email.utils.parsedate_to_datetime(pub).date().isoformat()
                except (TypeError, ValueError):
                    date = (pub[:10] if re.match(r"\d{4}-\d\d-\d\d", pub) else None)
            out.append(dict(titre=titre, url=lien, date=date, texte=propre(it.findtext("description") or "")[:1500]))
        print(f"  {src['id']} : {len(out)} éléments dans le flux")
        return out[:25]
    return []


def liens_page(src: dict) -> list[dict]:
    """Liens d'articles d'une page d'actualités : texte assez long, même site, chemin profond."""
    for url in src["urls"]:
        brut = obtenir(url)
        if not brut:
            continue
        hote = urlparse(url).netloc.replace("www.", "")
        vus, out = set(), []
        for m in re.finditer(r'(?is)<a\b[^>]*href="([^"#]+)"[^>]*>(.*?)</a>', brut):
            href, texte = urljoin(url, html.unescape(m[1])), propre(m[2])
            p = urlparse(href)
            if not (25 <= len(texte) <= 220) or hote not in p.netloc or p.path.count("/") < 2:
                continue
            if href.rstrip("/") == url.rstrip("/") or any(ma.norm(texte).startswith(x) for x in MENU):
                continue
            if href in vus:
                continue
            vus.add(href)
            autour = propre(brut[max(0, m.start() - 500): m.end() + 500])
            date = date_texte(autour)
            if not date or date > AUJ.isoformat():  # une actualité porte une date ; une rubrique, non
                continue
            out.append(dict(titre=texte, url=href, date=date, texte=""))
        if len(out) >= 3:
            print(f"  {src['id']} : {len(out)} liens candidats sur {url}")
            return out[:40]
        print(f"  {src['id']} : trop peu de liens sur {url}")
    return []


def lire_sitemap(src: dict) -> list[dict]:
    """Sites WordPress sans page d'actualités lisible : pages les plus récentes du plan du site (lastmod)."""
    entrees = []
    for url in src["urls"]:
        try:
            r = requests.get(url, headers=UA, timeout=25)
            r.raise_for_status()
            racine = ET.fromstring(r.content)
        except Exception as e:  # plan du site indisponible
            print(f"  {src['id']} : {url} illisible ({e.__class__.__name__})")
            continue
        for u in racine.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}url"):
            loc = (u.findtext("{http://www.sitemaps.org/schemas/sitemap/0.9}loc") or "").strip()
            mod = (u.findtext("{http://www.sitemaps.org/schemas/sitemap/0.9}lastmod") or "")[:10]
            if loc and re.match(r"20\d\d-\d\d-\d\d", mod):
                entrees.append((mod, loc))
    entrees.sort(reverse=True)
    out = []
    for mod, loc in entrees[:6]:
        titre = ""
        try:
            r = requests.get(loc, headers=UA, timeout=25)
            m = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", r.text) or re.search(r"(?is)<title>(.*?)</title>", r.text)
            titre = re.sub(r"\s*[-|–]\s*Numeum\s*$", "", propre(m[1])) if m else ""
        except requests.RequestException:
            pass
        if len(titre) >= 15:
            out.append(dict(titre=titre, url=loc, date=mod, texte=""))
    print(f"  {src['id']} : {len(out)} pages récentes dans le plan du site")
    return out


def lire_jorf() -> list[dict]:
    try:
        textes = json.loads((ROOT / "data" / "jorf.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for t in textes:
        titre = t.get("titre", "")
        n = ma.norm(titre + " " + json.dumps(t.get("resume") or {}, ensure_ascii=False))
        sites = [s for s, mots in JORF_MOTS.items() if any(ma.norm(m) in n for m in mots)]
        if not sites:
            continue
        r = t.get("resume") or {}
        texte = " ".join(str(v) for v in r.values()) if isinstance(r, dict) else str(r)
        out.append(dict(titre=titre, url=t.get("lien", ""), date=t.get("date"), texte=texte[:1500], sites_possibles=sites))
    return out


def lire_annonces() -> list[dict]:
    try:
        evs = json.loads((ROOT / "data" / "annonces.json").read_text(encoding="utf-8")).get("evenements", [])
    except (OSError, ValueError):
        return []
    evs = [e for e in evs if e.get("ajoute_le") and e.get("source_url") and e.get("origine") != "manuel"]
    evs.sort(key=lambda e: e["ajoute_le"], reverse=True)
    out = []
    for e in evs[:12]:
        out.append(dict(titre=e.get("titre", ""), url=e["source_url"], date=e["ajoute_le"], texte=e.get("texte", ""),
                        source=nom_source(e["source_url"]),
                        resume_pret=e.get("texte", ""), tag_pret={"ech": THEME_ECH.get((e.get("themes") or [""])[0], "Loi")}))
    return out


def nom_source(url: str) -> str:
    h = re.sub(r"^https?://(www\.)?", "", url or "").split("/")[0]
    return {"legifrance.gouv.fr": "Journal officiel", "info.gouv.fr": "info.gouv.fr",
            "service-public.gouv.fr": "Service-Public.fr"}.get(h, h)


def lire_unique(src: dict) -> list[dict]:
    """Page qui change en place (indice Syntec) : une actualité par nouvelle valeur publiée."""
    url = src["urls"][0]
    brut = obtenir(url)
    if not brut:
        return []
    texte = ma.texte_html(brut)
    vus = []
    for m in re.finditer(r"(?i)\b(" + "|".join(MOIS_FR) + r")\s+(20\d\d)\s*[|:\-–]?\s*(\d{3},\d)\b", texte):
        mois_i, an = [x.lower() for x in MOIS_FR].index(m[1].lower()) + 1, int(m[2])
        if an >= AUJ.year - 1:  # écarte les mentions historiques (« contrats signés avant août 2022 »)
            vus.append((an, mois_i, m[3]))
    if not vus:
        print("  syntec : valeur introuvable")
        return []
    an, mois_i, valeur = max(vus)
    nom = MOIS_FR[mois_i - 1]
    de = "d'" if nom[0] in "aeiouéèâ" else "de "
    return [dict(titre=f"Indice Syntec {de}{nom} {an} : {valeur}", url=url + f"#{nom}-{an}", date=None, texte="",
                 tag_pret={"esn": "Indice Syntec"}, resume_pret="")]


# ---------- IA ----------

CONSIGNE = """Tu tries des actualités pour des sites d'information français. Pour chaque actualité fournie, réponds en JSON :
[{"id": "...", "sites": {"<code site>": "<thème>"}, "resume": "..."}]
- "sites" : uniquement les sites (parmi ceux autorisés pour cette actualité) dont le public est directement concerné ; {} si aucun.
  Le thème est choisi EXACTEMENT dans la liste du site.
- Ne retiens que de vraies actualités : une annonce, une nouvelle règle, une publication ou une étude récente. Écarte les rubriques
  et pages de service permanentes (« Créer votre espace », « Téléphones et applications »…), les menus, offres d'emploi,
  événements internes, webinaires, nominations, sujets régionaux ou d'outre-mer : sites = {}.
- Sois strict : le sujet doit correspondre exactement à la description du site. En cas de doute, sites = {}.
- Exception : si "source_specialisee" vaut true, la source publie déjà pour ce public (Apec pour les cadres, Numeum pour le
  numérique, France Travail pour l'emploi) : retiens toute étude, publication, chiffre ou communiqué sur ce sujet, et écarte
  seulement podcasts, événements, salons, tournées, anniversaires et vie interne de l'organisme.
- "resume" : une phrase complète et neutre de 12 à 25 mots, en français, écrite avec tes mots à partir du texte fourni, sans recopier,
  sans aucun chiffre ni date absents du texte. Si "resume_interdit" vaut true, ou si le texte est vide, mets "".
Réponds uniquement par le JSON."""


def classer(items: list[dict]) -> None:
    if not items or not ia.disponible():
        return
    desc = "\n".join(f"- {k} ({v[0]}) : {v[1]}. Thèmes : {', '.join(v[2])}" for k, v in SITES.items())
    for i in range(0, len(items), 6):
        lot = items[i:i + 6]
        msg = "Sites :\n" + desc + "\n\nActualités :\n" + json.dumps(
            [{"id": it["id"], "titre": it["titre"], "texte": it.get("texte", "")[:1200], "source": it["source"],
              "sites_autorises": it["sites_possibles"], "resume_interdit": it["licence"] != "ouverte",
              "source_specialisee": it.get("specialisee", False)} for it in lot],
            ensure_ascii=False)
        rep = ia.demander_json(CONSIGNE, msg, 1800)
        if rep is None:
            print("  IA indisponible : classement reporté")
            return
        for r in rep if isinstance(rep, list) else []:
            it = next((x for x in lot if x["id"] == r.get("id")), None)
            if not it:
                continue
            sites = {}
            for s, theme in (r.get("sites") or {}).items():
                if s in it["sites_possibles"] and theme in SITES[s][2]:
                    sites[s] = theme
            if not sites and it.get("tag_defaut") and not re.search(EVENEMENT, ma.norm(it["titre"])):
                sites = {it["sites_possibles"][0]: it["tag_defaut"]}  # source spécialisée : tout sauf la vie interne
            it["sites"] = sites
            resume = (r.get("resume") or "").strip()
            source = it["titre"] + " " + it.get("texte", "")
            if it["licence"] == "ouverte" and resume and set(ma.nombres(resume)) <= set(ma.nombres(source)) and 40 <= len(resume) <= 260:
                it["resume"] = resume
            it["classe"] = True


def texte_article(url: str) -> str:
    brut = obtenir(url)
    return ma.texte_html(brut)[:2500] if brut else ""


# ---------- assemblage ----------

def main() -> int:
    etat = json.loads(ETAT.read_text(encoding="utf-8")) if ETAT.exists() else {"items": {}}
    connus: dict = etat["items"]
    nouveaux = []
    for src in SOURCES:
        print(f"Source {src['id']} ({src['nom']})", flush=True)
        if time.time() > FIN and src["type"] in ("page", "unique"):
            print("  budget de temps épuisé : reportée à demain")
            continue
        try:
            if src["type"] == "rss":
                brut = lire_rss(src)
            elif src["type"] == "page":
                brut = liens_page(src)
            elif src["type"] == "sitemap":
                brut = lire_sitemap(src)
            elif src["type"] == "jorf":
                brut = lire_jorf()
            elif src["type"] == "annonces":
                brut = lire_annonces()
            else:
                brut = lire_unique(src)
        except Exception as e:  # une source en panne ne bloque pas les autres
            print(f"  erreur : {e}")
            continue
        n = 0
        for b in brut:
            k = cle(b["url"])
            if k in connus or any(x["id"] == k for x in nouveaux):
                continue
            if n >= NOUVEAUX_PAR_SOURCE and src["type"] not in ("rss", "jorf", "annonces"):
                break
            it = dict(id=k, titre=b["titre"][:220], url=b["url"], date=b.get("date"), vu=AUJ.isoformat(),
                      source=b.get("source") or src["nom"], licence=src["licence"], texte=b.get("texte", ""),
                      sites_possibles=b.get("sites_possibles") or src["sites"], sites={}, resume="",
                      specialisee=len(src["sites"]) == 1 and src["type"] in ("page", "sitemap"), tag_defaut=src.get("tag"))
            if b.get("tag_pret"):  # annonces déjà triées par le site
                it.update(sites=b["tag_pret"], resume=b.get("resume_pret", "")[:260], classe=True)
            nouveaux.append(it)
            n += 1
    # résumé des pages d'actualités publiques : lecture de l'article (sources en Licence Ouverte)
    for it in nouveaux:
        if time.time() > FIN:
            break
        if not it.get("texte") and it["licence"] == "ouverte" and not it.get("classe") and "#" not in it["url"]:
            it["texte"] = texte_article(it["url"])
    a_classer = [x for x in nouveaux if not x.get("classe")]
    print(f"{len(nouveaux)} nouvelles actualités, {len(a_classer)} à classer par l'IA")
    classer(a_classer)
    for it in nouveaux:
        if it.get("classe"):
            it.pop("texte", None)
            it.pop("classe", None)
            it.pop("specialisee", None)
            it.pop("tag_defaut", None)
            connus[it["id"]] = it  # non classées : réessayées demain
    limite = (AUJ - dt.timedelta(days=GARDER_JOURS)).isoformat()
    connus = {k: v for k, v in connus.items() if (v.get("date") or v["vu"]) >= limite and v["vu"] >= limite}
    etat["items"] = connus

    # sélection : 4 par site, chaque actualité sur un seul site
    def quand(v):
        return v.get("date") or v["vu"]
    cand = {s: sorted([v for v in connus.values() if s in v.get("sites", {}) and quand(v) <= AUJ.isoformat()],
                      key=quand, reverse=True) for s in SITES}
    pris, choix = set(), {s: [] for s in SITES}
    for _ in range(PAR_SITE):
        for s in sorted(SITES, key=lambda x: len(cand[x])):
            for v in cand[s]:
                if v["id"] not in pris:
                    pris.add(v["id"])
                    choix[s].append(v)
                    break
    SORTIE.mkdir(parents=True, exist_ok=True)
    for s, liste in choix.items():
        liste.sort(key=quand, reverse=True)
        items = [{"titre": v["titre"], "resume": v.get("resume") or None, "source": v["source"], "url": v["url"],
                  "date": quand(v), "tag": v["sites"][s], "licence": v["licence"]} for v in liste]
        sources = sorted({v["source"] for v in liste})
        data = {"site": s, "maj": AUJ.isoformat(), "items": items, "sources": sources}
        (SORTIE / f"{s}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Site {s} : {len(items)} actualités ({', '.join(sources) or 'aucune'})")
    ETAT.write_text(json.dumps(etat, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
