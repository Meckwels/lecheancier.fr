"""Repère automatiquement les changements à venir pour les particuliers.

Sources officielles lues chaque jour :
  - les actualités de service-public.gouv.fr (flux RSS « particuliers ») ;
  - les pages « Ce qui change » d'info.gouv.fr pour le mois en cours et les deux suivants ;
  - les textes du Journal officiel déjà repérés (data/jorf.json) avec leur notice.

Une IA gratuite (Cloudflare Workers AI, voir ia.py) extrait de chaque page les changements
datés. Garde-fous avant d'écrire quoi que ce soit :
  - date précise, entre 45 jours dans le passé et 13 mois dans le futur ;
  - chaque nombre cité dans le titre ou le texte doit figurer dans la page source ;
  - thèmes et profils limités à des listes fermées ;
  - une page n'est relue que si son contenu a changé.
Sortie : data/annonces.json (événements du calendrier et dates limites).
"""
import datetime as dt
import hashlib
import html
import json
import os
import pathlib
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ia  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
FICHIER = ROOT / "data" / "annonces.json"
JORF = ROOT / "data" / "jorf.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; lecheancier.fr; site d'information)"}
RSS_SP = ["https://www.service-public.gouv.fr/abonnements/rss/actu-actualites-particuliers.rss",
          "https://www.service-public.fr/abonnements/rss/actu-actualites-particuliers.rss"]
MOIS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre",
        "octobre", "novembre", "decembre"]
MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
THEMES = ["travail", "energie", "retraite", "impots", "sante", "transport", "epargne", "aides",
          "consommation", "logement", "budget"]
PROFILS = ["tous", "salaries", "retraites", "automobilistes", "familles", "epargnants", "logement", "proprietaires"]
MAX_PAGES = 12          # pages analysées par passage (quota gratuit)
GARDER_JOURS = 400      # ancienneté maximale conservée (pages des mois passés)

# Sujets déjà suivis par d'autres scripts, à ne pas dupliquer
DEJA_SUIVIS = ("le montant du Smic, le prix repère du gaz, le Tarif Bleu d'électricité, le taux du Livret A "
               "et du LDDS, le vote des budgets (loi de finances, financement de la Sécurité sociale), "
               "le changement d'heure, les dates des soldes, la trêve hivernale")

CONSIGNE_MODELE = f"""Tu aides un site d'information grand public qui range par date ce qui change pour les particuliers en France.
À partir du texte officiel fourni, liste les changements concrets qui ont une DATE PRÉCISE (jour, mois, année).
Réponds uniquement avec un objet JSON :
{{"evenements": [{{"date": "AAAA-MM-JJ", "type": "changement" ou "demarche", "titre": "...", "texte": "...", "statut": "acte" ou "annonce", "theme": "...", "profils": ["..."]}}]}}
Règles :
- "changement" : ce qui change à cette date (prix, montant, règle, droit). "demarche" : une date limite pour agir (déclarer, payer, demander).
- titre : 60 caractères maximum, clair, sans point final, avec le chiffre clé s'il y en a un (ex. « Timbre : 1,67 € la lettre verte »).
- texte : 200 caractères maximum, une ou deux phrases simples, qui précisent qui est concerné.
- statut "acte" seulement si le texte dit que c'est publié (décret, arrêté, loi publiée) ou décidé ; sinon "annonce".
- theme : un seul parmi {", ".join(THEMES)}.
- profils : un ou plusieurs parmi {", ".join(PROFILS)}.
- N'invente rien. Recopie les chiffres exactement comme dans le texte. Si la date exacte n'est pas écrite, ignore le changement.
- Ignore ces sujets, déjà suivis ailleurs : {DEJA_SUIVIS}.
- Ignore ce qui concerne uniquement les entreprises, les employeurs, les collectivités ou les professionnels.
- Garde seulement les changements qui touchent beaucoup de particuliers. Pour un calendrier de procédure
  (Parcoursup, Mon Master, concours…), ne garde que l'ouverture et la date limite principale.
- Au plus {{max}} événements, les plus importants d'abord.
- Écris en français correct, avec les accents. Le titre doit dire concrètement ce qui change
  (pas « nouvelles règles » ou « changements »).
- Si rien ne convient, réponds {{"evenements": []}}."""

CONSIGNE = CONSIGNE_MODELE.replace("{max}", "4")
CONSIGNE_RECAP = CONSIGNE_MODELE.replace("{max}", "20")
CONSIGNE_JO = CONSIGNE_MODELE.replace("{max}", "4").replace("À partir du texte officiel fourni", "À partir des textes du Journal officiel fournis (titre, notice, lien)") + \
    '\n- Ajoute pour chaque événement le champ "lien" : le lien du texte du Journal officiel dont il vient.' + \
    '\n- Au plus un événement par texte. Ignore les textes qui ne concernent qu\'une profession, une entreprise, ' \
    'un seul territoire (par exemple Mayotte ou un autre territoire d\'outre-mer), le budget de l\'État ou une autorisation administrative.' + \
    '\n- Ignore les changements déjà entrés en vigueur depuis plus de quinze jours.'


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower().replace("’", "'")).strip()


def texte_html(contenu: str) -> str:
    m = re.search(r"(?is)<main[^>]*>(.*)</main>", contenu)
    contenu = m.group(1) if m else contenu
    t = re.sub(r"(?is)<(script|style|nav|header|footer|aside)[^>]*>.*?</\1>", " ", contenu)
    t = re.sub(r"(?i)<(br|/p|/li|/h\d|/tr)[^>]*>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"[ \t\xa0]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


_DERNIER_NAVIGATEUR = 0.0


def lire_par_cloudflare(url: str) -> str | None:
    """Certains sites (info.gouv.fr) refusent les serveurs de GitHub : la page est alors ouverte
    par un navigateur de Cloudflare (Browser Run, inclus dans l'offre gratuite) avec le même jeton que l'IA."""
    compte, jeton = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip(), os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not (compte and jeton):
        return None
    global _DERNIER_NAVIGATEUR
    attente = 11 - (time.time() - _DERNIER_NAVIGATEUR)  # offre gratuite : une page toutes les 10 secondes environ
    if attente > 0:
        time.sleep(attente)
    _DERNIER_NAVIGATEUR = time.time()
    for chemin in ("browser-rendering", "browser-run"):
        try:
            r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{compte}/{chemin}/content",
                              headers={"Authorization": f"Bearer {jeton}", "Content-Type": "application/json"},
                              json={"url": url, "rejectResourceTypes": ["image", "font", "media", "stylesheet"],
                                    "gotoOptions": {"waitUntil": "domcontentloaded", "timeout": 30000}},
                              timeout=90)
        except requests.RequestException as e:
            print(f"  Cloudflare ({chemin}) : {e.__class__.__name__}")
            continue
        if r.status_code == 404 and chemin == "browser-rendering":
            continue
        try:
            j = r.json()
        except ValueError:
            j = {}
        if r.status_code == 200 and j.get("success") and isinstance(j.get("result"), str):
            print(f"  {url} : lue par le navigateur de Cloudflare")
            return j["result"]
        print(f"  Cloudflare ({chemin}) HTTP {r.status_code} : {r.text[:200]}")
        break
    return None


def lire(url: str) -> str | None:
    try:
        r = requests.get(url, headers=UA, timeout=60)
    except requests.RequestException as e:
        print(f"  {url} : illisible ({e.__class__.__name__})")
        return None
    if r.status_code == 403:
        contenu = lire_par_cloudflare(url)
        if not contenu:
            return None
        texte = texte_html(contenu)
        if re.search(r"page (introuvable|non trouv)|erreur 404|n'existe pas", norm(texte[:2000])):
            print(f"  {url} : page inexistante")
            return None
        return texte
    if r.status_code != 200:
        print(f"  {url} : HTTP {r.status_code}")
        return None
    return texte_html(r.text)


def pages_service_public() -> list[tuple[str, str]]:
    racine = None
    for url in RSS_SP:
        try:
            r = requests.get(url, headers=UA, timeout=60)
            r.raise_for_status()
            racine = ET.fromstring(r.content)
            break
        except Exception as e:  # flux indisponible
            print(f"  Flux {url} illisible : {e}")
    if racine is None:
        return []
    pages = []
    for it in racine.iter("item"):
        titre, lien = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
        if lien:
            pages.append((titre, lien))
    print(f"  service-public.gouv.fr : {len(pages)} actualités dans le flux.")
    return pages


def pages_info_gouv(auj: dt.date) -> list[tuple[str, str]]:
    pages = []
    for k in range(2):  # mois en cours et mois suivant (adresse utilisée par info.gouv.fr)
        a, m = auj.year + (auj.month - 1 + k) // 12, (auj.month - 1 + k) % 12 + 1
        mois = MOIS[m - 1]
        pages.append((f"Ce qui change en {MOIS_FR[m - 1]} {a} (info.gouv.fr)", f"https://www.info.gouv.fr/actualite/ce-qui-change-en-{mois}-{a}"))
    return pages


def nombres(s: str) -> list[str]:
    return [re.sub(r"[\s\u202f\xa0]", "", n).replace(".", ",") for n in re.findall(r"\d[\d\s\u202f\xa0]*(?:[.,]\d+)?", s or "")]


def chiffres_verifies(ev: dict, source: str) -> bool:
    src = re.sub(r"[\s\u202f\xa0]", "", source).replace(".", ",")
    for n in nombres(ev["titre"] + " " + ev["texte"]):
        n = n.strip(",")
        if len(n) >= 2 and n not in src and n.lstrip("0") not in src:
            return False
    return True


def valider(ev: dict, source: str, url: str, origine: str, auj: dt.date) -> dict | None:
    try:
        d = dt.date.fromisoformat(str(ev.get("date", ""))[:10])
    except ValueError:
        return None
    if not (auj - dt.timedelta(days=15 if origine == "jo" else 45) <= d <= auj + dt.timedelta(days=400)):
        return None
    titre = re.sub(r"\s+", " ", str(ev.get("titre", ""))).strip().rstrip(".")
    texte = re.sub(r"\s+", " ", str(ev.get("texte", ""))).strip()
    if not (5 <= len(titre) <= 80 and 10 <= len(texte) <= 260):
        return None
    out = {"iso": d.isoformat(), "titre": html.escape(titre, quote=False), "texte": html.escape(texte, quote=False),
           "statut": ev.get("statut") if ev.get("statut") in ("acte", "annonce") else "annonce",
           "themes": [ev.get("theme")] if ev.get("theme") in THEMES else ["consommation"],
           "profils": [p for p in ev.get("profils", []) if p in PROFILS] or ["tous"],
           "type": "demarche" if ev.get("type") == "demarche" else "changement",
           "source_url": ev.get("lien") if origine == "jo" and str(ev.get("lien", "")).startswith("https://www.legifrance.gouv.fr/") else url,
           "origine": "ia", "ajoute_le": auj.isoformat()}
    if not chiffres_verifies({"titre": titre, "texte": texte}, source):
        print(f"    écarté (chiffre absent de la source) : {titre}")
        return None
    out["id"] = hashlib.sha1((out["iso"] + norm(titre)[:40]).encode()).hexdigest()[:12]
    return out


# Sujets écartés d'office, quoi qu'en dise l'IA (trop ciblés pour un site grand public)
HORS_SUJET = ("outre-mer", "outre mer", "mayotte", "guadeloupe", "martinique", "guyane", "la reunion", "polynesie", "caledonie", "saint-pierre",
              "wallis", "journaliste", "autorisation d'achat", "autorisation de", "achat d'electricite", "code ape",
              "employeur", "fonds de garantie", "cadmium", "engrais", "fin de gestion", "budget 2026", "budget de l'etat",
              "expérimentation".encode("ascii", "ignore").decode(), "experimentation", "zero chomeur", "additif")


def hors_sujet(e: dict) -> bool:
    t = norm(e.get("titre", "") + " " + e.get("texte", ""))
    return e.get("origine") == "ia" and any(h in t for h in HORS_SUJET)


def mots(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]{4,}", norm(re.sub(r"<[^>]+>", "", s).replace("’", "'")))}


def doublon(a: dict, b: dict) -> bool:
    """Même changement repéré deux fois (souvent par deux sources) : date proche et titre proche,
    ou même date, même thème, un mot clé commun et les mêmes chiffres (« Smic : 1,6 % » / « Smic revalorisé de 1,6% »)."""
    try:
        ecart = abs((dt.date.fromisoformat(a["iso"]) - dt.date.fromisoformat(b["iso"])).days)
    except (KeyError, ValueError):
        return False
    ma_, mb = mots(a["titre"]), mots(b["titre"])
    if a.get("type", "changement") != b.get("type", "changement"):  # même fait classé une fois en démarche
        return ecart == 0 and bool(ma_ and mb) and len(ma_ & mb) / len(ma_ | mb) >= 0.6
    if ecart <= 7 and ma_ and mb and len(ma_ & mb) / len(ma_ | mb) >= 0.4:
        return True
    na = set(nombres(a["titre"] + " " + a.get("texte", "")))
    nb = set(nombres(b["titre"] + " " + b.get("texte", "")))
    meme_theme = (a.get("themes") or [None])[0] == (b.get("themes") or [None])[0]
    return ecart == 0 and meme_theme and bool(ma_ & mb) and bool(na) and bool(na & nb) and len(na & nb) >= min(len(na), len(nb)) / 2


def rang(e: dict) -> tuple:
    """Quelle version garder d'un doublon : la plus officielle, puis la plus détaillée."""
    return (e.get("statut") == "acte", e.get("origine") == "manuel", "legifrance" in (e.get("source_url") or ""), len(e.get("texte") or ""))


def dedoublonner(liste: list) -> int:
    garde, retires = [], 0
    for e in liste:
        i = next((k for k, g in enumerate(garde) if doublon(g, e)), None)
        if i is None:
            garde.append(e)
            continue
        retires += 1
        meilleur = max(garde[i], e, key=rang)
        premiere = min(x.get("ajoute_le", "9999") for x in (garde[i], e))
        garde[i] = {**meilleur, "ajoute_le": premiere} if premiere != "9999" else meilleur
    liste[:] = garde
    return retires


def fusionner(liste: list, nouveau: dict) -> bool:
    """Ajoute l'événement, ou remplace un doublon (même date, titre proche)."""
    mn = mots(nouveau["titre"])
    if hors_sujet(nouveau):
        print(f"    écarté (hors sujet) : {nouveau['titre']}")
        return False
    for i, e in enumerate(liste):
        if mn and doublon(e, nouveau):
            if True:
                plus_officiel = nouveau["statut"] == "acte" and e["statut"] != "acte"
                if not (plus_officiel or (e.get("origine") == "ia" and nouveau["statut"] == e["statut"])):
                    return False
                liste[i] = {**nouveau, "ajoute_le": e.get("ajoute_le", nouveau["ajoute_le"])}
                return liste[i] != e
    liste.append(nouveau)
    return True


def analyser(titre: str, url: str, texte: str, data: dict, auj: dt.date, origine="page", consigne=None) -> int:
    recap = "ce qui change" in norm(titre)
    consigne = consigne or (CONSIGNE_RECAP if recap else CONSIGNE)
    # Les pages récapitulatives sont longues : on les lit par morceaux pour garder des réponses complètes
    morceaux = [texte[i:i + 9000] for i in range(0, min(len(texte), 36000), 9000)] if recap else [texte[:12000]]
    evs = []
    for k, bout in enumerate(morceaux):
        rep = ia.demander_json(consigne.replace("Au plus 20 événements", "Au plus 10 événements"),
                               f"Date du jour : {auj.isoformat()}\nPage : {titre}" + (f" (partie {k + 1}/{len(morceaux)})" if recap else "")
                               + f"\nAdresse : {url}\n\n{bout}", 2500 if recap else 1500)
        if rep is None:
            return -1
        evs += (rep.get("evenements", []) if isinstance(rep, dict) else rep) or []
    n = 0
    for ev in evs if isinstance(evs, list) else []:
        v = valider(ev, texte, url, origine, auj) if isinstance(ev, dict) else None
        if v and fusionner(data["evenements"], v):
            n += 1
            print(f"    + {v['iso']} {v['statut']:<8} {v['titre']}")
    return n


def main() -> int:
    auj = dt.date.today()
    data = json.loads(FICHIER.read_text("utf-8")) if FICHIER.exists() else {"pages": {}, "jo_vus": [], "evenements": []}
    data.setdefault("pages", {}), data.setdefault("jo_vus", []), data.setdefault("evenements", [])
    avant = json.dumps(data, ensure_ascii=False, sort_keys=True)
    n = dedoublonner(data["evenements"])
    if n:
        print(f"{n} doublons fusionnés")
    if not ia.disponible():
        print("Pas d'IA configurée (secrets CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN absents) : annonces non mises à jour.")
        return 0

    analysees = 0
    for titre, url in pages_info_gouv(auj) + pages_service_public():
        if analysees >= MAX_PAGES:
            break
        if "entreprendre.service-public" in url:
            continue  # actualités pour les professionnels
        if url in data["pages"] and data["pages"][url].get("vu_le", "") >= (auj - dt.timedelta(days=60)).isoformat() \
                and not url.startswith("https://www.info.gouv.fr/"):
            continue  # actualité déjà lue
        texte = lire(url)
        if not texte or len(texte) < 400:
            continue
        empreinte = hashlib.sha1(texte.encode()).hexdigest()[:16]
        if data["pages"].get(url, {}).get("empreinte") == empreinte:
            continue
        print(f"  Analyse : {titre[:80]} ({url})")
        n = analyser(titre, url, texte, data, auj)
        if n < 0:
            print("  IA indisponible pour le moment, on s'arrête là.")
            break
        data["pages"][url] = {"empreinte": empreinte, "vu_le": auj.isoformat(), "titre": titre[:120]}
        analysees += 1

    # Textes du Journal officiel avec notice, par lots
    if JORF.exists():
        jo = [t for t in json.loads(JORF.read_text("utf-8")) if t.get("resume") and t["id"] not in data["jo_vus"]]
        for i in range(0, len(jo), 8):
            lot = jo[i:i + 8]
            bloc = "\n\n".join(f"Titre : {t['titre']}\nLien : {t['lien']}\nPublié au JO le : {t.get('date')}\n"
                               f"Objet : {t['resume'].get('quoi', '')}\nPublics concernés : {t['resume'].get('qui', '')}\n"
                               f"Entrée en vigueur : {t['resume'].get('quand', '')}" for t in lot)
            n = analyser("Textes du Journal officiel", "https://www.legifrance.gouv.fr/", bloc, data, auj, "jo", CONSIGNE_JO)
            if n < 0:
                break
            data["jo_vus"] += [t["id"] for t in lot]
        data["jo_vus"] = data["jo_vus"][-300:]

    limite = (auj - dt.timedelta(days=GARDER_JOURS)).isoformat()
    data["evenements"] = sorted((e for e in data["evenements"] if e["iso"] >= limite and not hors_sujet(e)),
                                key=lambda e: (e["iso"], e["titre"]))
    data["pages"] = {u: p for u, p in data["pages"].items() if p.get("vu_le", "") >= limite}
    if json.dumps(data, ensure_ascii=False, sort_keys=True) != avant:
        FICHIER.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
        print(f"Annonces mises à jour ({len(data['evenements'])} au total).")
    else:
        print("Annonces : rien de nouveau.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
