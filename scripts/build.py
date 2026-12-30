"""Génère tout le site dans public/ à partir des données de data/.

Pages produites :
  /                          accueil (gabarit templates/index.html)
  /echeances/AAAA-MM/        ce qui change chaque mois
  /prix/carburants/          prix moyens des carburants (quotidien)
  /prix/gaz/ /prix/electricite/ /epargne/livret-a/ /salaire/smic/   indicateurs
  /pour/<profil>/            échéances triées par profil
  /journal-officiel/         textes du JO repérés, avec résumé
  /agenda/ + /calendrier.ics abonnement agenda
  /sitemap.xml
"""
import datetime as dt
import html
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import calendrier as cal  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUB = ROOT / "public"
SITE = "https://lecheancier.fr"
DEBUT_ARCHIVE = "2026-12"  # premier mois publié sur le site
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]
MOIS_NUM = {m.capitalize(): i + 1 for i, m in enumerate(MOIS)}
PARIS = dt.timezone(dt.timedelta(hours=1))
AUJ = dt.datetime.now(PARIS).date()

PROFILS = {
    "salaries": ("Salariés", "Smic, cotisations, impôt, congés : ce qui change pour les salariés."),
    "retraites": ("Retraités", "Pensions, cumul emploi-retraite, impôt : ce qui change pour les retraités."),
    "automobilistes": ("Automobilistes", "Carburants, malus, recharge électrique : ce qui change pour les automobilistes."),
    "familles": ("Familles", "Aides de la Caf, chèque énergie, santé : ce qui change pour les familles."),
    "epargnants": ("Épargnants", "Livret A, LDDS, LEP : ce qui change pour votre épargne."),
    "logement": ("Locataires et propriétaires", "Énergie, taxes et loyers : ce qui change pour votre logement."),
}
CARB_NOMS = {"gazole": "Gazole", "sp95": "SP95", "e10": "SP95-E10", "sp98": "SP98", "e85": "E85", "gplc": "GPL"}
INDIC_PAGES = {
    "gaz": ("/prix/gaz/", "Prix du gaz", "energie"),
    "electricite": ("/prix/electricite/", "Prix de l'électricité", "energie"),
    "livret_a": ("/epargne/livret-a/", "Taux du Livret A", "epargne"),
    "smic": ("/salaire/smic/", "Montant du Smic", "travail"),
}


# ---------- utilitaires ----------
def esc(s) -> str:
    return html.escape(str(s), quote=True)


def sans_html(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s)


def jour(iso: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(iso[:10])
    except (TypeError, ValueError):
        return None


def date_fr(iso: str, annee=True) -> str:
    d = jour(iso)
    if not d:
        return ""
    j = "1er" if d.day == 1 else str(d.day)
    return f"{j} {MOIS[d.month - 1]}" + (f" {d.year}" if annee else "")


def nombre(v, dec=2) -> str:
    return f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")


def charger(nom, defaut):
    p = ROOT / "data" / nom
    return json.loads(p.read_text("utf-8")) if p.exists() else defaut


def ecrire(chemin: str, contenu: str):
    f = PUB / chemin.strip("/") / "index.html" if not chemin.endswith((".ics", ".xml", ".html")) else PUB / chemin.strip("/")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(contenu, "utf-8")


# ---------- habillage commun des pages secondaires ----------
LOGO = ('<svg width="28" height="30" viewBox="0 0 28 30" aria-hidden="true"><rect x="1" y="5" width="26" height="24" rx="4" fill="#fff"/>'
        '<path d="M1 9a4 4 0 0 1 4-4h18a4 4 0 0 1 4 4v3H1z" fill="#ff6b6b"/><rect x="7" y="1" width="3.4" height="7.5" rx="1.7" fill="#fff" stroke="#000091" stroke-width="1.2"/>'
        '<rect x="17.6" y="1" width="3.4" height="7.5" rx="1.7" fill="#fff" stroke="#000091" stroke-width="1.2"/>'
        '<text x="13" y="26" text-anchor="middle" font-family="Archivo,sans-serif" font-weight="800" font-size="14" fill="#000091">1</text>'
        '<text x="18.5" y="20" font-family="Archivo,sans-serif" font-weight="700" font-size="6.5" fill="#000091">er</text></svg>')

CSS = """
:root{color-scheme:light dark;--bg:light-dark(#ffffff,#0f1020);--ink:light-dark(#161616,#ececf4);--mut:light-dark(#5a5a6a,#a8a8c0);--blue:light-dark(#000091,#8585f6);--band:light-dark(#000091,#17176a);--pale:light-dark(#ececfe,#1b1c35);--red:light-dark(#e1000f,#ff6b6b);--green:light-dark(#18753c,#6fd08c);--line:light-dark(#dcdcea,#2c2d4a);--card:light-dark(#ffffff,#161731)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16.5px/1.55 "Source Sans 3",system-ui,sans-serif;overflow-x:clip}
h1,h2,h3{font-family:Archivo,system-ui,sans-serif;line-height:1.1;letter-spacing:-.02em;text-wrap:balance;margin:0}
h1{font-size:clamp(30px,4.4vw,48px);font-weight:800}
h2{font-size:clamp(24px,3vw,32px);font-weight:800;margin:36px 0 12px}
h3{font-size:18px;font-weight:700}
a{color:var(--blue)}
.nav{background:var(--band);color:#fff;padding:12px max(5vw,16px)}
.nav .in,.in{max-width:1100px;margin:0 auto}
.nav .in{display:flex;flex-wrap:wrap;gap:6px 20px;align-items:center}
.logo{font:800 19px Archivo,sans-serif;color:#fff;text-decoration:none;display:flex;gap:10px;align-items:center;margin-right:auto}
.nav a.l{color:#fff;text-decoration:none;opacity:.88;font-weight:600;padding:8px 0}
.nav a.l:hover{opacity:1;text-decoration:underline}
.head{background:var(--band);color:#fff;padding:28px max(5vw,16px) 40px}
.head p{color:#d6d6ff;max-width:64ch;margin:12px 0 0}
.crumb{font-size:14px;color:#c4c4f5;margin-bottom:10px}.crumb a{color:#fff}
main{padding:8px max(5vw,16px) 56px}
.lead{color:var(--mut);max-width:66ch}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,320px),1fr));gap:14px;margin-top:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px 18px}
.card .d{font:700 14px Archivo,sans-serif;color:var(--mut);display:flex;justify-content:space-between;gap:8px;margin-bottom:4px}
.card p{margin:4px 0 0;color:var(--mut);font-size:15.5px}
.card h3 a{text-decoration:none}.card h3 a:hover{text-decoration:underline}
.up{color:var(--red);font-weight:700}
.st{display:inline-block;font-size:13px;font-weight:700;padding:2px 8px;border-radius:3px;white-space:nowrap;border:1.5px solid var(--blue);color:var(--blue)}
.st.acte{background:var(--blue);color:var(--bg)}.st.attente{border-style:dashed;border-color:var(--mut);color:var(--mut)}.st.estim{border-color:var(--red);color:var(--red)}
.big{font:800 clamp(40px,6vw,64px)/1 Archivo,sans-serif;color:var(--blue);white-space:nowrap}
.big small{font-size:.4em;color:var(--mut);font-weight:700}
.rows{display:grid;gap:8px;margin-top:12px}
.row{display:grid;grid-template-columns:minmax(0,8.5em) minmax(0,1fr) max-content;gap:10px;align-items:center;font-size:15px}
.bar{height:18px;background:var(--pale);border-radius:3px;overflow:hidden}.bar i{display:block;height:100%;background:var(--blue)}
.row b{font-variant-numeric:tabular-nums;white-space:nowrap}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:15.5px}
th,td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.res{margin:8px 0 0;padding:10px 12px;background:var(--pale);border-radius:6px;font-size:15px}
.res b{display:inline-block;min-width:6.5em}
.res em{display:block;font-style:normal;font-size:13px;color:var(--mut);margin-top:4px}
.btns{display:flex;flex-wrap:wrap;gap:10px;margin-top:16px}
.btn{display:inline-block;padding:12px 18px;border-radius:6px;background:var(--blue);color:var(--bg);text-decoration:none;font-weight:700}
.btn.sec{background:transparent;color:var(--blue);border:1.5px solid var(--blue)}
.pager{display:flex;justify-content:space-between;gap:12px;margin-top:32px;flex-wrap:wrap}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.chips a{padding:8px 14px;border:1.5px solid var(--blue);border-radius:20px;text-decoration:none;font-weight:600}
.src{font-size:14px;color:var(--mut);margin-top:14px}
.pub{max-width:1100px;margin:0 auto;padding:12px 0;text-align:center}.pub:empty{display:none}
.fig{width:100%;height:auto;display:block;margin-top:10px}
.fig text{font:13px "Source Sans 3",sans-serif;fill:var(--mut)}
footer{background:var(--band);color:#d6d6ff;font-size:15px;padding:26px max(5vw,16px)}
footer a{color:#fff}
footer .in{display:flex;flex-wrap:wrap;gap:12px 32px;justify-content:space-between}
@media(max-width:600px){table{font-size:14px}th,td{padding:6px 4px}.row{grid-template-columns:minmax(0,6.5em) minmax(0,1fr) max-content}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

NAV = f"""<style id="abd-net-css">.abd-net{{background:#00006b;border-bottom:1px solid #1b1ba8;padding:0 max(5vw,16px);font:400 12.5px/1 inherit;position:relative;z-index:10001}}.abd-net-in{{max-width:1100px;margin:auto;height:30px;display:flex;align-items:center;gap:22px;overflow-x:auto;white-space:nowrap;scrollbar-width:none}}.abd-net-in::-webkit-scrollbar{{display:none}}.abd-net-label{{font-weight:600;color:#d6d6ff;opacity:.85}}.abd-net a{{color:#d6d6ff!important;text-decoration:none!important;display:inline-flex;align-items:center;gap:6px;padding:6px 0}}.abd-net a:hover{{color:#ffffff!important;text-decoration:underline!important}}.abd-net a[aria-current]{{color:#ffffff!important;font-weight:700}}.abd-net a[aria-current]::before{{content:"";width:6px;height:6px;border-radius:50%;background:#f87171}}@media(max-width:600px){{.abd-net-label{{display:none}}.abd-net-in{{gap:14px;font-size:11.5px}}}}@media print{{.abd-net{{display:none}}}}</style><nav class="abd-net" aria-label="Nos sites"><div class="abd-net-in"><span class="abd-net-label">Nos sites</span><a href="https://compteurdejours.fr/" rel="noopener">CompteurDeJours</a><a href="https://choixentreprises.fr/" rel="noopener">ChoixEntreprises</a><a href="https://lecheancier.fr/" aria-current="page">L'Échéancier</a><a href="https://www.esnpilot.fr/" rel="noopener">ESNPilot</a><a href="https://www.izycopro.com/" rel="noopener">Izycopro</a></div></nav>
<nav class="nav"><div class="in">
  <a class="logo" href="/">{LOGO}L'Échéancier</a>
  <a class="l" href="/#calendrier">Calendrier</a>
  <a class="l" href="/actualites/">Actualités</a>
  <a class="l" href="/prix/carburants/">Carburants</a>
  <a class="l" href="/prix/gaz/">Gaz</a>
  <a class="l" href="/prix/electricite/">Électricité</a>
  <a class="l" href="/#demarches">Dates limites</a>
  <a class="l" href="/journal-officiel/">Journal officiel</a>
</div></nav>"""


OUTILS_EXT = {
    "smic": [("Convertir un salaire brut en net", "https://choixentreprises.fr/salaire-brut-net", "ChoixEntreprises"),
             ("Coût d'une embauche", "https://choixentreprises.fr/embauche", "ChoixEntreprises"),
             ("Calculer des congés payés", "https://compteurdejours.fr/calcul-conges-payes/", "CompteurDeJours")],
    "salaries": [("Calculer des congés payés", "https://compteurdejours.fr/calcul-conges-payes/", "CompteurDeJours"),
                 ("Jours ouvrés entre deux dates", "https://compteurdejours.fr/jours-ouvres/", "CompteurDeJours"),
                 ("Convertir un salaire brut en net", "https://choixentreprises.fr/salaire-brut-net", "ChoixEntreprises")],
    "demarches": [("Compter les jours avant une date limite", "https://compteurdejours.fr/combien-de-jours-avant-une-date/", "CompteurDeJours"),
                  ("Calculer un délai légal", "https://compteurdejours.fr/calcul-delai-legal/", "CompteurDeJours")],    "logement": [("Préparer l'AG de copropriété", "https://www.izycopro.com/outils/retroplanning-ag/", "IZYCOPRO"),
                 ("Majorité d'un vote en AG", "https://www.izycopro.com/outils/majorites-ag/", "IZYCOPRO"),
                 ("Répartir une dépense par tantièmes", "https://www.izycopro.com/outils/repartition-tantiemes/", "IZYCOPRO")],
}


def outils_ext(cle: str) -> str:
    liens = OUTILS_EXT.get(cle)
    if not liens:
        return ""
    return ('<h2>Pour calculer</h2><div class="chips">' + "".join(
        f'<a href="{u}" rel="noopener">{esc(t)} <small style="opacity:.7;font-weight:500">· {esc(site)} ↗</small></a>'
        for t, u, site in liens) + "</div>")


def pied(maj: str) -> str:
    return f"""<footer><div class="in">
  <p style="margin:0"><b style="color:#fff;font-family:Archivo,sans-serif">L'Échéancier</b> · site d'information édité par ABD Partners. Il ne remplace pas <a href="https://www.service-public.gouv.fr/">service-public.gouv.fr</a>.</p>
  <p style="margin:0">Mis à jour le {maj} · <a href="/mentions-legales.html">Mentions légales</a> · <a href="/confidentialite.html">Confidentialité</a></p>
  <div class="abd-sisters" style="flex-basis:100%;width:100%;margin:16px 0 0;display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;font-size:13px"><span style="opacity:.85;font-weight:600">Nos autres sites :</span><a class="abd-sister-btn" href="https://compteurdejours.fr/" rel="noopener" style="display:inline-flex;flex-direction:column;gap:1px;padding:8px 13px;border:1px solid currentColor;border-radius:10px;color:inherit;text-decoration:none;line-height:1.25;min-width:0"><b style="font-weight:700;font-size:13.5px">CompteurDeJours.fr →</b><span style="font-size:12px;opacity:.8">Jours ouvrés, congés et délais</span></a><a class="abd-sister-btn" href="https://choixentreprises.fr/" rel="noopener" style="display:inline-flex;flex-direction:column;gap:1px;padding:8px 13px;border:1px solid currentColor;border-radius:10px;color:inherit;text-decoration:none;line-height:1.25;min-width:0"><b style="font-weight:700;font-size:13.5px">ChoixEntreprises.fr →</b><span style="font-size:12px;opacity:.8">Statut, salaire et création d'entreprise</span></a><a class="abd-sister-btn" href="https://www.esnpilot.fr/" rel="noopener" style="display:inline-flex;flex-direction:column;gap:1px;padding:8px 13px;border:1px solid currentColor;border-radius:10px;color:inherit;text-decoration:none;line-height:1.25;min-width:0"><b style="font-weight:700;font-size:13.5px">ESNPilot →</b><span style="font-size:12px;opacity:.8">Pilotage financier pour ESN</span></a><a class="abd-sister-btn" href="https://www.izycopro.com/" rel="noopener" style="display:inline-flex;flex-direction:column;gap:1px;padding:8px 13px;border:1px solid currentColor;border-radius:10px;color:inherit;text-decoration:none;line-height:1.25;min-width:0"><b style="font-weight:700;font-size:13.5px">Izycopro →</b><span style="font-size:12px;opacity:.8">La gestion de copropriété, en clair</span></a><span class="abd-by" style="margin-left:auto;font-size:12.5px;opacity:.8">Un service <a href="https://abdpartners.fr/outils" rel="noopener" style="color:inherit;text-decoration:underline">ABD PARTNERS</a></span></div>
</div></footer>"""


def page(chemin, titre, description, entete, corps, maj, fil=None) -> str:
    fil_html = ""
    if fil:
        fil_html = '<div class="crumb"><a href="/">Accueil</a> › ' + " › ".join(
            f'<a href="{esc(u)}">{esc(t)}</a>' if u else esc(t) for t, u in fil) + "</div>"
    return f"""<!DOCTYPE html>
<html lang="fr"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(titre)} · L'Échéancier</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{SITE}{esc(chemin)}">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<meta property="og:title" content="{esc(titre)}"><meta property="og:description" content="{esc(description)}"><meta property="og:type" content="website"><meta property="og:url" content="{SITE}{esc(chemin)}"><meta property="og:image" content="{SITE}/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="627"><meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{SITE}/og.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Archivo:wght@700;800&family=Source+Sans+3:wght@400;600;700&display=swap" rel="stylesheet">
<style>{CSS}</style>
</head><body>
{NAV}
<header class="head"><div class="in">{fil_html}{entete}</div></header>
<main><div class="in">
{corps}
<aside class="pub" id="pub-page" aria-label="Publicité"></aside>
</div></main>
{pied(maj)}
</body></html>
"""


STATUTS = {"acte": "Acté", "annonce": "Annoncé", "attente": "En attente", "estim": "Estimation"}


def carte_evenement(e) -> str:
    st = e.get("statut", "acte")
    return (f'<article class="card"><div class="d"><span>{esc(date_fr(e["iso"]))}</span>'
            f'<span class="st {esc(st)}">{STATUTS.get(st, st)}</span></div>'
            f'<h3>{e["titre"]}</h3><p>{e["texte"]}</p></article>')


def carte_demarche(d) -> str:
    return (f'<article class="card"><div class="d"><span>Avant le {esc(date_fr(d["iso"]))}</span></div>'
            f'<h3>{esc(d["titre"])}</h3><p>{esc(d["texte"])}</p>'
            f'<p><a href="{esc(d["url"])}">{esc(d["source"])} →</a></p></article>')


def carte_jo(t, resume=True) -> str:
    r = t.get("resume")
    bloc = ""
    if resume and r:
        bloc = (f'<div class="res"><div><b>Ce qui change</b> {esc(r.get("quoi", ""))}</div>'
                f'<div><b>Pour qui</b> {esc(r.get("qui", ""))}</div>'
                f'<div><b>À partir de</b> {esc(r.get("quand", ""))}</div>'
                + ('<em>Extrait de la notice officielle du texte.</em></div>' if r.get("origine") == "notice"
                   else '<em>Résumé automatique, à vérifier dans le texte officiel.</em></div>'))
    return (f'<article class="card"><div class="d"><span>JO du {esc(date_fr(t.get("date", "")))}</span></div>'
            f'<h3><a href="{esc(t["lien"])}">{esc(t["titre"])}</a></h3>{bloc}</article>')


def grille(items) -> str:
    return '<div class="cards">' + "".join(items) + "</div>" if items else '<p class="lead">Rien de prévu pour le moment.</p>'


# ---------- graphiques ----------
def barres(hist, fmt) -> str:
    if not hist:
        return ""
    mx = max(v for _, v in hist) or 1
    lignes = "".join(
        f'<div class="row"><span>{esc(date_fr(d))}</span><div class="bar"><i style="width:{v / mx * 100:.1f}%"></i></div><b>{esc(fmt(v))}</b></div>'
        for d, v in hist)
    return f'<div class="rows">{lignes}</div>'


def courbe_carburants(hist) -> str:
    series = [("gazole", "var(--blue)"), ("sp95", "var(--red)"), ("e10", "var(--green)")]
    pts = [h for h in hist if any(h.get(c) for c, _ in series)]
    if len(pts) < 2:
        return '<p class="lead">La courbe apparaîtra après quelques jours de relevés.</p>'
    W, H, L, R, T, B = 820, 280, 52, 70, 16, 30
    vals = [h[c] for h in pts for c, _ in series if h.get(c)]
    lo, hi = min(vals) - 0.02, max(vals) + 0.02
    x = lambda i: L + (W - L - R) * i / (len(pts) - 1)
    y = lambda v: T + (H - T - B) * (1 - (v - lo) / (hi - lo))
    g = []
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        g.append(f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="var(--line)"/>'
                 f'<text x="{L - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{nombre(v, 2)}</text>')
    for c, col in series:
        p = [(x(i), y(h[c])) for i, h in enumerate(pts) if h.get(c)]
        if len(p) < 2:
            continue
        g.append(f'<polyline fill="none" stroke="{col}" stroke-width="2.5" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in p)}"/>')
        g.append(f'<text x="{p[-1][0] + 6:.1f}" y="{p[-1][1] + 4:.1f}" style="fill:{col};font-weight:700">{CARB_NOMS[c]}</text>')
    g.append(f'<text x="{L}" y="{H - 8}">{esc(date_fr(pts[0]["date"]))}</text>')
    g.append(f'<text x="{W - R}" y="{H - 8}" text-anchor="end">{esc(date_fr(pts[-1]["date"]))}</text>')
    return f'<svg class="fig" viewBox="0 0 {W} {H}" role="img" aria-label="Évolution du prix moyen des carburants">{"".join(g)}</svg>'


# ---------- calendrier .ics ----------
def ics_texte(s: str) -> str:
    return sans_html(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def plier(ligne: str) -> str:
    out, b = [], ligne.encode("utf-8")
    while len(b) > 74:
        coupe = 74
        while (b[coupe] & 0xC0) == 0x80:
            coupe -= 1
        out.append(b[:coupe].decode("utf-8"))
        b = b" " + b[coupe:]
    out.append(b.decode("utf-8"))
    return "\r\n".join(out)


def calendrier_ics(evenements, demarches) -> str:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lignes = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//lecheancier.fr//FR", "CALSCALE:GREGORIAN",
              "METHOD:PUBLISH", "X-WR-CALNAME:L'Échéancier", "X-WR-TIMEZONE:Europe/Paris",
              "X-PUBLISHED-TTL:PT12H", "REFRESH-INTERVAL;VALUE=DURATION:PT12H"]
    items = [(e["iso"], sans_html(e["titre"]), e["texte"], f"{SITE}/echeances/{e['iso'][:7]}/") for e in evenements]
    items += [(d["iso"], "Date limite : " + d["titre"], d["texte"], d["url"]) for d in demarches]
    for iso, titre, texte, url in items:
        d = jour(iso)
        if not d:
            continue
        uid = re.sub(r"[^a-z0-9]+", "-", (iso + titre).lower())[:60]
        lignes += ["BEGIN:VEVENT", f"UID:{uid}@lecheancier.fr", f"DTSTAMP:{stamp}",
                   f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{d + dt.timedelta(days=1):%Y%m%d}",
                   f"SUMMARY:{ics_texte(titre)}", f"DESCRIPTION:{ics_texte(texte)}\\n{ics_texte(url)}",
                   f"URL:{url}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    lignes.append("END:VCALENDAR")
    return "\r\n".join(plier(l) for l in lignes) + "\r\n"



# ---------- budgets de l'État et de la Sécu (data/budgets.json, suivi automatique) ----------
ETAPES_BUDGET = [("depot", "Dépôt"), ("lectures", "Assemblée et Sénat"), ("cmp", "Commission mixte paritaire"),
                 ("adoption", "Adoption définitive"), ("conseil", "Conseil constitutionnel"), ("promulgation", "Promulgation")]


def etat_budget(t) -> str:
    e = t["etapes"]
    if e["promulgation"]["etat"] == "fait":
        return "promulgue"
    if e["adoption"]["etat"] == "fait":
        return "adopte"
    return "discussion"


def phrase_budget(t) -> str:
    e, et = t["etapes"], etat_budget(t)
    if et == "promulgue":
        d = e["promulgation"].get("date")
        return f"publié au Journal officiel{' le ' + date_fr(d) if d else ''}"
    if et == "adopte":
        d = e["adoption"].get("date")
        return f"voté définitivement{' le ' + date_fr(d, False) if d else ''}, en attente du Conseil constitutionnel"
    return "encore en discussion au Parlement"



def section_actus() -> str:
    """Bloc « Les dernières actualités » (fichier produit par maj_actus.py)."""
    try:
        d = json.loads((ROOT / "public" / "actus" / "ech.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    items = d.get("items") or []
    if not items:
        return ""
    lis = []
    for it in items[:4]:
        jj = dt.date.fromisoformat(it["date"])
        date = f"{jj.day} {('janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.')[jj.month - 1]}"
        resume = f'<p>{esc(it["resume"])}</p>' if it.get("resume") else ""
        lis.append(f'<li><div class="meta"><span class="tg">{esc(it["tag"])}</span><span>{date}</span></div>'
                   f'<h3><a href="{esc(it["url"])}" rel="noopener">{esc(it["titre"])}</a></h3>{resume}'
                   f'<a class="src" href="{esc(it["url"])}" rel="noopener">{esc(it["source"])} →</a></li>')
    sources = ", ".join(d.get("sources") or [])
    return ('<section class="band" id="actualites"><div class="in">\n  <h2>Les dernières actualités</h2>\n'
            '  <p class="lead">Repérées chaque matin sur les sites officiels, résumées en une phrase. Chaque titre renvoie à la source.</p>\n'
            f'  <ul class="actus">{"".join(lis)}</ul>\n'
            f'  <p class="actus-note">Sources : {esc(sources)}. Résumés rédigés automatiquement : vérifiez sur la source.</p>\n'
            '  <p style="margin-top:16px"><a href="/actualites/" style="font-weight:700">Toutes les actualités, classées par date →</a></p>\n</div></section>\n')


THEMES_ACTUS = {"logement": "Logement", "energie": "Énergie", "impots": "Impôts", "travail": "Travail", "sante": "Santé",
                "famille": "Famille", "retraite": "Retraite", "transport": "Transport", "consommation": "Consommation",
                "aides": "Aides", "epargne": "Épargne", "education": "Éducation", "vote": "Vote"}


def page_actualites(annonces: dict, mois_existants: set) -> tuple[str, int]:
    """Page /actualites/ : changements repérés ces 60 derniers jours, classés par date d'application."""
    limite = (AUJ - dt.timedelta(days=60)).isoformat()
    evs = [e for e in annonces.get("evenements", [])
           if (e.get("ajoute_le") or "") >= limite and e.get("origine") != "manuel" and jour(e.get("iso", ""))]
    if not evs:
        return "", 0

    def theme(e):
        t = (e.get("themes") or ["autre"])[0]
        return t, THEMES_ACTUS.get(t, t.capitalize())

    def domaine(u):
        h = re.sub(r"^https?://(www\.)?", "", u or "").split("/")[0]
        return {"legifrance.gouv.fr": "Journal officiel", "info.gouv.fr": "info.gouv.fr",
                "service-public.gouv.fr": "Service-Public.fr"}.get(h, h)

    def carte(e, avec_date):
        t, nom = theme(e)
        st = e.get("statut", "acte")
        quand = f'<span class="ad">{esc(date_fr(e["iso"], annee=jour(e["iso"]).year != AUJ.year))}</span>' if avec_date else ""
        slug = e["iso"][:7]
        cal = f'<a href="/echeances/{slug}/">Voir dans le calendrier →</a>' if slug in mois_existants else ""
        src = e.get("source_url") or ""
        lien = f'<a href="{esc(src)}" rel="noopener">{"Texte officiel" if "legifrance" in src else "Source"} ↗</a>' if src.startswith("https://") else ""
        rep_ = jour(e["ajoute_le"])
        return (f'<article class="ac" data-t="{esc(t)}"><div class="am"><span class="at">{esc(nom)}</span>'
                f'<span class="st {esc(st)}">{STATUTS.get(st, st)}</span>{quand}'
                f'<span class="ar">Repéré le {rep_.day} {MOIS_COURT[rep_.month - 1]} · {esc(domaine(src))}</span></div>'
                f'<h3>{e["titre"]}</h3><p>{e["texte"]}</p><div class="al">{cal}{lien}</div></article>')

    futurs = sorted([e for e in evs if jour(e["iso"]) > AUJ], key=lambda e: e["iso"])
    passes = sorted([e for e in evs if jour(e["iso"]) <= AUJ], key=lambda e: e["iso"], reverse=True)
    par_date = {}
    for e in futurs:
        par_date.setdefault(e["iso"], []).append(e)
    groupes = []  # (titre, sous-titre, événements, date affichée sur chaque carte ?)
    mois_courant = None
    for iso in sorted(par_date):
        liste = par_date[iso]
        j = jour(iso)
        if len(liste) >= 4:
            n = (j - AUJ).days
            dans = "demain" if n == 1 else f"dans {n} jours"
            groupes.append((f"Le {date_fr(iso)}", dans, liste, False))
            mois_courant = None
        else:
            cle = f"{MOIS[j.month - 1].capitalize()} {j.year}"
            if mois_courant and mois_courant[0] == cle:
                mois_courant[2].extend(liste)
            else:
                mois_courant = [cle, "", list(liste), True]
                groupes.append(mois_courant)
    if passes:
        groupes.append(("Déjà en vigueur", f"depuis le {date_fr(passes[-1]['iso'], annee=False)}", passes, True))

    compte = {}
    for e in evs:
        t, nom = theme(e)
        compte[(t, nom)] = compte.get((t, nom), 0) + 1
    filtres = (f'<button type="button" class="af on" data-f="" aria-pressed="true">Tout · {len(evs)}</button>' +
               "".join(f'<button type="button" class="af" data-f="{esc(t)}" aria-pressed="false">{esc(nom)} · {n}</button>'
                       for (t, nom), n in sorted(compte.items(), key=lambda x: -x[1])))
    sections = ""
    for i, (titre, sous, liste, avec_date) in enumerate(groupes):
        n = len(liste)
        sous = sous or f"{n} changement{'s' if n > 1 else ''}"
        sections += (f'<section class="ag" aria-labelledby="g{i}"><h2 id="g{i}">{esc(titre)} <span class="{"up" if "dans" in sous or sous == "demain" else "as"}">{esc(sous)}</span></h2>'
                     + "".join(carte(e, avec_date) for e in liste) + "</section>")
    css = ('<style>.acts{display:flex;flex-wrap:wrap;gap:36px;align-items:flex-start}.amain{flex:999 1 600px;min-width:0;display:flex;flex-direction:column;gap:26px}'
           '.aside{flex:1 1 280px;min-width:0;display:flex;flex-direction:column;gap:14px}'
           '.afs{display:flex;flex-wrap:wrap;gap:8px}.af{font:inherit;font-weight:600;font-size:15px;min-height:44px;padding:0 16px;border-radius:999px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}'
           '.af.on{background:var(--blue);border-color:var(--blue);color:var(--bg);font-weight:700}'
           '.ag{display:flex;flex-direction:column;gap:12px}.ag h2{margin:0;display:flex;flex-wrap:wrap;align-items:baseline;gap:10px}.as{font-size:15px;color:var(--mut);font-weight:600}'
           '.ac{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px 18px;display:flex;flex-direction:column;gap:6px}'
           '.ac h3{margin:4px 0 0;font-size:19px;line-height:1.3}.ac p{margin:0;color:var(--mut)}'
           '.am{display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-size:14px}.at{background:var(--pale);color:var(--blue);border-radius:999px;padding:2px 10px;font-weight:700}'
           '.ad{font-weight:700;color:var(--ink)}.ar{color:var(--mut);margin-left:auto}.al{display:flex;flex-wrap:wrap;gap:18px;font-weight:600;font-size:15px}'
           '.box{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:18px 20px}.box h2{font-size:19px;margin:0 0 8px}.box ul{margin:0;padding-left:18px;color:var(--mut)}'
           '.box.p{background:var(--pale);border:0}</style>')
    js = ('<script>(function(){var b=document.querySelectorAll(".af");b.forEach(function(x){x.addEventListener("click",function(){'
          'var f=x.getAttribute("data-f");b.forEach(function(y){var on=y===x;y.classList.toggle("on",on);y.setAttribute("aria-pressed",on)});'
          'document.querySelectorAll(".ac").forEach(function(c){c.hidden=!!f&&c.getAttribute("data-t")!==f});'
          'document.querySelectorAll(".ag").forEach(function(g){g.hidden=!g.querySelector(".ac:not([hidden])")})})})})();</script>')
    aside = ('<aside class="aside"><div class="box"><h2>Comment lire cette page</h2><ul>'
             '<li>Classée par <b>date d\'application</b>, pas par date de publication.</li>'
             '<li><b>Acté</b> : le texte est paru. <b>Annoncé</b> : prévu, pas encore publié.</li>'
             '<li>Chaque changement renvoie à sa source et à sa date dans le calendrier.</li></ul></div>'
             '<div class="box p"><h2>Recevoir les changements</h2><p class="lead" style="margin:0 0 12px">Ajoutez le calendrier à votre agenda : chaque nouveau changement y apparaît tout seul.</p>'
             '<a class="btn" href="/agenda/">Ajouter à mon agenda</a></div>'
             '<p class="src">Sources : Journal officiel (Légifrance), info.gouv.fr, Service-Public.fr (Licence Ouverte). '
             'Repérés et résumés automatiquement chaque matin : seul le texte officiel fait foi.</p></aside>')
    corps = (css + f'<div class="acts"><div class="amain"><div class="afs" role="group" aria-label="Filtrer par thème">{filtres}</div>'
             + sections + "</div>" + aside + "</div>" + js)
    return corps, len(evs)

def section_budgets(b) -> str:
    if not b.get("textes"):
        return ""
    an, textes = b["annee"], b["textes"]
    etats = {etat_budget(t) for t in textes}
    if etats == {"promulgue"}:
        h2 = f"Les deux budgets {an} sont publiés au Journal officiel"
        lead = "Les mesures qui en dépendaient, comme la revalorisation des retraites de base et l'indexation du barème de l'impôt, peuvent s'appliquer."
    elif etats == {"adopte"}:
        h2 = f"Les deux budgets {an} sont votés"
        lead = ("Le Parlement a adopté les deux textes. Le Conseil constitutionnel doit encore les examiner avant leur publication "
                "au Journal officiel. La revalorisation des retraites de base et l'indexation du barème de l'impôt en dépendent.")
    elif etats == {"discussion"}:
        h2 = f"Les deux budgets {an} ne sont pas encore votés"
        lead = "Plusieurs changements de janvier en dépendent : la revalorisation des retraites de base, de l'Aspa et l'indexation du barème de l'impôt. Voici où en est chaque texte."
    else:
        h2 = f"Budgets {an} : " + ", ".join(f"{t['nom_court']} {'publié' if etat_budget(t) == 'promulgue' else 'voté' if etat_budget(t) == 'adopte' else 'en discussion'}" for t in textes)
        lead = " ".join(f"{t['nom'][0].upper() + t['nom'][1:]} : {phrase_budget(t)}." for t in textes)
    blocs = []
    for t in textes:
        lis = []
        for cle, lib in ETAPES_BUDGET:
            e = t["etapes"].get(cle, {"etat": "a_venir"})
            cls = {"fait": "", "ko": "ko", "en_cours": "todo cours"}.get(e["etat"], "todo")
            info = " · ".join(x for x in (date_fr(e["date"], False) if e.get("date") else "", e.get("detail", "")) if x)
            if e.get("lien"):
                info = f'<a href="{esc(e["lien"])}" rel="noopener">{esc(info)}</a>'
            else:
                info = esc(info)
            lis.append(f'<li{f" class=\"{cls}\"" if cls else ""}><b>{esc(lib)}</b><span>{info}</span></li>')
        blocs.append(f'  <div class="law">\n    <h3>{esc(t["nom"])} ({esc(t["sigle"])} {an})</h3>\n'
                     f'    <ol class="steps" style="--n:{len(lis)}">\n      ' + "\n      ".join(lis) + "\n    </ol>\n  </div>")
    maj = (f'<p class="maj">Suivi automatique d\'après les données de l\'Assemblée nationale et le Journal officiel'
           + (f', dernier changement le {date_fr(b["change_le"])}' if b.get("change_le") else "") + ".</p>")
    return (f'<section class="band alt" id="lois"><div class="in">\n  <h2>{esc(h2)}</h2>\n  <p class="lead">{esc(lead)}</p>\n'
            + "\n".join(blocs) + f"\n  {maj}\n</div></section>")


def evenements_budget(b, calendrier) -> None:
    """Ajoute au calendrier les étapes datées des budgets et met à jour les échéances qui en dépendent."""
    textes = {t["cle"]: t for t in b.get("textes", [])}
    if not textes:
        return
    mois = {f'{m["annee"]}-{MOIS_NUM[m["mois"]]:02d}': m for m in calendrier}
    for m in calendrier:  # repart de zéro à chaque génération
        m["evenements"] = [e for e in m["evenements"] if not e.get("auto_budget")]
    libelles = {"adoption": ("adoption définitive", "acte"), "conseil": ("décision du Conseil constitutionnel", "acte"),
                "promulgation": ("publication au Journal officiel", "acte")}
    groupes = {}
    for t in textes.values():
        for cle, (lib, st) in libelles.items():
            e = t["etapes"].get(cle, {})
            if e.get("etat") == "fait" and e.get("date"):
                groupes.setdefault((e["date"], cle), []).append(t)
    for (iso, cle), ts in sorted(groupes.items()):
        lib, st = libelles[cle]
        qui = "Budgets de l'État et de la Sécu" if len(ts) > 1 else ts[0]["nom"]
        det = " ".join(f"{t['nom']} : {t['etapes'][cle].get('detail', '')}." for t in ts) if cle != "adoption" else \
            ("Le Parlement a adopté les deux textes" if len(ts) > 1 else "Le Parlement a adopté le texte") + ". Reste l'examen par le Conseil constitutionnel puis la publication au Journal officiel."
        ev = {"date": date_fr(iso, False).replace("janvier", "janv.").replace("décembre", "déc."), "statut": st,
              "titre": f"{qui} : {lib}", "texte": det, "iso": iso, "themes": ["budget"], "profils": ["tous"], "auto_budget": True}
        if iso[:7] in mois:
            mois[iso[:7]]["evenements"].append(ev)
    # Promulgation attendue avant le 1er janvier quand les textes sont votés
    attendus = [t for t in textes.values() if etat_budget(t) == "adopte"]
    fin = f'{int(b["annee"]) - 1}-12-31'
    if attendus and fin[:7] in mois and AUJ.isoformat() <= fin:
        qui = "Budgets de l'État et de la Sécu" if len(attendus) > 1 else attendus[0]["nom"]
        mois[fin[:7]]["evenements"].append({
            "date": "Fin déc.", "statut": "attente", "titre": f"{qui} : publication attendue",
            "texte": "Décision du Conseil constitutionnel puis publication au Journal officiel, normalement avant le 1er janvier.",
            "iso": fin, "themes": ["budget"], "profils": ["tous"], "auto_budget": True})
    # Échéances qui dépendent des budgets (champ "budget", voir calendrier.py)
    for m in calendrier:
        for e in m["evenements"]:
            deps = [textes[c] for c in e.get("budget", []) if c in textes]
            if not deps:
                continue
            base = e.get("texte_base", e["texte"])
            etats = {etat_budget(t) for t in deps}
            if etats == {"promulgue"}:
                e["statut"], suite = "acte", "prévues par les lois de budget publiées au Journal officiel."
            elif etats <= {"adopte", "promulgue"}:
                e["statut"], suite = "annonce", "votées définitivement, en attente du Conseil constitutionnel et de la publication au JO."
            else:
                e["statut"], suite = "attente", "suspendues au vote des budgets."
            e["texte"] = f"{base} {suite}"
    for m in calendrier:
        m["evenements"].sort(key=lambda e: e["iso"])


# ---------- sections de l'accueil générées depuis les données ----------
MOIS_COURT = ["janv.", "févr.", "mars", "avril", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def saison(d: dt.date) -> str:
    if d.month in (12, 1, 2):
        a = d.year if d.month == 12 else d.year - 1
        return f"de l'hiver {a}-{a + 1}"
    return {3: "du printemps", 4: "du printemps", 5: "du printemps", 6: "de l'été", 7: "de l'été", 8: "de l'été"}.get(d.month, "de l'automne") + f" {d.year}"


def prochaine_revision(d: dt.date) -> dt.date:
    for r in (dt.date(d.year, 2, 1), dt.date(d.year, 8, 1), dt.date(d.year + 1, 2, 1)):
        if r > d:
            return r
    return dt.date(d.year + 1, 2, 1)


def serie(s: dict) -> list:
    h = {tuple(x) for x in s.get("historique", [])}
    if s.get("depuis"):
        h.add((s["depuis"], s["valeur"]))
    return sorted((jour(d), float(v)) for d, v in h if jour(d))


def pct_txt(a, b) -> str:
    p = (b - a) / a * 100
    return f"{nombre(abs(p), 0 if abs(p) >= 10 else 1)} %"


def section_energie(ind: dict) -> tuple[str, str]:
    gz = serie(ind.get("gaz", {}))
    if len(gz) < 2:
        return "", "[]"
    (d1, v1) = gz[-1]
    il_y_a_un_an = next(((d, v) for d, v in gz if d.year == d1.year - 1 and d.month == d1.month), None)
    d0, v0 = il_y_a_un_an or gz[0]
    sens = "augmenté" if v1 > v0 else "baissé"
    if il_y_a_un_an:
        h2 = f"Gaz : le prix repère a {sens} de {pct_txt(v0, v1)} en un an"
    else:
        h2 = f"Gaz : le prix repère a {sens} de {pct_txt(v0, v1)} depuis {MOIS[d0.month - 1]} {d0.year}"
    serie_suivie = 0
    for (da, va), (db, vb) in zip(reversed(gz[:-1]), reversed(gz[1:])):
        if (db.year * 12 + db.month) - (da.year * 12 + da.month) != 1 or (vb > va) != (v1 > gz[-2][1]):
            break
        serie_suivie += 1
    lead = (f"Pour un logement chauffé au gaz, le kWh au prix repère de la CRE est passé de {nombre(v0, 3)} € en "
            f"{MOIS[d0.month - 1]} {d0.year} à {nombre(v1, 3)} € en {MOIS[d1.month - 1]} {d1.year}.")
    if serie_suivie >= 2:
        lead += f" C'est la {serie_suivie}e {'hausse' if v1 > gz[-2][1] else 'baisse'} d'affilée."
    if v1 >= max(v for _, v in gz):
        lead += " C'est le niveau le plus haut sur la période suivie ici."
    elif v1 <= min(v for _, v in gz):
        lead += " C'est le niveau le plus bas sur la période suivie ici."
    trous = any((b.year * 12 + b.month) - (a.year * 12 + a.month) > 1 for (a, _), (b, _) in zip(gz, gz[1:]))
    src_gaz = esc(ind["gaz"].get("detail", "Zone GRDF, profil chauffage.")) + (" Les mois non repris sont reliés en pointillé." if trous else "")
    m0 = gz[0][0].year * 12 + gz[0][0].month
    gz_js = json.dumps([[f"{MOIS_COURT[d.month - 1]} {str(d.year)[2:]}", d.year * 12 + d.month - m0, v] for d, v in gz])

    el = ind.get("electricite", {})
    droite = ""
    if el.get("valeur"):
        ve, vg = float(el["valeur"]), v1
        mx = max(ve, vg)
        plus_cher = "Le kWh de gaz pour le chauffage coûte plus cher que celui de l'électricité" if vg > ve else "Le kWh de gaz pour le chauffage reste moins cher que celui de l'électricité"
        droite += (f'<h3>Gaz ou électricité : le prix du kWh</h3><p style="margin:0;color:var(--mut);font-size:15.5px">{plus_cher} '
                   f'au Tarif Bleu d\'EDF en option Base ({esc(MOIS[d1.month - 1])} {d1.year}).</p><div class="bars">'
                   f'<div class="br"><span>Gaz, chauffage (prix repère)</span><div class="t"><i class="r" style="width:{vg / mx * 100:.1f}%"></i></div><b>{nombre(vg * 100, 2)} c€</b></div>'
                   f'<div class="br"><span>Électricité, Tarif Bleu Base</span><div class="t"><i style="width:{ve / mx * 100:.1f}%"></i></div><b>{nombre(ve * 100, 2)} c€</b></div></div>')
    rev = prochaine_revision(AUJ)
    droite += (f'<h3 style="margin-top:26px">Électricité : rendez-vous le {date_fr(rev.isoformat())}</h3>'
               f'<p style="margin:8px 0 0;color:var(--mut);font-size:15.5px">Les tarifs réglementés d\'EDF évoluent en principe le 1er février et le 1er août. '
               f'La CRE publie sa proposition environ deux semaines avant ; elle apparaîtra ici automatiquement.</p>')
    if el.get("depuis"):
        droite += (f'<div class="note">Tarif Bleu Base : {nombre(float(el["valeur"]), 4)} € le kWh depuis le {esc(date_fr(el["depuis"]))}'
                   f'{" (" + esc(el["variation"]) + ")" if el.get("variation") else ""}.</div>')
    html_ = (f'<section class="band alt" id="energie"><div class="in">\n  <h2>{esc(h2)}</h2>\n  <p class="lead">{esc(lead)}</p>\n'
             f'  <div class="two">\n    <div class="panel">\n      <h3>Prix repère du gaz pour le chauffage, € TTC par kWh</h3>\n'
             f'      <div class="fig"><svg id="gaz" role="img" aria-label="Évolution du prix repère du gaz chauffage"></svg></div>\n'
             f'      <p class="src">{src_gaz}</p>\n    </div>\n    <div class="panel">{droite}</div>\n  </div>\n</div></section>')
    return html_, gz_js


def section_argent(ind: dict, budgets: dict) -> tuple[str, str]:
    panneaux, morceaux = [], []
    sm = ind.get("smic")
    if sm:
        v = float(sm["valeur"])
        morceaux.append(f"le Smic est à {nombre(v)} € de l'heure")
        prochain = dt.date(AUJ.year + 1, 1, 1)
        panneaux.append(f'<div class="panel"><h3>Smic</h3><div class="big">{nombre(v)} €</div>'
                        f'<p>brut de l\'heure depuis le {esc(date_fr(sm["depuis"]))}, soit environ {nombre(v * 151.67, 0)} € brut par mois pour 35 heures'
                        f'{" (" + esc(sm["variation"]) + ")" if sm.get("variation") else ""}.</p>'
                        f'<p class="src">Prochaine revalorisation légale le {esc(date_fr(prochain.isoformat()))}, selon l\'inflation et le salaire horaire ouvrier.</p></div>')
    la = ind.get("livret_a")
    if la:
        v = float(la["valeur"])
        est = la.get("estimation") or {}
        fleche = f' <span style="font-size:.55em;color:var(--red)">→ ≈ {nombre(est["taux"], 1)} %</span>' if est and abs(est["taux"] - v) > 1e-9 else ""
        pts = serie(la)[-5:]
        lignes = [(f'{MOIS_COURT[d.month - 1].capitalize()} {d.year}', f"{nombre(x, 1)} %", x, False) for d, x in pts]
        if est:
            dp = jour(est["pour"])
            lignes.append((f'{MOIS_COURT[dp.month - 1].capitalize()} {dp.year} (estimation)', f"≈ {nombre(est['taux'], 1)} %", est["taux"], True))
        mx = max(x[2] for x in lignes) or 1
        rows = "".join(f'<div class="br" style="grid-template-columns:minmax(0,9.5em) minmax(0,1fr) max-content"><span style="font-size:14px">{esc(a)}</span>'
                       f'<div class="t" style="height:16px"><i class="{"e" if e else ""}" style="width:{c / mx * 100:.0f}%"></i></div><b style="font-size:14px">{esc(b)}</b></div>'
                       for a, b, c, e in lignes)
        if est:
            p1, p2 = est["periode"]
            src = (f'Estimation pour le {esc(date_fr(est["pour"]))} avec la formule légale : moyenne de l\'inflation hors tabac '
                   f'({nombre(est["inflation"], 2)} %, Insee) et de l\'€STR ({nombre(est["estr"], 2)} %, BCE) de {MOIS[int(p1[5:]) - 1]} à {MOIS[int(p2[5:]) - 1]} {p2[:4]}, '
                   f'{est["mois_inflation"]} mois d\'inflation connus sur 6. Le taux officiel est fixé par arrêté au Journal officiel.')
            morceaux.append(f"le Livret A pourrait passer de {nombre(v, 1)} % à environ {nombre(est['taux'], 1)} % le {date_fr(est['pour'], False)}")
        else:
            src = f'Prochaine révision le {esc(date_fr(prochaine_revision(AUJ).isoformat()))}, selon la formule légale (inflation hors tabac et €STR).'
            morceaux.append(f"le Livret A rapporte {nombre(v, 1)} %")
        panneaux.append(f'<div class="panel"><h3>Livret A et LDDS</h3><div class="big">{nombre(v, 1)} %{fleche}</div>'
                        f'<div class="rows">{rows}</div><p class="src">{src}</p></div>')
    plf = next((t for t in budgets.get("textes", []) if t["cle"] == "plf"), None)
    if plf:
        et = etat_budget(plf)
        an = int(budgets["annee"])
        big = {"promulgue": "Loi publiée", "adopte": "Budget voté", "discussion": "En débat"}[et]
        morceaux.append({"promulgue": "le barème de l'impôt est fixé par la loi de finances publiée au Journal officiel",
                         "adopte": "le barème de l'impôt est voté, en attente du Conseil constitutionnel",
                         "discussion": "le barème de l'impôt attend le vote du budget"}[et])
        panneaux.append(f'<div class="panel"><h3>Impôt sur le revenu</h3><div class="big">{big}</div>'
                        f'<p>L\'indexation des tranches du barème pour les revenus de {an - 1}, déclarés au printemps {an}, dépend de la loi de finances {an}. '
                        f'Le {esc(plf["nom_court"])} est {esc(phrase_budget(plf))}.</p>'
                        f'<p class="src">Le taux du prélèvement à la source est actualisé en septembre, après la déclaration de revenus.</p></div>')
    if not panneaux:
        return "", ""
    lead = (morceaux[0][0].upper() + morceaux[0][1:] + (", " + ", ".join(morceaux[1:-1]) if len(morceaux) > 2 else "")
            + (f" et {morceaux[-1]}" if len(morceaux) > 1 else "") + ".")
    return (f'<section class="band" id="argent"><div class="in">\n  <h2>Salaire, épargne, impôts : où en est-on ?</h2>\n'
            f'  <p class="lead">{esc(lead)}</p>\n  <div class="three">\n    ' + "\n    ".join(panneaux) + "\n  </div>\n</div></section>"), lead


def liste_sources(ind: dict, annonces: dict) -> str:
    srcs = [
        ("Légifrance, Journal officiel (API PISTE)", "https://www.legifrance.gouv.fr/"),
        ("Assemblée nationale, données ouvertes des dossiers législatifs", "https://data.assemblee-nationale.fr/"),
        ("Commission de régulation de l'énergie, prix repère du gaz", "https://www.cre.fr/consommateurs/prix-reperes-et-references/prix-repere-de-vente-de-gaz-naturel-a-destination-des-clients-residentiels.html"),
        ("CRE sur data.gouv.fr, historique des tarifs réglementés d'électricité", "https://www.data.gouv.fr/organizations/commission-de-regulation-de-lenergie/"),
        ("Prix des carburants en France, flux officiel", "https://www.data.gouv.fr/datasets/prix-des-carburants-en-france-flux-instantane-v2-amelioree"),
        ("Insee, indice des prix à la consommation hors tabac", "https://www.insee.fr/fr/statistiques/serie/001763852"),
        ("Banque centrale européenne, taux €STR", "https://data.ecb.europa.eu/"),
        ("Service-Public.fr, actualités pour les particuliers", "https://www.service-public.gouv.fr/particuliers/actualites"),
        ("info.gouv.fr, ce qui change chaque mois", "https://www.info.gouv.fr/"),
    ]
    vues = sorted(((p.get("vu_le", ""), u, p.get("titre", "")) for u, p in annonces.get("pages", {}).items()), reverse=True)
    utilisees = {e.get("source_url") for e in annonces.get("evenements", [])}
    for _, u, t in vues:
        if u in utilisees and t and len(srcs) < 18:
            srcs.append((t, u))
    return '<ul class="srcs">' + "".join(f'<li><a href="{esc(u)}">{esc(t)}</a></li>' for t, u in srcs) + "</ul>"


def reperes(calendrier: list) -> str:
    compte = {}
    for m in calendrier:
        for e in m["evenements"]:
            d = jour(e["iso"])
            if d and d > AUJ:
                compte[d] = compte.get(d, 0) + 1
    dates = [d for d in sorted(compte) if compte[d] >= 2][:2] or sorted(compte)[:1]
    return json.dumps([[f"{'1er' if d.day == 1 else d.day} {MOIS[d.month - 1]}", d.isoformat()] for d in dates], ensure_ascii=False)

# ---------- construction ----------
def main() -> None:
    gabarit = (ROOT / "templates" / "index.html").read_text("utf-8")
    budgets = charger("budgets.json", {})
    jorf = charger("jorf.json", [])
    ind = charger("indicateurs.json", {})
    carb = charger("carburants.json", {})
    annonces = charger("annonces.json", {})
    calendrier, demarches = cal.composer(AUJ, ind, budgets, annonces)
    evenements_budget(budgets, calendrier)
    courant = f"{AUJ.year}-{AUJ.month:02d}"
    horizon = f"{AUJ.year + (AUJ.month + 5 > 12)}-{(AUJ.month + 5 - 1) % 12 + 1:02d}"
    maj = date_fr(AUJ.isoformat())
    pages = ["/"]

    evenements = [e for m in calendrier for e in m["evenements"]]
    # Pages mensuelles : depuis l'ouverture du site (archives conservées) jusqu'à l'horizon affiché
    calendrier = [m for m in calendrier if DEBUT_ARCHIVE <= f'{m["annee"]}-{MOIS_NUM[m["mois"]]:02d}' <= horizon]
    mois_slugs = []
    for m in calendrier:
        slug = f'{m["annee"]}-{MOIS_NUM[m["mois"]]:02d}'
        m["lien"] = f"/echeances/{slug}/"
        mois_slugs.append((slug, m))
    a_venir = [d for d in demarches if jour(d["iso"]) and jour(d["iso"]) >= AUJ]

    # --- accueil : indicateurs du bandeau ---
    def kpi(val, txt, badge, plat=False):
        return (f'    <div class="kpi"><b>{esc(val)}</b><span>{esc(txt)}</span> '
                f'<em{" class=flat" if plat else ""}>{esc(badge)}</em></div>')
    kpis = []
    if "smic" in ind:
        s = ind["smic"]; kpis.append(kpi(f'{nombre(s["valeur"])} €', f'le Smic horaire brut depuis le {date_fr(s["depuis"], False)}', s.get("variation") or "stable", not s.get("variation")))
    if "gaz" in ind:
        s = ind["gaz"]; kpis.append(kpi(f'{nombre(s["valeur"], 4)} €', f'le kWh de gaz (chauffage), prix repère de {MOIS[jour(s["depuis"]).month - 1]}', s.get("variation") or "stable", not s.get("variation")))
    nat = carb.get("national", {})
    if nat.get("gazole"):
        kpis.append(kpi(f'{nombre(nat["gazole"]["prix"], 3)} €', "le litre de gazole, moyenne nationale du jour", "mis à jour chaque jour", True))
    elif "timbre" in ind:
        s = ind["timbre"]; prec = sorted(s.get("historique", []))[-2:-1]
        kpis.append(kpi(f'{nombre(s["valeur"])} €', f'la lettre verte au {date_fr(s["depuis"], False)}' + (f', contre {nombre(prec[0][1])} €' if prec else ""), s.get("variation", ""), False))
    if "livret_a" in ind:
        s = ind["livret_a"]; est = s.get("estimation") or {}; rev = prochaine_revision(AUJ)
        badge = ("hausse attendue" if est["taux"] > s["valeur"] else "baisse attendue" if est["taux"] < s["valeur"] else "stabilité attendue") if est else f"révision le {date_fr(rev.isoformat(), False)}"
        kpis.append(kpi(f'{nombre(s["valeur"], 1)} %', f"le Livret A, révisé le {date_fr(rev.isoformat(), False)}", badge, True))

    # --- accueil : sections ajoutées ---
    css_home = ('<style>.agenda{font-weight:700}.mini{display:grid;grid-template-columns:repeat(auto-fit,minmax(9.5em,1fr));gap:10px;margin-top:18px}'
                '.mini a{display:block;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;text-decoration:none;color:var(--ink)}'
                '.mini b{display:block;font:800 26px Archivo,sans-serif;color:var(--blue);white-space:nowrap}.mini span{font-size:14px;color:var(--mut)}'
                '.dl{display:grid;gap:10px;margin-top:18px}.dl a{display:grid;grid-template-columns:8.5em minmax(0,1fr);gap:4px 16px;padding:12px 16px;border:1px solid var(--line);border-radius:8px;background:var(--card);text-decoration:none;color:var(--ink)}'
                '.dl time{font:800 16px Archivo,sans-serif;color:var(--red);white-space:nowrap;grid-row:span 2}.dl b{font-weight:700}.dl span{color:var(--mut);font-size:15px}'
                '@media(max-width:600px){.dl a{grid-template-columns:minmax(0,1fr)}.dl time{grid-row:auto}}'
                '.prof{display:grid;grid-template-columns:repeat(auto-fit,minmax(12em,1fr));gap:10px;margin-top:18px}.prof a{padding:16px;border-radius:8px;background:var(--band);color:#fff;text-decoration:none;font:700 18px Archivo,sans-serif}'
                '.prof a span{display:block;font:400 14px "Source Sans 3",sans-serif;color:#d6d6ff;margin-top:4px}</style>')
    if nat:
        cases = "".join(f'<a href="/prix/carburants/"><b>{nombre(v["prix"], 3)} €</b><span>{CARB_NOMS[c]} · le litre</span></a>' for c, v in nat.items())
        sec_carb = (f'<section class="band alt" id="carburants"><div class="in"><h2>Carburants : les prix moyens du jour</h2>'
                    f'<p class="lead">Moyenne de toutes les stations de France, d\'après le relevé officiel des prix. Détail par région sur la page carburants.</p>'
                    f'<div class="mini">{cases}</div></div></section>')
    else:
        sec_carb = ""
    dl = "".join(f'<a href="{esc(d["url"])}"><time>{esc(date_fr(d["iso"], False))}</time><b>{esc(d["titre"])}</b><span>{esc(d["texte"])}</span></a>' for d in a_venir[:6])
    sec_dem = (f'<section class="band" id="demarches"><div class="in"><h2>Les dates limites à ne pas rater</h2>'
               f'<p class="lead">Les démarches à faire avant une date précise. Chaque ligne renvoie au site officiel concerné.</p>'
               f'<div class="dl">{dl or "<p>Aucune date limite proche.</p>"}</div>'
               f'<p class="lead" style="margin-top:18px">Combien de jours vous reste-t-il ? Comptez-les sur '
               f'<a href="https://compteurdejours.fr/combien-de-jours-avant-une-date/" rel="noopener">CompteurDeJours.fr</a>, '
               f'notre calculateur de dates et de délais.</p></div></section>')
    prof = "".join(f'<a href="/pour/{k}/">{esc(v[0])}<span>{esc(v[1].split(":")[0])}</span></a>' for k, v in PROFILS.items())
    sec_prof = (f'<section class="band alt" id="pour-qui"><div class="in"><h2>Ce qui change pour vous</h2>'
                f'<p class="lead">Les mêmes informations, triées selon votre situation.</p><div class="prof">{prof}</div></div></section>')

    jo_html = '<ul class="jo">' + "".join(
        f'<li><span class="d">JO du {esc(date_fr(t.get("date", "")))}</span><a href="{esc(t["lien"])}">{esc(t["titre"])}</a>'
        + (f'<span style="display:block;margin-top:6px;color:var(--mut);font-size:15px">{esc(t["resume"].get("quoi", ""))}</span>' if t.get("resume") else "")
        + "</li>" for t in jorf[:9]) + "</ul>" if jorf else '<p class="jo-vide">Aucun texte repéré pour le moment.</p>'

    sec_energie, gz_js = section_energie(ind)
    sec_argent, _ = section_argent(ind, budgets)
    frise = [m for m in calendrier if courant <= f'{m["annee"]}-{MOIS_NUM[m["mois"]]:02d}' <= horizon]
    accueil = (gabarit
               .replace("__KPIS__", "\n".join(kpis))
               .replace("__CARBURANTS__", css_home + sec_carb)
               .replace("__DEMARCHES__", sec_dem)
               .replace("__PROFILS__", sec_prof)
               .replace("__CALENDRIER__", json.dumps(frise, ensure_ascii=False).replace("</", "<\\/"))
               .replace("__ENERGIE__", sec_energie)
               .replace("__GAZ__", gz_js)
               .replace("__ARGENT__", sec_argent)
               .replace("__SAISON__", esc(saison(AUJ)))
               .replace("__SOURCES__", liste_sources(ind, annonces))
               .replace("__REPERES__", reperes(frise))
               .replace("__JORF__", jo_html)
               .replace("__ACTUS__", section_actus())
               .replace("__BUDGETS__", section_budgets(budgets))
               .replace("__MAJ__", maj))
    (PUB / "index.html").write_text(accueil, "utf-8")

    # --- pages par mois ---
    for i, (slug, m) in enumerate(mois_slugs):
        nom = f'{m["mois"].lower()} {m["annee"]}'
        dem_m = [d for d in demarches if d["iso"].startswith(slug)]
        jo_m = [t for t in jorf if t.get("date", "").startswith(slug)]
        corps = f'<h2>Les changements de {esc(nom)}</h2>' + grille([carte_evenement(e) for e in sorted(m["evenements"], key=lambda e: e["iso"])])
        if dem_m:
            corps += f'<h2>Dates limites en {esc(m["mois"].lower())}</h2>' + grille([carte_demarche(d) for d in dem_m])
        if jo_m:
            corps += f'<h2>Au Journal officiel en {esc(m["mois"].lower())}</h2>' + grille([carte_jo(t) for t in jo_m])
        prec = f'<a href="/echeances/{mois_slugs[i - 1][0]}/">← {esc(mois_slugs[i - 1][1]["mois"])}</a>' if i else "<span></span>"
        suiv = f'<a href="/echeances/{mois_slugs[i + 1][0]}/">{esc(mois_slugs[i + 1][1]["mois"])} →</a>' if i + 1 < len(mois_slugs) else ""
        corps += f'<div class="pager">{prec}{suiv}</div><p class="btns"><a class="btn sec" href="/agenda/">Ajouter à mon agenda</a></p>'
        n = len(m["evenements"])
        entete = (f'<h1>Ce qui change en {esc(nom)}</h1><p>{n} changement{"s" if n > 1 else ""} '
                  f'pour les particuliers : énergie, argent, santé, transports. Avec le statut de chaque mesure.</p>')
        ecrire(m["lien"], page(m["lien"], f"Ce qui change en {nom}",
                               f"Tout ce qui change en {nom} : " + ", ".join(sans_html(e['titre']) for e in m['evenements'][:4]) + ".",
                               entete, corps, maj, [("Échéances", "/#calendrier"), (nom.capitalize(), None)]))
        pages.append(m["lien"])

    # --- page carburants ---
    if nat:
        lignes = "".join(f'<tr><td>{CARB_NOMS[c]}</td><td class="n">{nombre(v["prix"], 3)} €</td><td class="n">{nombre(v["stations"], 0)}</td></tr>'
                         for c, v in nat.items())
        hist = carb.get("historique", [])
        evol = ""
        if len(hist) >= 2:
            h0 = next((h for h in hist if jour(h["date"]) and jour(h["date"]) >= AUJ - dt.timedelta(days=7)), hist[0])
            h1 = hist[-1]
            parts = []
            for c in ("gazole", "sp95", "e10"):
                if h0.get(c) and h1.get(c):
                    dlt = (h1[c] - h0[c]) * 100
                    parts.append(f'{CARB_NOMS[c]} {"+" if dlt >= 0 else "−"}{nombre(abs(dlt), 1)} centime{"s" if abs(dlt) >= 2 else ""}')
            if parts:
                evol = f'<p class="lead">Sur une semaine : {esc(", ".join(parts))}.</p>'
        regs = carb.get("regions", {})
        reg_html = ""
        if regs:
            cols = [c for c in CARB_NOMS if any(c in r for r in regs.values())]
            reg_html = ('<h2>Par région</h2><div class="scroll"><table><thead><tr><th>Région</th>'
                        + "".join(f'<th class="n">{CARB_NOMS[c]}</th>' for c in cols) + "</tr></thead><tbody>"
                        + "".join(f'<tr><td>{esc(r)}</td>' + "".join(f'<td class="n">{nombre(v[c], 3) if v.get(c) else "–"}</td>' for c in cols) + "</tr>"
                                  for r, v in regs.items()) + "</tbody></table></div>")
        corps = (f'<h2>Prix moyen du litre aujourd\'hui</h2><div class="scroll"><table><thead><tr><th>Carburant</th><th class="n">Prix moyen</th><th class="n">Stations</th></tr></thead><tbody>{lignes}</tbody></table></div>'
                 f'{evol}<h2>Évolution</h2>{courbe_carburants(hist)}{reg_html}'
                 f'<p class="src">Source : <a href="https://www.data.gouv.fr/datasets/prix-des-carburants-en-france-flux-instantane-v2-amelioree">Prix des carburants en France, flux officiel (ministère de l\'Économie)</a>. '
                 f'Moyenne des prix mis à jour depuis moins de 8 jours. Relevé du {esc(date_fr(carb.get("maj", "")))}.</p>')
        g = nat.get("gazole", {}).get("prix")
        entete = (f'<h1>Prix des carburants aujourd\'hui</h1><p>Gazole, SP95, E10, SP98, E85, GPL : le prix moyen du litre en France et par région, '
                  f'mis à jour chaque jour depuis le relevé officiel des stations.</p>')
        ecrire("/prix/carburants/", page("/prix/carburants/", "Prix des carburants aujourd'hui",
                                         f"Prix moyen du gazole ({nombre(g, 3)} €/L) et des autres carburants en France, par région, mis à jour chaque jour." if g else "Prix moyen des carburants en France, mis à jour chaque jour.",
                                         entete, corps, maj, [("Prix", None), ("Carburants", None)]))
        pages.append("/prix/carburants/")

    # --- pages indicateurs ---
    for cle, (chemin, titre, theme) in INDIC_PAGES.items():
        s = ind.get(cle)
        if not s:
            continue
        dec = 4 if s["valeur"] < 1 else (1 if s["unite"] == "%" else 2)
        fmt = (lambda v, d=dec, u=s["unite"]: f"{nombre(v, d)} {u}")
        lies = [carte_evenement(e) for e in evenements if jour(e["iso"]) >= AUJ and theme in e.get("themes", []) and (cle != "electricite" or "lectricit" in e["titre"] + e["texte"] or "Tarif Bleu" in e["titre"]) and (cle != "gaz" or "az" in e["titre"])]
        corps = (f'<div class="big">{esc(nombre(s["valeur"], dec))} <small>{esc(s["unite"])}</small></div>'
                 f'<p class="lead">En vigueur depuis le {esc(date_fr(s["depuis"]))}{" (" + esc(s["variation"]) + ")" if s.get("variation") else ""}. {esc(s.get("detail", ""))}</p>')
        if s.get("prochain"):
            corps += f'<h2>Prochaine évolution</h2><p class="lead">{esc(s["prochain"])}</p>'
        if s.get("historique"):
            corps += f'<h2>Historique</h2>{barres(s["historique"], fmt)}'
        if lies:
            corps += f'<h2>Les changements à venir</h2>{grille(lies)}'
        corps += f'<p class="src">Source : <a href="{esc(s["url"])}">{esc(s["source"])}</a>.</p>'
        entete = f'<h1>{esc(titre)} en {esc(MOIS[AUJ.month - 1])} {AUJ.year}</h1><p>{esc(s["titre"])} : le montant actuel, son historique et les prochaines évolutions annoncées.</p>'
        corps += outils_ext(cle)
        ecrire(chemin, page(chemin, f"{titre} en {MOIS[AUJ.month - 1]} {AUJ.year}",
                            f'{s["titre"]} : {nombre(s["valeur"], dec)} {s["unite"]} depuis le {date_fr(s["depuis"])}. Historique et prochaine évolution.',
                            entete, corps, maj, [(titre, None)]))
        pages.append(chemin)

    # --- pages par profil ---
    liens_indic = {"salaries": ["smic"], "retraites": [], "automobilistes": [], "familles": ["gaz", "electricite"],
                   "epargnants": ["livret_a"], "logement": ["gaz", "electricite"]}
    for slug, (nom, desc) in PROFILS.items():
        ev = [e for e in evenements if slug in e.get("profils", []) or "tous" in e.get("profils", [])]
        ev = [e for e in ev if jour(e["iso"]) and jour(e["iso"]) >= AUJ - dt.timedelta(days=31)]
        dm = [d for d in a_venir if slug in d.get("profils", []) or "tous" in d.get("profils", [])]
        corps = f'<h2>Les changements qui vous concernent</h2>{grille([carte_evenement(e) for e in sorted(ev, key=lambda e: e["iso"])])}'
        if dm:
            corps += f'<h2>Vos dates limites</h2>{grille([carte_demarche(d) for d in dm])}'
        chips = [f'<a href="{INDIC_PAGES[k][0]}">{esc(INDIC_PAGES[k][1])}</a>' for k in liens_indic[slug] if k in ind]
        if slug == "automobilistes" and nat:
            chips.insert(0, '<a href="/prix/carburants/">Prix des carburants</a>')
        if chips:
            corps += f'<h2>À suivre aussi</h2><div class="chips">{"".join(chips)}</div>'
        corps += outils_ext(slug)
        corps += '<h2>Autres profils</h2><div class="chips">' + "".join(
            f'<a href="/pour/{k}/">{esc(v[0])}</a>' for k, v in PROFILS.items() if k != slug) + "</div>"
        chemin = f"/pour/{slug}/"
        ecrire(chemin, page(chemin, f"Ce qui change pour les {nom.lower()}", desc,
                            f'<h1>Ce qui change pour les {esc(nom.lower())}</h1><p>{esc(desc)}</p>', corps, maj,
                            [("Pour qui ?", "/#pour-qui"), (nom, None)]))
        pages.append(chemin)

    # --- page Journal officiel ---
    corps = grille([carte_jo(t) for t in jorf]) + (
        '<p class="src">Textes publiés au Journal officiel ces dernières semaines et qui touchent au quotidien, '
        'repérés automatiquement chaque matin via l\'API Légifrance. Les résumés sont générés automatiquement : '
        'seul le texte officiel fait foi.</p>')
    ecrire("/journal-officiel/", page("/journal-officiel/", "Ce qui vient de paraître au Journal officiel",
                                      "Les derniers textes du Journal officiel utiles aux particuliers, résumés en langage clair.",
                                      '<h1>Au Journal officiel</h1><p>Les derniers décrets, arrêtés et lois qui changent quelque chose pour les particuliers, résumés en trois lignes.</p>',
                                      corps, maj, [("Journal officiel", None)]))
    pages.append("/journal-officiel/")

    # --- page Actualités ---
    corps, n_actus = page_actualites(annonces, {sl for sl, _ in mois_slugs})
    if corps:
        premier = min(e.get("ajoute_le") for e in annonces["evenements"]
                      if (e.get("ajoute_le") or "") >= (AUJ - dt.timedelta(days=60)).isoformat() and e.get("origine") != "manuel")
        ecrire("/actualites/", page("/actualites/", "Actualités : ce qui vient de changer, et ce qui arrive",
                                    "Les changements repérés ces 60 derniers jours au Journal officiel, sur info.gouv.fr et service-public.fr, classés par date d'application.",
                                    '<p style="margin:0 0 8px;font:700 13px Archivo,sans-serif;letter-spacing:.08em;text-transform:uppercase;color:#ffb3b3">Actualités · 60 derniers jours</p>'
                                    '<h1>Ce qui vient de changer, et ce qui arrive</h1>'
                                    f'<p>{n_actus} changements repérés depuis le {esc(date_fr(premier))} au Journal officiel, sur info.gouv.fr et service-public.fr. '
                                    'Classés par date d\'application, chacun renvoie à sa source.</p>',
                                    corps, maj, [("Actualités", None)]))
        pages.append("/actualites/")

    # --- agenda ---
    (PUB / "calendrier.ics").write_text(calendrier_ics(evenements, demarches), "utf-8", newline="")
    webcal = "webcal://lecheancier.fr/calendrier.ics"
    corps = (f'<div class="btns"><a class="btn" href="https://calendar.google.com/calendar/r?cid={esc(webcal)}">Google Agenda</a>'
             f'<a class="btn" href="{esc(webcal)}">Apple Calendrier / Outlook</a>'
             f'<a class="btn sec" href="/calendrier.ics">Télécharger le fichier .ics</a></div>'
             f'<h2>Comment ça marche</h2><p class="lead">Vous vous abonnez une fois : chaque nouvelle échéance ajoutée au site '
             f'(hausse de tarif, date limite, nouvelle loi) apparaît ensuite toute seule dans votre agenda, en journée entière, sans notification intrusive.</p>'
             f'<p class="lead">Sur Outlook : Ajouter un calendrier › À partir d\'Internet, puis collez <code>{SITE}/calendrier.ics</code>.</p>'
             f'<h2>Prochaines échéances</h2>' + grille([carte_evenement(e) for e in sorted(evenements, key=lambda e: e["iso"]) if jour(e["iso"]) >= AUJ][:6]))
    ecrire("/agenda/", page("/agenda/", "Ajouter les échéances à mon agenda",
                            "Abonnez-vous au calendrier de L'Échéancier : hausses de tarifs, dates limites et nouvelles lois dans votre agenda.",
                            '<h1>Toutes les échéances dans votre agenda</h1><p>Un abonnement gratuit, mis à jour automatiquement, compatible Google Agenda, Apple Calendrier et Outlook.</p>',
                            corps, maj, [("Agenda", None)]))
    pages.append("/agenda/")

    # --- sitemap ---
    urls = "".join(f"  <url><loc>{SITE}{p}</loc><lastmod>{AUJ.isoformat()}</lastmod><changefreq>daily</changefreq></url>\n" for p in pages)
    urls += f"  <url><loc>{SITE}/mentions-legales.html</loc></url>\n  <url><loc>{SITE}/confidentialite.html</loc></url>\n"
    (PUB / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n', "utf-8")

    print(f"Site généré : {len(pages)} pages, {len(evenements)} échéances, {len(jorf)} textes du JO, "
          f"carburants {'oui' if nat else 'non'}.")


if __name__ == "__main__":
    main()
