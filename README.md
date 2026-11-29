# Butterfly - Déploiement

Orchestration conteneurisée complète de la plateforme Butterfly : base de données, messagerie de
développement, API Spring Boot et interface Vue servie par nginx. Ce dépôt ne contient aucun code
applicatif : le backend et le frontend vivent dans leurs propres dépôts et y portent chacun leur
`Dockerfile`. Celui-ci les assemble.

## Sommaire

- [Arborescence attendue](#arborescence-attendue)
- [Versions compatibles](#versions-compatibles)
- [Prérequis](#prérequis)
- [Démarrage rapide](#démarrage-rapide)
- [Services](#services)
- [Ordre de démarrage et contrôles de santé](#ordre-de-démarrage-et-contrôles-de-santé)
- [Configuration](#configuration)
- [Données persistantes](#données-persistantes)
- [SonarQube](#sonarqube)
- [Test de charge](#test-de-charge)
- [Kubernetes (staging, production et démonstration)](#kubernetes-staging-production-et-démonstration)
- [Pré-production](#pré-production)
- [Contenus de démonstration](#contenus-de-démonstration)
- [Commandes utiles](#commandes-utiles)
- [Requêtes lentes](#requêtes-lentes)
- [Sauvegarde des données](#sauvegarde-des-données)
- [Limites assumées](#limites-assumées)
- [Conventions](#conventions)
- [Historique des versions](#historique-des-versions)

## Arborescence attendue

Les trois dépôts sont clonés côte à côte. Les chemins vers le backend et le frontend sont
configurables (`BACKEND_PATH` et `FRONTEND_PATH` dans le `.env`) si vos clones portent d'autres
noms ou vivent ailleurs.

```
workspace/
  butterfly/            dépôt backend, contient son propre Dockerfile
  butterfly-front/      dépôt frontend, contient son Dockerfile et nginx.conf
  butterfly-deploy/     ce dépôt
    docker-compose.yml
    .env
    swagger.htpasswd    identifiants d'accès à la documentation de l'API
```
## Versions compatibles

Les trois dépôts sont versionnés séparément mais forment un ensemble : ce fichier
compose fournit au backend et au frontend des variables que leurs versions doivent
connaître.

| Version de ce dépôt | Backend | Frontend |
|---------------------|---------|----------|
| 1.10.0              | 3.5.0   | 3.5.0    |
| 1.9.0               | 3.4.0   | 3.4.0    |
| 1.8.0               | 3.3.0   | 3.3.0    |
| 1.7.0               | 3.2.0   | 3.2.0    |
| 1.6.0               | 3.1.0   | 3.1.0    |
| 1.5.0               | 3.0.0   | 3.0.0    |
| 1.4.0               | 2.0.1   | 2.0.1    |
| 1.3.0               | 1.9.0   | 1.8.0    |
| 1.2.0               | 1.8.0   | 1.7.0    |

Rien ne vérifie cet accord au démarrage. Un dépôt de déploiement récent associé à un
backend plus ancien fournit des variables d'environnement que celui-ci ignore sans
message d'erreur : la valeur par défaut du backend s'applique en silence.

Le cas le plus visible est `TZ`, introduit en 1.3.0. Un backend antérieur ne le lit
pas et continue de tourner en UTC, ce qui décale les dates affichées.

En cas de doute, comparer le `CHANGELOG.md` des trois dépôts et vérifier que les
variables citées par le fichier compose existent bien dans le
`application-docker.yml` du backend.

## Prérequis

- Docker et Docker Compose (plugin `docker compose`, pas l'ancien `docker-compose`)
- Environ 2 Go de mémoire disponibles pour les services applicatifs, 4 Go si SonarQube est lancé

## Démarrage rapide

```bash
cp .env.example .env
openssl rand -base64 48        # à coller dans JWT_SECRET
# renseigner les mots de passe marqués obligatoires dans .env

# Obligatoire avant le premier démarrage. Docker crée un répertoire quand la source
# d'un montage de fichier n'existe pas et la documentation renvoie alors une erreur 500.
printf 'admin:' > swagger.htpasswd
openssl passwd -apr1 >> swagger.htpasswd

docker compose up -d --build
```

Une fois les contrôles de santé passés (le backend met une à deux minutes à démarrer) :

- interface : `http://localhost` (ou le port défini par `FRONTEND_PORT`)
- documentation de l'API : `http://localhost/swagger-ui.html`, protégée par authentification
  basique nginx avec les identifiants de `swagger.htpasswd`, puis réacheminée vers le backend dont
  le profil `docker` active Swagger. Le mot de passe n'est pas récupérable, le fichier ne contenant
  qu'une empreinte : en cas d'oubli, régénérer le fichier puis `docker compose restart frontend`
- boîte aux lettres Mailpit : `http://localhost:8025`

En dehors de ces chemins, l'API n'est joignable qu'à travers nginx sous `/api`. Le backend
n'expose aucun port sur l'hôte.

La connexion initiale utilise le compte administrateur défini dans le `.env` créé au premier
démarrage du backend.

## Services

- **mysql** (`mysql:8.4`) : base de données. Aucun port n'est publié sur l'hôte : le backend la
  joint par le réseau interne. Pour l'inspecter depuis un client SQL, décommenter la publication
  du port dans `docker-compose.yml` puis la recommenter.
- **mailpit** : serveur SMTP de développement. Il capture tous les messages émis par le backend
  (vérification d'adresse, réinitialisation de mot de passe) et les présente dans une interface
  web sans qu'aucun ne quitte la machine.
- **backend** : API Spring Boot construite depuis le dépôt backend avec le profil Spring `docker`
  (`prod` en pré-production).
  Elle n'expose aucun port sur l'hôte : seul nginx la joint par le réseau interne.
- **frontend** : fichiers statiques Vue servis par nginx (variante non privilégiée, sans root,
  écoutant sur le port 8080 interne), qui réachemine aussi `/api/` vers le backend. C'est le seul
  point d'entrée de la plateforme.
- **redis** : cache de l'état des comptes et des sessions, relu à chaque requête authentifiée.
  Rien n'est écrit sur disque et la mémoire est bornée (`REDIS_MAXMEMORY`). Le backend n'attend pas
  qu'il soit prêt et lit la base directement s'il est absent. `CACHE_TYPE=simple` dans
  `.env` permet de s'en passer.
- **caddy** (pré-production seulement, `docker-compose.preprod.yml`) : terminaison HTTPS et
  certificat Let's Encrypt automatique devant nginx. Voir [PREPROD.md](PREPROD.md).
- **sonarqube** : analyse de qualité dans un profil séparé (voir plus bas).

## Ordre de démarrage et contrôles de santé

Le backend n'est lancé qu'une fois MySQL déclaré sain (`condition: service_healthy`). C'est la
différence entre « le conteneur tourne » et « le service répond » : MySQL accepte des connexions
bien avant d'être prêt.

Le frontend, lui, démarre dès que le conteneur du backend est lancé (`condition: service_started`)
sans attendre sa bonne santé. Spring Boot met plusieurs dizaines de secondes à démarrer : servie
tout de suite, l'interface affiche au moins sa page de connexion et le message d'erreur du premier
appel, là où l'attente donnerait une connexion refusée sans aucune indication.

- MySQL : `mysqladmin ping` sans mot de passe. La commande renvoie 0 dès que le serveur est
  vivant et passer le mot de passe l'inscrirait dans la configuration du conteneur, lisible par
  `docker inspect`.
- Backend : appel de `/actuator/health` avec une période de grâce de 90 secondes couvrant le
  démarrage de Spring Boot.
- Frontend : `wget --spider` sur la racine servie par nginx. La commande vient de BusyBox déjà
  présent dans l'image alpine et ne demande que l'en-tête sans télécharger la page.

## Configuration

Toutes les valeurs proviennent du fichier `.env`, jamais du `docker-compose.yml` versionné. Le
fichier `.env.example` documente chaque variable, y compris tous les réglages du backend. Une
ligne commentée montre la valeur par défaut sans l'imposer : il suffit de la décommenter dans le
`.env` pour la changer. Les obligatoires sont les mots de passe de la base, la clé `JWT_SECRET`
et le compte administrateur.

Trois points méritent une attention particulière :

- `FRONTEND_PORT`, `CORS_ALLOWED_ORIGINS` et `MAIL_FRONT_BASE_URL` décrivent la même adresse,
  celle que l'utilisateur tape dans son navigateur, jamais un nom de service Docker. Elles se
  modifient ensemble. Rien ne signale l'oubli au démarrage : les e-mails partent simplement avec
  des liens qui ne mènent nulle part.
- `APP_NAME` et `APP_TAGLINE` sont figées dans les fichiers du frontend à la construction de
  l'image : les changer impose un `docker compose up -d --build frontend`.
- Une variable du `.env` n'atteint un conteneur que si elle est listée dans le bloc
  `environment` du service concerné. Compose lit le `.env` pour remplacer les `${...}` de ce
  fichier, il ne transmet rien de lui-même. Ajouter un réglage au `.env.example` sans l'ajouter
  au `docker-compose.yml` donne une variable qui semble configurable et qui ne fait rien. Les
  réglages facultatifs du backend y sont écrits sans valeur (`LEARNING_MAX_GRADE:`) : Compose
  reprend celle du `.env`, ou ne transmet rien et le backend garde sa valeur par défaut.
  `scripts/check-backend-env.sh ../butterfly` signale tout oubli, et la CI le lance à chaque
  pull request.

La messagerie vise Mailpit par défaut mais chaque variable `MAIL_*` est surchargeable depuis le
`.env` : décommenter le bloc Brevo de `.env.example` suffit à basculer sur un envoi réel, sans
toucher au `docker-compose.yml`.

## Données persistantes

Les volumes nommés font survivre les données à la reconstruction des images :

- `mysql_data` : la base de données
- `backend_uploads` : fichiers téléversés (soumissions d'exercices, fichiers joints aux énoncés,
  images, vidéos). Le montage porte sur `/app/uploads` en entier, tout nouveau sous-répertoire de
  stockage est donc couvert sans modifier le `docker-compose.yml`
- `sonarqube_data`, `sonarqube_extensions`, `sonarqube_logs` : projet, jetons et historique
  d'analyse

`docker compose down` les conserve, `docker compose down -v` les supprime définitivement.

Les journaux du backend ne suivent pas cette règle. Ils ne sont pas écrits dans un volume :
la sortie standard du conteneur est collectée par Docker et se consulte avec
`docker compose logs backend`. Un `docker compose down` les emporte, sans `-v`.

## SonarQube

SonarQube vit dans le profil `tools` : il ne démarre pas avec les services applicatifs car il n'a
rien à faire dans un lancement courant et réclame à lui seul environ deux gigaoctets de mémoire.

```bash
docker compose --profile tools up -d
```

L'interface est disponible sur `http://localhost:9000`. L'analyse elle-même se lance depuis les
dépôts backend et frontend selon leurs README respectifs.

Le premier accès se fait avec `admin` / `admin` et SonarQube impose aussitôt un nouveau mot de
passe. Ce mot de passe est enregistré dans le volume `sonarqube_data` avec les projets et les
jetons : il survit à la suppression du conteneur et au changement de version de l'image. Si
`admin` / `admin` est refusé, c'est donc qu'un volume d'une installation précédente est réutilisé.
Sans l'ancien mot de passe, repartir de volumes vides efface l'historique des analyses :

```bash
docker compose --profile tools rm -sf sonarqube
docker volume ls --filter name=sonarqube        # noter les noms exacts, préfixés par le projet
docker volume rm butterfly-deploy_sonarqube_data butterfly-deploy_sonarqube_extensions butterfly-deploy_sonarqube_logs
docker compose --profile tools up -d sonarqube
```

## Test de charge

`loadtest/browse.js` simule des apprenants et un formateur qui parcourent la plateforme : profil,
blocs, modules, cours et recherche. Il utilise les comptes créés par `demo/seed.mjs`, à lancer
avant. [k6](https://k6.io) tourne dans un conteneur, rien n'est à installer :

```bash
docker run --rm -i --network host -e BASE_URL=http://localhost -e VUS=20 \
  grafana/k6:1.0.0 run - < loadtest/browse.js
```

Le test monte à `VUS` utilisateurs simultanés en 30 secondes, tient 2 minutes puis redescend.
Il échoue si plus de 1 % des requêtes sont en erreur ou si le 95e centile dépasse 500 ms
(800 ms pour la recherche). Chaque compte ne se connecte qu'une fois au début : la connexion est
limitée à 20 tentatives en rafale par adresse IP régénérées en 5 minutes.

Pour viser la pré-production depuis un autre poste, remplacer `BASE_URL` par son adresse. Tous les
utilisateurs virtuels partagent alors la même adresse IP, ce qui ne gêne pas ce test.

Pour vérifier le cache des images, la seconde demande d'une même image doit renvoyer `HIT` :

```bash
curl -sI http://localhost/api/media/images/<chemin> | grep X-Cache-Status
```

## Kubernetes (staging, production et démonstration)

Le dossier `k8s/` décrit l'hébergement en ligne : un cluster k3s sur un seul serveur, piloté par
Argo CD à partir de ce dépôt. Trois environnements y tournent, chacun dans son namespace :

- **staging** (`staging.butterfly.cheridanh.fr`) : mis à jour automatiquement par la CI du backend
  et du frontend après chaque poussée sur `main` ;
- **production** (`butterfly.cheridanh.fr`) : mise à jour par la fusion d'une pull request que la
  CI prépare sur chaque tag de version ;
- **démonstration** (`demo.butterfly.cheridanh.fr`) : même version que la production, sans
  sauvegarde, remise à zéro après usage par `scripts/reset-demo-k8s.sh`.

Secrets chiffrés (Sealed Secrets), certificats Let's Encrypt (cert-manager), sauvegardes
nocturnes chiffrées hors du serveur (restic) et supervision externe complètent l'ensemble. Le
dossier `server/` contient les scripts de préparation du serveur.

Démarrage d'un cluster : [k8s/README.md](k8s/README.md). Mise en service, exploitation,
sauvegardes et supervision de l'application : [k8s/butterfly/README.md](k8s/butterfly/README.md).

## Pré-production

Sur le serveur de Butterfly, cette pré-production Docker Compose est remplacée par Kubernetes
(section précédente). Elle reste documentée pour un serveur sans Kubernetes.

`docker-compose.preprod.yml` complète la pile pour un serveur exposé à Internet : Caddy termine le
HTTPS avec un certificat Let's Encrypt obtenu et renouvelé automatiquement, et devient le seul
accès public. Le backend y tourne avec le profil Spring `prod` et non `docker`, pour que la
pré-production teste la configuration de production. Le guide pas à pas (serveur, DNS, pare-feu,
Brevo, sauvegardes, mises à jour) est dans [PREPROD.md](PREPROD.md).

```bash
docker compose -f docker-compose.yml -f docker-compose.preprod.yml up -d --build
```

## Contenus de démonstration

Le dossier `demo` charge par l'API des blocs complets (modules, cours, exercices et quiz), une
gestionnaire, un formateur et deux apprenants dont l'adresse est confirmée. Une fois la pile démarrée et le backend
sain :

```bash
node --env-file=.env demo/seed.mjs
```

Le détail des comptes créés et des options figure dans [demo/README.md](demo/README.md).

Pour repartir d'une base vierge après des essais, sur un poste de développement uniquement :

```bash
scripts/reset-demo.sh
```

Le script supprime la base et les fichiers téléversés, redémarre la pile puis recharge la démo.
Il refuse de tourner si le `.env` désigne un vrai relais SMTP, signe d'une pré-production.

Deux options changent l'état de départ :

```bash
scripts/reset-demo.sh --contents-only   # contenus seuls, aucun compte en dehors de l'administrateur
scripts/reset-demo.sh --with-activity   # contenus, comptes et activité des apprenants
```

Avec `--with-activity`, six apprenants ont déjà un parcours : cours terminés, exercices corrigés
ou en attente, quiz réussis ou retentés, badges. C'est l'état à montrer quand l'application doit
paraître utilisée.

## Commandes utiles

```bash
docker compose ps                          # état et santé des services
docker compose logs -f backend             # suivre les journaux d'un service
docker compose up -d --build backend       # reconstruire un seul service
docker compose down                        # arrêter en conservant les données
docker compose down -v                     # arrêter et tout effacer
```

## Requêtes lentes

MySQL écrit dans `/var/lib/mysql/slow.log` toute requête de plus d'une seconde avec sa durée
(`Query_time`), le nombre de lignes lues (`Rows_examined`) et son texte. Le journal est rangé dans
le volume de données : il survit aux redémarrages et reste presque vide tant que tout va bien.

Lire les dernières entrées :

```bash
# Docker Compose
docker compose exec mysql tail -n 50 /var/lib/mysql/slow.log

# Kubernetes (remplacer butterfly-prod par butterfly-staging ou butterfly-demo)
kubectl -n butterfly-prod exec mysql-0 -- tail -n 50 /var/lib/mysql/slow.log
```

Compter les requêtes lentes enregistrées :

```bash
kubectl -n butterfly-prod exec mysql-0 -- grep -c '^# Query_time' /var/lib/mysql/slow.log
```

Une requête signalée s'analyse ensuite avec `EXPLAIN` devant son texte : un `type: ALL` sur une
grosse table indique une lecture complète, souvent le signe d'un index manquant.

Vider le journal (il est recréé à la prochaine requête lente) :

```bash
kubectl -n butterfly-prod exec mysql-0 -- sh -c \
  'truncate -s 0 /var/lib/mysql/slow.log'
```

## Sauvegarde des données

Les volumes nommés survivent à `docker compose down` et à la reconstruction des images,
mais pas à `docker compose down -v` qui les supprime définitivement. Deux volumes portent
des données irremplaçables : `mysql_data` et `backend_uploads`.

```bash
# Base de données
docker compose exec mysql mysqldump -u root -p"$DB_ROOT_PASSWORD" --databases butterfly \
  > sauvegarde-butterfly-$(date +%F).sql

# Fichiers téléversés (rendus, pièces jointes, médias)
docker run --rm -v butterfly-deploy_backend_uploads:/data -v "$PWD":/sauvegarde alpine \
  tar czf /sauvegarde/uploads-$(date +%F).tar.gz -C /data .
```

Le préfixe des volumes correspond au nom du répertoire contenant le `docker-compose.yml`.
`docker volume ls` donne les noms exacts.

`scripts/backup.sh` automatise ces deux sauvegardes avec une rotation sur 7 jours. Son usage
avec cron et la restauration sont décrits dans [PREPROD.md](PREPROD.md#8-sauvegardes).

## Limites assumées

Sans le complément de pré-production, cette orchestration vise la démonstration et
l'intégration, pas un serveur exposé :

- le backend tourne avec le profil Spring `docker` : connexion à la base sans TLS et Swagger
  actif. `docker-compose.preprod.yml` le passe sur le profil `prod`, qui exige TLS vers la base et
  coupe Swagger,
- Mailpit et SonarQube ne sont joignables que depuis la machine hôte (`127.0.0.1`). Pour les
  consulter depuis un autre poste, passer par un tunnel SSH plutôt que d'ouvrir leurs ports,
- sans le complément de pré-production, l'interface est servie en HTTP simple. L'authentification
  basique qui protège la documentation de l'API circule alors en clair. Sur un serveur exposé,
  toujours démarrer avec `docker-compose.preprod.yml`, qui ajoute le HTTPS,
- une image supprimée peut encore être servie par le cache de nginx pendant une journée au plus,
  et par le cache du navigateur tant qu'il la garde. Son nom étant un UUID, il faut déjà connaître
  l'adresse pour la demander,
- les plafonds mémoire sont dimensionnés pour un poste de développement. Un serveur avec
  plusieurs utilisateurs simultanés demanderait de les relever et de mesurer plutôt que
  de deviner.

## Conventions

Ce dépôt suit les mêmes conventions que le backend et le frontend.

### Pull requests

Toute modification passe par une branche et une pull request. Le modèle
`.github/pull_request_template.md` préremplit la description avec la liste des vérifications à
cocher avant la fusion. Seule exception : le déploiement en staging que la CI du backend et du
front pousse directement sur `main` avec la clé de déploiement. La règle de protection de `main`
autorise donc cette clé à passer outre et interdit le `push --force` à tous.

### Tags Git

Un tag annoté par version publiée, nommé `vMAJEUR.MINEUR.CORRECTIF`.

Le message suit toujours la même forme en anglais comme les commits :

```text
Titre court sans point final

- premier changement notable
- deuxième changement notable
- troisième changement notable
```

Trois à cinq puces sans point final. Le tag doit se lire en trois secondes depuis
`git tag -n99` : le détail vit dans [CHANGELOG.md](CHANGELOG.md) qui reste la référence.

Toujours créer le tag avec `-a` et `-m`. Sans `-m`, Git reprend le message du commit
désigné, ce qui produit un tag annonçant `chore(release): bump version` au lieu du
contenu de la version.

## Historique des versions

Version courante : **v1.15.0**.

L'historique complet des versions avec le détail de chaque livraison est dans [CHANGELOG.md](CHANGELOG.md).
