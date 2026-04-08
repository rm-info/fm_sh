# fm_sh

Première mouture d'un explorateur de fichiers synchronisé avec un terminal.

## Ce que fait ce prototype

- un état central `cwd` partagé entre GUI et commandes shell
- navigation par double-clic, breadcrumb, précédent/suivant
- création de fichier et dossier
- renommage, suppression, copie, déplacement
- drag and drop vers un dossier pour déplacer, `Ctrl` + drag pour copier
- terminal intégré qui exécute des commandes shell et réconcilie ensuite le répertoire courant
- journal d'événements et historique des commandes shell

## Lancer l'application

```bash
python3 server.py
```

Puis ouvre `http://127.0.0.1:8000`.

## Notes MVP

- l'état shell persistant est limité au `cwd`; les variables d'environnement et aliases ne sont pas conservés entre deux commandes
- l'ouverture d'un fichier reste minimale dans cette version
- aucune dépendance externe n'est requise
