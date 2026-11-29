# Idées à tester (pas implémentées)

Note de travail. Rien ici n'est fait ni garanti : chaque idée liste ce qu'on sait, ce qu'on ne
sait pas, et comment la tester avant d'y investir du temps. La version de base reste le
périmètre actuel.

Légende : **[vérifié]** = constaté dans ce projet ou dans une doc consultée ; **[à vérifier]** =
écrit de mémoire ou déduit, à confirmer avant de s'y fier.

---

## 1. Empreinte audio pour fiabiliser le matching

**Objectif.** Savoir si un morceau YouTube est déjà dans la bibliothèque Rekordbox d'après le
*son* et non d'après le titre. Le matching par nom reste fragile : titres bruités, artistes
écrits différemment, remix, « Unknown », etc.

**Où en est le matching actuel** (point de comparaison) **[vérifié]**
- Correspondance exacte par ID vidéo dans le nom de fichier Rekordbox : fiable, mais ne couvre
  que les morceaux déjà téléchargés par l'outil (243 sur les 803 de l'audit).
- Correspondance par nom : après correction, `check-library --audit` sur la vraie bibliothèque
  donne 496 « même artiste et titre », 21 incertains, 43 qui ne tiennent plus.

**Contrainte majeure à ne pas oublier.** Pour calculer l'empreinte d'un morceau YouTube, il faut
**son audio**, donc le télécharger. L'empreinte ne permet donc pas d'éviter un téléchargement ;
elle sert à :
- départager les cas **incertains** (file de revue, une centaine de morceaux) en téléchargeant
  seulement ceux-là ;
- ou vérifier **après téléchargement** (staging `.incoming/` → empreinte → comparaison → garder
  ou jeter).

**Ce qu'il faudrait.**
- Les empreintes de toute la bibliothèque Rekordbox (2093 fichiers, lus sur disque via
  `FolderPath`/`FileNameL` **[vérifié: champs présents]**), calculées une fois et mises en cache.
  Durée estimée : de l'ordre de la seconde par morceau, donc une demi-heure une seule fois
  **[à vérifier]**.
- Chromaprint (`fpcalc`) ou le muxer `chromaprint` de ffmpeg si compilé avec **[à vérifier]**.
  Nouvelle dépendance externe : à ajouter à `skud doctor`.

**Questions ouvertes.**
- Une empreinte d'un fichier YouTube (AAC/Opus) correspond-elle à celle du MP3 320 kbps issu de
  la même source ? **[à vérifier]**
- Un remix donne-t-il bien une empreinte différente de l'original ? (c'est l'effet voulu)
  **[à vérifier]**
- Et une version « extended » contre « radio edit » ? **[à vérifier]**
- Comment comparer deux empreintes (seuil de similarité) pour limiter faux positifs et faux
  négatifs ? **[à vérifier]**

**Protocole de test (sans rien modifier).**
1. Vérité terrain : les 243 morceaux confirmés par ID vidéo (on connaît le fichier Rekordbox qui
   correspond). Ce sont des paires positives certaines.
2. Négatifs : les paires « même titre, autre artiste » ou « remix contre original » repérées
   par l'audit (par exemple Tainted Love / remix).
3. Télécharger l'audio de ces morceaux YouTube dans un dossier temporaire, calculer les
   empreintes, les comparer à celles de la bibliothèque.
4. Mesurer : part des positives retrouvées, part des négatives écartées, comparées au matching
   par nom actuel.

**Critère de décision.** Ça vaut le coup si l'empreinte retrouve nettement plus de vraies paires
**et** écarte les remix, sans alourdir le flux (temps de calcul, téléchargements en plus). Sinon
on en reste au matching par nom + revue.

---

## 2. Écrire des playlists dans la base Rekordbox (`master.db`)

**Objectif.** Créer ou remplir des playlists Rekordbox directement depuis l'outil (par exemple
une playlist par playlist YouTube), sans passer par l'import manuel des dossiers.

**Ce qu'on sait** (doc [pyrekordbox, tutoriel de la base](https://pyrekordbox.readthedocs.io/en/latest/tutorial/db6.html))
- La doc montre `create_playlist` (avec `seq` et `parent` pour la placer dans un dossier),
  `add_content(path)` pour ajouter un morceau à la collection, et `commit()` pour enregistrer.

**Ce qu'on ne sait pas** (à lever *avant* d'écrire une seule ligne de code)
- **Rekordbox doit-il être fermé pendant l'écriture ?** Un README tiers (un serveur MCP bâti sur
  pyrekordbox) dit que oui et que `pyrekordbox` bloque le commit si Rekordbox tourne. Je n'ai pas
  trouvé cette règle dans la doc officielle de `pyrekordbox`. **[à vérifier]**
- **La signature d'`add_to_playlist`** n'est pas confirmée par les pages consultées : à lire dans
  la référence de l'API de la version installée.
- **Rien ne confirme que l'écriture est sûre sur Rekordbox 7.** Versions testées annoncées par
  la doc : 5.8.6, 6.7.7 et 7.0.9. Une mise à jour de Rekordbox peut tout casser.
  **[à vérifier]**
- Après `add_content`, un changelog indique qu'il faut recharger les tags / analyser les morceaux
  dans Rekordbox. **[à vérifier]**
- Effet sur Rekordbox Cloud, l'export USB, la sauvegarde automatique : inconnu.

**Risques.** Corruption de la bibliothèque (base chiffrée SQLCipher), perte de playlists, état
incohérent entre la base et les fichiers d'analyse. Écrire dans `master.db` n'est pas un usage
officiellement supporté.

**Protocole de test (ordre à respecter).**
1. Lire la documentation de l'API de la version de `pyrekordbox` installée (signatures,
   avertissements). Noter la version de Rekordbox concernée.
2. **Jamais sur la vraie base au début.** Copier `master.db` (et `-wal`/`-shm` s'ils existent)
   dans un dossier temporaire, ouvrir la copie avec `Rekordbox6Database(path=...)`, créer une
   playlist de test, y ajouter 2-3 morceaux, `commit()`, puis relire la copie pour vérifier.
3. Test dans Rekordbox lui-même, seulement si l'étape 2 est propre : Rekordbox **fermé**,
   sauvegarde de `master.db` (il existe déjà des `master.backup*.db` dans le dossier Pioneer, mais
   en faire une à part), remplacer par la copie modifiée, ouvrir Rekordbox, vérifier la playlist,
   puis restaurer la sauvegarde.
4. Vérifier le comportement avec Rekordbox ouvert (est-ce bloqué comme annoncé ?).
5. Si tout passe : une commande avec simulation par défaut (comme `check-library --audit`), une
   sauvegarde automatique avant écriture, et refus d'écrire si Rekordbox tourne.

**Critère de décision.** On n'implémente que si l'étape 3 réussit sans accroc **et** que les
points « à vérifier » ci-dessus sont tous levés. Sinon l'import manuel d'un dossier dans
Rekordbox reste la voie.

---

## Écarté

- **Export XML Rekordbox** : inutile ici. Les morceaux sont dans un dossier, et Rekordbox sait
  les importer directement depuis ce dossier.

## Idées évoquées, mises de côté pour l'instant

- Analyses en lecture seule de la bibliothèque (statistiques, morceaux non analysés, mixage
  harmonique par tonalité/BPM).
- Analyse audio maison (BPM, tonalité) sur les nouveaux téléchargements.
- Tri automatique des nouveaux morceaux en playlists par BPM et tonalité.
