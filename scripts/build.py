"""Génère public/index.html à partir du gabarit et des données JSON."""
import datetime as dt
import html
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]


def date_fr(iso: str) -> str:
    try:
        d = dt.date.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    jour = "1er" if d.day == 1 else str(d.day)
    return f"{jour} {MOIS[d.month - 1]} {d.year}"


def bloc_jorf(textes: list) -> str:
    if not textes:
        return '<p class="jo-vide">Aucun texte repéré pour le moment.</p>'
    items = []
    for t in textes:
        items.append(
            '<li><span class="d">JO du {d}</span><a href="{l}">{t}</a></li>'.format(
                d=html.escape(date_fr(t.get("date", ""))),
                l=html.escape(t["lien"], quote=True),
                t=html.escape(t["titre"]),
            )
        )
    return '<ul class="jo">' + "".join(items) + "</ul>"


def charger(nom: str, defaut):
    p = ROOT / "data" / nom
    return json.loads(p.read_text("utf-8")) if p.exists() else defaut


def main() -> None:
    gabarit = (ROOT / "templates" / "index.html").read_text("utf-8")
    calendrier = charger("calendrier.json", [])
    jorf = charger("jorf.json", [])
    aujourd_hui = dt.datetime.now(dt.timezone(dt.timedelta(hours=1))).date()

    page = (
        gabarit.replace("__CALENDRIER__", json.dumps(calendrier, ensure_ascii=False).replace("</", "<\\/"))
        .replace("__JORF__", bloc_jorf(jorf))
        .replace("__MAJ__", date_fr(aujourd_hui.isoformat()))
    )
    sortie = ROOT / "public" / "index.html"
    sortie.parent.mkdir(exist_ok=True)
    sortie.write_text(page, "utf-8")
    print(f"public/index.html généré ({len(calendrier)} mois, {len(jorf)} textes du JO).")


if __name__ == "__main__":
    main()
