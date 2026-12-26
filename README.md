# lecheancier.fr

**L'Échéancier** : un site d'information qui range par date ce qui change pour les particuliers (lois, décrets, prix de l'énergie, Smic, épargne…), avec le statut de chaque mesure.

En ligne sur https://lecheancier.fr (hébergé sur Cloudflare Pages).

## Fonctionnement

```
templates/index.html     gabarit de la page (design, sections, graphiques)
data/annonces.json       changements et dates limites repérés dans les sources officielles (automatique, IA gratuite)
data/indicateurs.json    Smic, gaz, électricité, Livret A + estimation du Livret A (automatique)
data/jorf.json           textes du Journal officiel (automatique)
data/budgets.json        avancement des budgets de l'État et de la Sécu (automatique)
data/carburants.json     prix moyens des carburants + historique (automatique)
scripts/fetch_jorf.py    lit les derniers JO via l'API Légifrance (PISTE)
scripts/resumer_jorf.py  reprend la notice officielle des décrets (Publics concernés / Objet / Entrée en vigueur)
scripts/fetch_carburants.py  prix moyens depuis le flux officiel data.economie.gouv.fr
scripts/calendrier.py    assemble le calendrier : indicateurs, dates fixées par les textes, annonces
scripts/maj_marches.py   Tarif Bleu (CRE, data.gouv.fr), timbre (grille La Poste) et estimation du Livret A (formule légale : Insee + BCE)
scripts/maj_annonces.py  lit service-public.fr, info.gouv.fr et le JO, l'IA gratuite (Cloudflare Workers AI) en extrait les changements datés
scripts/maj_budgets.py   suit les deux budgets annuels (données ouvertes de l'Assemblée nationale + JO)
scripts/maj_indicateurs.py  lit le prix repère du gaz (CRE), le Smic et le Livret A (Journal officiel)
scripts/build.py         génère tout le site dans public/ (pages, agenda .ics, sitemap)
public/                  le site publié par Cloudflare Pages
```

Chaque matin (vers 6 h à Paris), le workflow `.github/workflows/update.yml` :
1. interroge l'API Légifrance et garde les textes utiles aux particuliers ;
2. régénère `public/index.html` ;
3. pousse le résultat s'il a changé, et Cloudflare Pages redéploie automatiquement.

Le workflow `.github/workflows/indicateurs.yml` tourne le 2, le 11 et le 20 de chaque mois : il lit la grille du prix repère de gaz sur le site de la CRE, et les décrets ou arrêtés du Smic et du Livret A au Journal officiel, puis met à jour `data/indicateurs.json` (garde-fous : écart maximal de 40 %, date d'application plausible). Aucune IA ni clé payante. Le Tarif Bleu d'électricité reste à mettre à jour à la main (deux fois par an).

Le workflow quotidien se lance aussi à la main (onglet Actions → « Mise à jour quotidienne » → Run workflow) et à chaque modification du gabarit, des scripts ou du calendrier.

## Budgets de l'État et de la Sécu

La section « budgets » de l'accueil, les phrases sur le barème de l'impôt et les échéances du calendrier qui portent un champ `"budget": ["plfss", "plf"]` sont générées à partir de `data/budgets.json`. Ce fichier est tenu à jour chaque matin par `scripts/maj_budgets.py` :
- données ouvertes de l'Assemblée nationale (dépôt, lectures, CMP, adoption définitive, saisine et décision du Conseil constitutionnel, promulgation) ;
- Journal officiel : la publication de la loi confirme la promulgation.

Une étape ne recule jamais. Quand les deux lois sont publiées et que les projets de l'année suivante sont déposés (octobre), le suivi passe tout seul à l'année suivante. On peut corriger ou compléter un texte d'étape à la main dans `data/budgets.json`.

## Secrets GitHub

Dans Settings → Secrets and variables → Actions :
- `PISTE_CLIENT_ID`
- `PISTE_CLIENT_SECRET`
- `CLOUDFLARE_ACCOUNT_ID` et `CLOUDFLARE_API_TOKEN` (jeton Cloudflare avec la seule permission « Workers AI : lecture », offre gratuite)

Sans PISTE, le site se génère sans la section Journal officiel. Sans Cloudflare, il se génère sans les nouvelles annonces repérées par l'IA (tout le reste reste automatique).

## Tout est automatique

Aucun fichier n'est à éditer à la main. Chaque matin :
- les indicateurs officiels (Smic, gaz, électricité, Livret A, timbre) deviennent des échéances « Acté » ;
- les dates fixées par les textes sont recalculées (soldes, changement d'heure, trêve hivernale, revalorisations du 1er janvier, du 1er avril et du 1er novembre, taxes locales) ;
- l'IA gratuite de Cloudflare (Workers AI, offre gratuite de 10 000 neurones par jour, sans carte bancaire ; secrets `CLOUDFLARE_ACCOUNT_ID` et `CLOUDFLARE_API_TOKEN`) lit les actualités de service-public.fr, les pages « Ce qui change » d'info.gouv.fr et les notices du Journal officiel, et en extrait les changements datés. Garde-fous : date précise, chaque chiffre doit figurer dans la page source, thèmes et profils en listes fermées, lien vers la source ;
- les sites qui refusent les serveurs de GitHub (info.gouv.fr, laposte.fr) sont ouverts par le navigateur de Cloudflare (Browser Run, offre gratuite, une page toutes les 11 secondes) avec le même jeton ;
- le prochain taux du Livret A est estimé avec la formule légale (inflation hors tabac de l'Insee et €STR de la BCE) et affiché comme « Estimation » ;
- toutes les phrases de l'accueil (gaz, électricité, Smic, Livret A, impôt, budgets, saison, compte à rebours, sources) sont recalculées à partir de ces données.

Pour corriger une annonce erronée, la supprimer de `data/annonces.json` (elle ne reviendra que si la page source change).

## Dépôt public, coûts

Le dépôt est **public** depuis le 26/12/2026 : GitHub Actions y est gratuit et illimité (les dépôts privés partagent un quota mensuel, épuisé en décembre 2026 par un autre site). Aucun secret n'est dans le code ni dans l'historique : les clés PISTE et Cloudflare sont des secrets GitHub, masqués dans les journaux.

Tout le fonctionnement est gratuit : GitHub Actions (public), Cloudflare Pages, Workers AI et Browser Run (offre Workers gratuite : au-delà du quota du jour, les appels échouent sans rien facturer), API Légifrance (PISTE), données ouvertes (Assemblée nationale, CRE, Insee, BCE, data.gouv.fr).

Jeton Cloudflare utilisé : « lecheancier.fr - Workers AI (GitHub Actions) », permissions Workers AI et Browser Run uniquement.

## En local

```
pip install -r requirements.txt
python scripts/build.py
```

Puis ouvrir `public/index.html`.

## Cloudflare Pages

Projet relié à ce dépôt, branche `main`, sans commande de build, dossier de sortie `public`.

## Publicité

Deux emplacements vides sont prévus dans le gabarit (`#pub-1` et `#pub-2`), masqués tant qu'ils sont vides. À brancher sur AdSense avec un bandeau de consentement certifié.
