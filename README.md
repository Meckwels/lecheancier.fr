# lecheancier.fr

**L'Échéancier** : un site d'information qui range par date ce qui change pour les particuliers (lois, décrets, prix de l'énergie, Smic, épargne…), avec le statut de chaque mesure.

En ligne sur https://lecheancier.fr (hébergé sur Cloudflare Pages).

## Fonctionnement

```
templates/index.html     gabarit de la page (design, sections, graphiques)
data/calendrier.json     calendrier des changements (édité à la main)
data/indicateurs.json    Smic, gaz, électricité, Livret A, timbre (édité à la main ou par la tâche mensuelle)
data/demarches.json      dates limites des démarches (édité à la main)
data/jorf.json           textes du Journal officiel (automatique)
data/budgets.json        avancement des budgets de l'État et de la Sécu (automatique)
data/carburants.json     prix moyens des carburants + historique (automatique)
scripts/fetch_jorf.py    lit les derniers JO via l'API Légifrance (PISTE)
scripts/resumer_jorf.py  reprend la notice officielle des décrets (Publics concernés / Objet / Entrée en vigueur)
scripts/fetch_carburants.py  prix moyens depuis le flux officiel data.economie.gouv.fr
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

Sans eux, le site se génère quand même, sans la section Journal officiel.

## Modifier le calendrier

Éditer `data/calendrier.json`. Chaque événement a :
- `date` : texte affiché (ex. « 1er janv. ») ;
- `statut` : `acte`, `annonce`, `attente` ou `estim` ;
- `titre` et `texte` (le HTML simple est accepté, ex. `<span class="up">+5,8 %</span>` pour une hausse en rouge).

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
