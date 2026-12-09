<p align="center">
  <img src="linux_widget/icons/linux-widget.png" alt="Logo de Linux Widget" width="128">
</p>

<h1 align="center">Linux Widget</h1>

<p align="center">
  Widgets de bureau pour Linux : processeur, mémoire, stockage et réseau, chacun dans sa propre fenêtre.
</p>

Les widgets restent sur le bureau, sans cadre, sous les autres fenêtres. Fermer les réglages ne les retire pas. Au prochain démarrage de session, ils reviennent tout seuls.

## Aperçu

<p align="center">
  <img src="assets/widgets-transparent.png" alt="Rendu des widgets en mode transparent sur le bureau">
</p>

<p align="center">
  <em>Tous les widgets avec un fond transparent à 100 % : seuls le texte, les icônes et les graphiques restent affichés.</em>
</p>

<p align="center">
  <img src="assets/transparency-comparison.png" alt="Comparaison des niveaux de transparence : 0 %, 50 % et 100 %">
</p>

<p align="center">
  <em>Comparaison de la transparence du fond (0 %, 50 % et 100 %) avec différents thèmes de couleur.</em>
</p>

## Widgets

| Widget | Ce qu’il affiche |
| --- | --- |
| **Processeur** | Charge globale, anneau, barres par cœur, nombre de cœurs et fréquence |
| **Mémoire** | Pourcentage utilisé et volume occupé sur le total |
| **Stockage** | Occupation du disque choisi dans les réglages |
| **Réseau** | Débit en réception et en émission, avec un historique |
| **Binaire** | Flux animé de `0` et `1` redimensionnable |

## Utilisation

- **Glisser** un widget pour le déplacer. La position est enregistrée.
- **Survoler** un widget pour afficher les boutons réglages et masquer.
- **Clic droit** : Réglages, Masquer ce widget, Retirer tous les widgets.
- **Relancer** l’application alors que les widgets sont déjà là ouvre les réglages.

Dans les réglages :

- afficher ou masquer chaque widget ;
- choisir une couleur (cyan, menthe, ambre, violet, rose, bleu) ou une couleur personnalisée ;
- régler la transparence du fond (à 100 %, le fond disparaît ; le texte, les icônes et les graphiques restent opaques) ;
- choisir le disque affiché par le widget Stockage.

## Installation

Dépendances sur Debian, Ubuntu et dérivés :

```bash
sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-psutil
```

Puis, depuis ce dépôt :

```bash
./run.sh
```

`python3-psutil` peut être remplacé par :

```bash
pip install -r requirements.txt
```

Si `python3-gi-cairo` manque, le programme tente de récupérer le pont Cairo tout seul. En cas d’échec, installez le paquet ci-dessus.

Le premier lancement crée une entrée de démarrage automatique dans `~/.config/autostart/linux-widget.desktop`.

## Lancement

```bash
./run.sh
```

Le script pose les widgets puis se termine. Ils continuent de tourner dans un autre processus. Les messages vont dans `~/.config/linux-widget/widget.log`.

Sous GNOME Wayland, la transparence passe par XWayland. Pour forcer l’autre backend :

```bash
LINUX_WIDGET_BACKEND=wayland ./run.sh
```

Si aucun widget n’est activé, le démarrage avec la session ne rouvre rien. Relancer `./run.sh` ouvre les réglages pour les remettre.

## Configuration

Les réglages sont dans `~/.config/linux-widget/config.json` : couleur, transparence, disque, visibilité et position de chaque widget.

## Prérequis

- Linux avec une session graphique GTK 3 (GNOME, et les environnements qui fournissent GTK 3)
- Python 3
- PyGObject, GTK 3, Cairo, psutil
