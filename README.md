# Import auto : alertes des bonnes affaires DE / NL / BE

Le programme lit toutes les 15 minutes les **emails d'alerte** envoyés par mobile.de, AutoScout24,
Marktplaats, leboncoin, La Centrale…, garde seulement les voitures rentables à revendre en France,
et t'envoie chacune sur **Telegram**. Toutes les annonces retenues sont aussi sur un **site** (dossier `docs/`).

Rien n'aspire les sites : on utilise uniquement les alertes email qu'ils proposent eux-mêmes.

## Comment une annonce est jugée

1. **Modèle** : Polo 5, Clio 4, Golf 6, Golf 7, Classe A W176, BMW Série 1 F20, plus Audi A3 8V,
   Seat Leon 3, Skoda Octavia 3, Toyota Yaris 3 et Auris hybrides (désactivables dans `data/models.yaml`).
2. **Moteur** : reconnu par carburant + puissance + année. Les moteurs à problèmes sont rejetés
   (1.2 TCe 120, 1.2/1.4 TSI EA111, BMW N47 et N13…). Liste complète dans `data/models.yaml`.
3. **Filtres** : moins de 170 000 km, prix sous le plafond (10 000 €, 8 000 € pour Polo et Clio),
   pas de mot suspect (Unfall, Motorschaden, Export, Bastler, defekt…).
4. **Prix France** : estimation de départ par modèle / moteur / année, ajustée au kilométrage.
   Les alertes leboncoin / La Centrale / AutoScout24.fr alimentent `data/prix_fr.csv` ;
   dès 5 annonces françaises comparables, c'est leur médiane qui sert.
5. **Frais** (particulier, Drancy, tu vas chercher la voiture) : trajet aller, plaques export + assurance,
   carburant et péages, COC, carte grise (54,95 €/CV en Île-de-France), contrôle technique,
   malus import (depuis 2026, voitures de 2015 et après), préparation, imprévus.
6. **Marge** = prix France − 5 % de négociation − prix d'achat − frais. Alerte si ≥ 500 €.
7. **Note sur 10** : marge, kilométrage, options (GPS, clim auto, caméra…), historique (carnet, 1re main).

Tous les réglages sont dans `config.yaml`.

## Mise en route (à faire une seule fois)

### 1. Une adresse Gmail dédiée
- Crée une adresse Gmail juste pour les alertes.
- Active la validation en deux étapes, puis crée un **mot de passe d'application**
  (Compte Google > Sécurité > Mots de passe des applications). C'est lui que le programme utilise.

### 2. Le bot Telegram
- Dans Telegram, écris à **@BotFather** : `/newbot`, choisis un nom. Il te donne un **token**.
- Écris un message à ton nouveau bot, puis ouvre
  `https://api.telegram.org/bot<TOKEN>/getUpdates` : le nombre après `"chat":{"id":` est ton **chat id**.

### 3. Les secrets GitHub
Dans le dépôt : Settings > Secrets and variables > Actions > New repository secret :
`IMAP_USER` (l'adresse Gmail), `IMAP_PASSWORD` (le mot de passe d'application),
`TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`.

### 4. Le site
Settings > Pages > Source : « Deploy from a branch », branche `main`, dossier `/docs`.

### 5. Les recherches sauvegardées (avec l'adresse Gmail dédiée)

Pour chaque modèle, crée une recherche et active l'alerte email **immédiate** (ou quotidienne si
le site ne propose pas mieux). Filtres communs : kilométrage max 170 000 km, prix max 10 000 €
(8 000 € pour Polo et Clio), carburant essence ou diesel, pas de véhicule accidenté.

**Important : coche la carrosserie.** Les titres ne disent pas toujours « break » : sélectionne
seulement **Kleinwagen + Limousine** sur mobile.de, **Compacte + Berline** (« Kompakt / Limousine »,
« Hatchback / Sedan ») sur AutoScout24. Ça évite de recevoir des breaks, Variant, Grandtour et Golf Plus.

| Modèle | Années | Remarque |
|---|---|---|
| VW Polo | 2009-2017 | |
| Renault Clio | 2012-2019 | |
| VW Golf | 2008-2020 | une seule recherche couvre Golf 6 et 7 |
| Mercedes Classe A | 2012-2018 | |
| BMW Série 1 | 2015-2019 | avant 2015 : moteurs N47/N13, tous rejetés |
| Audi A3, Seat Leon, Skoda Octavia | 2013-2020 | |
| Toyota Yaris hybride | 2012-2020 | |
| Toyota Auris hybride | 2012-2019 | |

Sites à l'étranger : **mobile.de** (« Suche speichern »), **AutoScout24** .de / .nl / .be
(« Suche speichern » / « Zoekopdracht opslaan »), **Marktplaats** (NL), **2dehands** (BE).
Sites en France (pour la base de prix) : **leboncoin** et **La Centrale**, mêmes filtres mais sans plafond de prix.

## Analyser une annonce déjà en ligne

Les alertes email ne signalent que les nouvelles annonces. Pour une annonce déjà en ligne que tu as
trouvée toi-même, **copie son texte (titre, prix, année, km, puissance, carburant) et son lien, et
colle-les dans le chat de ton bot Telegram**. Au passage suivant (15 minutes maximum), le bot répond
avec l'analyse complète : moteur, prix France, frais, marge, ou la raison du rejet.

## Lancer à la main / tester

```bash
pip install -r requirements.txt
python -m pytest -q                       # tests
python -m autoimport.main --eml alerte.eml   # traite un email enregistré, sans rien envoyer
```

Le passage automatique tourne dans GitHub Actions (`.github/workflows/scan.yml`), toutes les 15 minutes.
