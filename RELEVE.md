# Relevé du marché (fait par Claude à 12 h et 18 h, heure de Paris)

AutoScout24 interdit aux robots automatiques de lire ses recherches : ce relevé n'est donc pas un script
GitHub, c'est Claude qui ouvre les pages pour Adam, comme une personne le ferait, deux fois par jour.
mobile.de et leboncoin ne sont jamais ouverts (interdit aux robots).

1. `python -m autoimport.releve urls` : ouvrir chaque URL avec WebFetch et la consigne `CONSIGNE_LISTE`
   de `autoimport/releve.py`. Enregistrer la réponse brute de chaque page dans `/tmp/releve/NN.txt`.
2. `python -m autoimport.releve assembler /tmp/releve` : écrit `data/etude/etranger.csv`.
   Ajouter dans `data/etude/villes.json` les coordonnées des villes listées sans coordonnées
   (`pip install geonamescache` aide ; sinon coordonnées approximatives à la main).
3. `python -m autoimport.etude`, puis `python -m autoimport.releve a_verifier` : ouvrir chaque lien
   avec la consigne `CONSIGNE_ANNONCE` et ajouter une ligne à `data/etude/verif_annonces.csv`
   (`id;ok|note|ko;raison en français`). ko = endommagée ou réservée aux pros/export ;
   note = point à vérifier (rayures, pièce changée…). Relancer `python -m autoimport.etude`.
   Vendeurs connus pour ne vendre qu'aux pros (écrit sur les photos, illisible dans le texte) : toute annonce de
   **Autohändlerwelt GmbH** (Berlin, Sandersdorf-Brehna) est à noter `ko` « vente seulement aux marchands, pros et export ».
   Si l'annonce affiche un prix hors TVA (netto, zzgl. MwSt., excl. BTW, HTVA), ajoute à la fin de la raison
   le jeton `[TTC=prix]` : l'étude refait alors le calcul avec le prix TTC.
4. Le lundi au relevé de 12 h seulement : refaire aussi le marché français. `python -m autoimport.releve urls_france`,
   ouvrir chaque URL avec la consigne `CONSIGNE_FRANCE`, enregistrer dans `/tmp/fr/NN.txt`, ajouter l'ancien fichier
   (`cp data/etude/france.csv /tmp/fr/zz_ancien.txt`) pour ne pas perdre d'historique, puis
   `python -m autoimport.releve assembler_france /tmp/fr` et relancer `python -m autoimport.etude`.
5. `python -m pytest -q`, puis commit et push sur `main` (message « Relevé du marché du … »).

## Date de mise en ligne (règle d'Adam, 28/12)
Une annonce en ligne depuis plus de 30 jours est retirée du site (`tri.age_max_jours`), car elle est en général déjà vendue.
- AutoScout24 : la date n'est pas dans le texte visible. Elle est dans le JSON de la page, balise `__NEXT_DATA__`, champ
  `props.pageProps.listingDetails.createdTimestampWithOffset`. Pour chaque **nouvelle** annonce candidate, à rythme lent
  (une page toutes les 20 s au moins), ajoute `id;AAAA-MM-JJ;modèle;ville` à `data/etude/dates_en_ligne.csv`.
  En cas de conflit au `git pull --rebase`, garde les lignes des deux côtés.
- Autres sources : jeton `[EN_LIGNE=AAAA-MM-JJ]` dans le verdict ou dans la note mobile.de.
- Sans date, le site compte depuis la première fois où un relevé a vu l'annonce (`premiere_vue.json`).
