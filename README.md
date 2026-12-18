# Butterfly - Déploiement

Ce dépôt assemble la plateforme Butterfly. Il ne contient aucun code applicatif : le backend et le
frontend vivent dans leurs propres dépôts avec leur `Dockerfile`.

Deux façons de lancer la plateforme :

- **Docker Compose** sur un poste de développement ou pour une démonstration locale ;
- **Kubernetes** (k3s et Argo CD) pour le staging, la production et la démonstration en ligne.

## Sommaire

- [Démarrage rapide (Docker Compose)](#démarrage-rapide-docker-compose)
- [Services](#services)
- [Configuration](#configuration)
- [Contenus de démonstration](#contenus-de-démonstration)
- [Kubernetes](#kubernetes)
- [Exploitation](#exploitation)
- [Limites de la pile locale](#limites-de-la-pile-locale)
- [Conventions](#conventions)
- [Historique des versions](#historique-des-versions)

## Démarrage rapide (Docker Compose)

Les trois dépôts sont clonés côte à côte. `BACKEND_PATH` et `FRONTEND_PATH` dans le `.env`
permettent d'autres emplacements.

```
workspace/
  butterfly/            backend
  butterfly-front/      frontend
  butterfly-deploy/     ce dépôt
```

Prérequis : Docker avec le plugin `docker compose`, environ 2 Go de mémoire libre (4 Go avec
SonarQube).

```bash
cp .env.example .env
openssl rand -base64 48        # à coller dans JWT_SECRET
# renseigner les mots de passe marqués obligatoires dans .env

# À créer avant le premier démarrage : sinon Docker crée un répertoire à la place du fichier.
printf 'admin:' > swagger.htpasswd
openssl passwd -apr1 >> swagger.htpasswd

docker compose up -d --build
```

Le backend met une à deux minutes à démarrer. Ensuite :

- interface : `http://localhost` (ou le port `FRONTEND_PORT`) ;
- documentation de l'API : `http://localhost/swagger-ui.html` protégée par les identifiants de
  `swagger.htpasswd` ;
- boîte aux lettres Mailpit : `http://localhost:8025`.

La première connexion utilise le compte administrateur défini dans le `.env`.

## Services

| Service | Rôle |
|---|---|
| `mysql` | Base de données. Aucun port publié sur l'hôte. |
| `redis` | Cache des comptes et des sessions, sans écriture disque. Le backend s'en passe s'il est absent (`CACHE_TYPE=simple`). |
| `backend` | API Spring Boot, profil `docker`. Joignable uniquement par nginx. |
| `frontend` | Interface Vue servie par nginx non privilégié. Seul point d'entrée, réachemine `/api/`. |
| `mailpit` | SMTP de développement : capture tous les e-mails sans les envoyer. |
| `sonarqube` | Analyse de qualité, profil `tools` : `docker compose --profile tools up -d`. |

Le backend attend que MySQL soit sain. Le frontend démarre sans attendre le backend : il affiche
ainsi sa page de connexion et un message clair pendant le démarrage de Spring Boot.

Volumes persistants : `mysql_data`, `backend_uploads` et ceux de SonarQube.
`docker compose down` les garde, `docker compose down -v` les supprime.

## Configuration

Toutes les valeurs viennent du `.env`. Le fichier `.env.example` documente chaque variable avec
tous les réglages du backend et leur valeur par défaut en commentaire.

Trois pièges à connaître :

- `FRONTEND_PORT`, `CORS_ALLOWED_ORIGINS` et `MAIL_FRONT_BASE_URL` décrivent la même adresse,
  celle du navigateur. Elles changent ensemble, sinon les liens des e-mails ne mènent nulle part.
- `APP_NAME` et `APP_TAGLINE` sont figées à la construction du frontend :
  `docker compose up -d --build frontend` après un changement.
- Une variable n'atteint un conteneur que si elle figure dans son bloc `environment`.
  `scripts/check-backend-env.sh ../butterfly` signale un oubli. La CI le lance à chaque pull
  request.

Pour envoyer de vrais e-mails, décommenter le bloc Brevo de `.env.example` dans le `.env`.

## Contenus de démonstration

Le dossier `demo/` charge par l'API des blocs complets et des comptes de test. Détail des comptes
et des options : [demo/README.md](demo/README.md).

```bash
node --env-file=.env demo/seed.mjs       # charger la démo, backend démarré
scripts/reset-demo.sh                    # repartir d'une base vierge (poste de développement)
scripts/reset-demo.sh --contents-only    # contenus seuls, sans comptes
scripts/reset-demo.sh --with-activity    # contenus, comptes et parcours d'apprenants
```

`reset-demo.sh` refuse de tourner si le `.env` désigne un vrai relais SMTP.

## Kubernetes

Le dossier `k8s/` décrit l'hébergement en ligne : un cluster k3s sur un serveur, piloté par
Argo CD à partir de ce dépôt.

| Environnement | Adresse | Mise à jour |
|---|---|---|
| staging | `staging.butterfly.cheridanh.fr` | automatique, après chaque poussée sur `main` du backend ou du frontend |
| production | `butterfly.cheridanh.fr` | fusion de la pull request préparée par la CI sur un tag de version |
| démonstration | `demo.butterfly.cheridanh.fr` | avec la production, remise à zéro par `scripts/reset-demo-k8s.sh` |

Secrets chiffrés (Sealed Secrets), certificats Let's Encrypt (cert-manager) et sauvegardes
nocturnes chiffrées hors du serveur (restic) complètent l'ensemble.

- Préparer le serveur et le cluster : [k8s/README.md](k8s/README.md)
- Mettre en service et exploiter l'application : [k8s/butterfly/README.md](k8s/butterfly/README.md)

## Exploitation

```bash
docker compose ps                          # état et santé des services
docker compose logs -f backend             # suivre les journaux
docker compose up -d --build backend       # reconstruire un service
scripts/backup.sh                          # sauvegarder base et fichiers (rotation 7 jours)
```

**Requêtes lentes.** MySQL écrit toute requête de plus d'une seconde dans
`/var/lib/mysql/slow.log` :

```bash
docker compose exec mysql tail -n 50 /var/lib/mysql/slow.log
kubectl -n butterfly-prod exec mysql-0 -- tail -n 50 /var/lib/mysql/slow.log
```

Une requête signalée s'analyse avec `EXPLAIN`. Un `type: ALL` sur une grosse table signale souvent
un index manquant.

**Test de charge.** `loadtest/browse.js` simule des apprenants et un formateur avec les comptes de
la démo :

```bash
docker run --rm -i --network host -e BASE_URL=http://localhost -e VUS=20 \
  grafana/k6:1.0.0 run - < loadtest/browse.js
```

Il échoue au-delà de 1 % d'erreurs ou d'un 95e centile de 500 ms (800 ms pour la recherche).

**SonarQube.** Premier accès avec `admin` / `admin` puis nouveau mot de passe imposé. Il est
gardé dans le volume `sonarqube_data`. Si `admin` est refusé, un ancien volume est réutilisé.

## Limites de la pile locale

La pile Docker Compose vise le développement et la démonstration, pas un serveur exposé :

- le profil `docker` du backend se connecte à la base sans TLS et active Swagger ;
- l'interface est servie en HTTP simple ;
- Mailpit et SonarQube n'écoutent que sur `127.0.0.1` : passer par un tunnel SSH ;
- les plafonds mémoire sont dimensionnés pour un poste de développement.

Pour un serveur exposé à Internet, utiliser Kubernetes.

## Conventions

**Pull requests.** Toute modification passe par une branche et une pull request avec le modèle
`.github/pull_request_template.md`. Seule exception : la CI du backend et du frontend pousse
directement la version du staging sur `main` avec sa clé de déploiement.

**Tags Git.** Un tag annoté `vMAJEUR.MINEUR.CORRECTIF` par version, créé avec `-a` et `-m`. Le
message est en anglais : un titre court, une ligne vide puis trois à cinq puces. Le détail vit dans
le CHANGELOG.

```text
Short title without final period

- first notable change
- second notable change
```

**Versions compatibles.** Les trois dépôts sont versionnés séparément. Les versions déployées
ensemble sont celles de `k8s/butterfly/prod/kustomization.yaml`. Une variable du `.env` inconnue
d'un backend plus ancien est ignorée sans message : en cas de doute, comparer les CHANGELOG.

## Historique des versions

Version courante : **v1.15.0**. Historique complet : [CHANGELOG.md](CHANGELOG.md).
