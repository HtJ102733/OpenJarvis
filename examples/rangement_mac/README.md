# 🗂️ Rangement — un agent qui range vos dossiers sur Mac

Une petite application pour Mac qui remet de l'ordre dans vos Téléchargements,
votre Bureau ou n'importe quel dossier en désordre.

- **Aperçu d'abord** : l'app vous montre ce qu'elle compte faire avant de toucher à quoi que ce soit.
- **Ne supprime jamais rien** : les fichiers sont seulement déplacés dans des sous-dossiers.
- **Annulable** : chaque rangement est noté dans l'historique et peut être défait en un clic.
- **Doublons** : les copies identiques sont mises de côté dans `Doublons` pour que vous vérifiiez.
- **Tri par date** (facultatif) : `Images/2026/03/…`
- **Tri intelligent par thème** (facultatif) : Factures, Impôts, Travail… grâce à une IA
  qui tourne **sur votre Mac** ([Ollama](https://ollama.com)), rien n'est envoyé sur Internet.
- **Rangement automatique** : tous les jours à 18 h pour le dossier de votre choix.

Aucune installation à faire en plus : l'app utilise le Python fourni par macOS.

## Installation

1. Téléchargez ce dossier `rangement_mac` sur votre Mac.
2. Double-cliquez sur **`installer.command`**.
   - Si macOS affiche « Élément non ouvert » : cliquez sur **Terminé**, ouvrez l'app
     **Terminal** et collez :
     `xattr -dr com.apple.quarantine ~/Downloads/rangement_mac && bash ~/Downloads/rangement_mac/installer.command`
   - Si macOS propose d'installer les « outils de ligne de commande », acceptez puis relancez.
3. L'app **Rangement** est maintenant dans vos Applications (cherchez « Rangement » dans Spotlight).

**Important :** Rangement passe par l'app Terminal pour accéder à vos dossiers.
Activez-la dans **Réglages Système → Confidentialité et sécurité → Accès complet au disque → Terminal**.
Une fenêtre Terminal reste ouverte pendant que vous utilisez Rangement : c'est normal.

## Utilisation

1. Ouvrez **Rangement** : une page s'ouvre dans votre navigateur.
2. Choisissez un dossier (Téléchargements, Bureau, Documents ou « Autre dossier… »).
3. Cliquez sur **Analyser le dossier**, regardez l'aperçu.
4. Cliquez sur **Ranger maintenant**. Pas content ? **Historique → Annuler**.

L'app se ferme toute seule 10 minutes après la fermeture de la page.

### Ce qui n'est jamais déplacé

- les dossiers déjà présents (seuls les fichiers « en vrac » sont rangés) ;
- les fichiers cachés et les téléchargements en cours ;
- les fichiers modifiés il y a moins de 2 minutes.

Par sécurité, l'app refuse de ranger votre dossier personnel entier.

## Tri intelligent par thème (facultatif)

1. Installez [Ollama](https://ollama.com/download) et ouvrez-le.
2. Dans le Terminal : `ollama pull llama3.2`
3. Cochez **Tri intelligent par thème** dans l'app.

L'IA ne lit que les **noms** des fichiers PDF, documents et tableurs, et les classe en sous-dossiers
(`PDF/Factures`, `Documents/Travail`…).

## En ligne de commande

```bash
python3 organizer.py ~/Downloads                 # aperçu
python3 organizer.py ~/Downloads --apply         # ranger
python3 organizer.py ~/Downloads --apply --dates month --ai
python3 organizer.py --undo                      # annuler le dernier rangement
```

## Désinstaller

Désactivez le rangement automatique dans l'app, puis supprimez
`~/Applications/Rangement.app` et le dossier `~/.rangement` (historique).
