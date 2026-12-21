# Butterfly sur Kubernetes

Manifestes de l'application, organisés avec Kustomize : une base commune et un dossier par
environnement, qui la reprend et la complète.

```text
butterfly/
  base/                 Commun à tous les environnements
    mysql.yaml          Base de données (StatefulSet, volume de 5 Go)
    redis.yaml          Cache, sans persistance
    backend.yaml        API Spring Boot et volume des fichiers téléversés (10 Go)
    frontend.yaml       nginx : interface Vue et réacheminement de /api
    middlewares.yaml    Traefik : redirection HTTPS et en-tête HSTS
    network-policies.yaml
    backup.yaml         Sauvegarde nocturne vers un stockage S3 (restic), signalée à Healthchecks.io
    backend.env         Catalogue de tous les réglages du backend
  staging/              https://staging.butterfly.cheridanh.fr
    ingress.yaml        Domaine et certificat
    mailpit.yaml        Capture des e-mails
    backend.env         Adresses publiques et messagerie
    secrets/            Secrets chiffrés (SealedSecrets)
  prod/                 https://butterfly.cheridanh.fr
    ingress.yaml        Domaine et certificat
    backend.env         Adresses publiques, relais SMTP Brevo, Swagger désactivé
    secrets/            Secrets chiffrés (SealedSecrets)
  demo/                 https://demo.butterfly.cheridanh.fr
    ingress.yaml        Domaine et certificat
    backend.env         Adresses publiques, relais SMTP Brevo, Swagger désactivé
    secrets/            Secrets chiffrés (SealedSecrets), sans ceux des sauvegardes
  seal-secrets.sh       Production des secrets chiffrés
```

Pour voir le résultat final d'un environnement, tel qu'Argo CD l'applique :

```bash
kubectl kustomize k8s/butterfly/staging
```

## Principes

- **Même image partout.** Les images publiées par la CI sont celles de Docker Compose. Seule
  la configuration change, par variables d'environnement.
- **Version fixée par le dépôt.** Chaque environnement désigne ses images par l'étiquette
  `sha-<commit>`, immuable. Déployer une version revient à modifier cette étiquette dans le
  `kustomization.yaml` de l'environnement. Pour le staging, la CI s'en charge (voir plus bas).
- **Moindre privilège.** Aucun conteneur ne tourne en root, aucun ne peut élever ses
  privilèges, et le réseau n'autorise que les flux nécessaires : Traefik vers l'interface,
  l'interface vers le backend, le backend vers MySQL, Redis et Mailpit. Le projet Argo CD
  `butterfly` (`../apps/project-butterfly.yaml`) limite les déploiements à ce dépôt aux trois
  namespaces et aux types de ressources utilisés.
- **Conteneurs en lecture seule.** Le composant `components/read-only-root` interdit l'écriture
  dans les conteneurs sauf dans les dossiers où ils écrivent vraiment. Il est activé en
  staging ; voir « Étendre la lecture seule » pour la démo et la production.
- **Garde-fou de ressources.** Une LimitRange (`base/limit-range.yaml`) donne des valeurs par
  défaut à tout conteneur qui n'en déclare pas et plafonne sa mémoire.
- **Données protégées.** Les volumes ne sont jamais supprimés par Argo CD.

### Profil Spring `docker` et non `prod`

Le backend tourne avec le profil `docker`, celui de Docker Compose. Le profil `prod` est fait
pour une installation classique sur un serveur, et convient mal à un conteneur :

- il écrit ses journaux dans un fichier, dans le conteneur. Sous Kubernetes, seule la sortie
  standard est collectée (`kubectl logs`) : le fichier serait une copie que personne ne lit,
  perdue à chaque redémarrage ;
- il exige TLS vers la base de données. Ici, MySQL et le backend communiquent dans le cluster,
  sur un réseau privé que les NetworkPolicies réservent au backend.

Le profil `docker` applique en revanche les migrations Flyway au démarrage et journalise sur
la sortie standard. Ce qui doit différer en production (Swagger désactivé) se règle par
variable d'environnement, dans le dossier de l'environnement.

## Mettre en service un environnement

Exemple du staging. Les commandes se lancent depuis la racine du dépôt, sur le poste.

### 1. Prérequis

- Un enregistrement DNS `A` de `staging.butterfly.cheridanh.fr` vers l'adresse du serveur.
  cert-manager ne peut pas obtenir de certificat avant sa propagation
  (`dig +short staging.butterfly.cheridanh.fr`).
- `kubeseal` (`brew install kubeseal`) et le certificat `k8s/sealed-secrets-cert.pem`
  (voir `k8s/README.md`).
- Un fichier de comptes pour Swagger, hors du dépôt :

  ```bash
  htpasswd -nB <utilisateur> > ~/swagger.htpasswd
  ```

- Un jeton GitHub pour lire les images privées : GitHub, Settings, Developer settings,
  Personal access tokens, **Tokens (classic)**, avec le seul droit `read:packages`. GHCR n'accepte
  que les jetons classiques, pas ceux à granularité fine.

### 2. Chiffrer les secrets

```bash
k8s/butterfly/seal-secrets.sh staging
```

Le script demande chaque valeur, sans l'afficher, et écrit les fichiers chiffrés dans
`k8s/butterfly/staging/secrets/`. Générer les mots de passe et la clé JWT avec
`openssl rand -base64 48`, et les ranger dans le gestionnaire de mots de passe avant de les
saisir : un secret chiffré ne se relit pas.

| Secret              | Contenu                                                     |
|---------------------|-------------------------------------------------------------|
| `mysql-credentials` | Utilisateur et mot de passe de l'application, mot de passe root |
| `backend-secrets`   | Clé JWT, e-mail et mot de passe de l'administrateur         |
| `swagger-htpasswd`  | Comptes autorisés à consulter Swagger                       |
| `ghcr-pull`         | Jeton de lecture des images                                 |

Chaque secret chiffré n'est valable que dans son namespace : ceux du staging ne servent pas
en production, et inversement.

### 3. Choisir la version

Dans `k8s/butterfly/staging/kustomization.yaml`, remplacer les deux `newTag` par les
étiquettes `sha-...` des images à déployer. Elles sont visibles sur GitHub, dans la page
Packages de chaque dépôt.

### 4. Activer

Commiter les secrets chiffrés, la version et le fichier `k8s/apps/butterfly-staging.yaml`,
puis pousser sur `main`. Argo CD crée le namespace et déploie l'ensemble.

### 5. Vérifier

Sur le serveur :

```bash
kubectl -n butterfly-staging get pods           # tous Running et prêts (1/1)
kubectl -n butterfly-staging get sealedsecrets  # SYNCED à True
kubectl -n butterfly-staging get certificate    # READY à True, en une à deux minutes
```

Depuis le poste :

```bash
curl -sI http://staging.butterfly.cheridanh.fr   # redirection permanente vers https://
curl -sI https://staging.butterfly.cheridanh.fr  # 200 et strict-transport-security
```

Le premier démarrage est le plus long : MySQL initialise la base, puis le backend applique
toutes les migrations Flyway. Compter quelques minutes.

## Exploitation

### Déployer une nouvelle version

**Staging : automatique.** Après chaque image publiée depuis `main`, le job `deploy-staging` de
la CI du backend ou du frontend inscrit la nouvelle étiquette dans
`staging/kustomization.yaml` et pousse le changement sur `main`. Argo CD déploie ensuite dans
les trois minutes. Les commits produits s'intitulent `chore(staging): deploy <dépôt> <étiquette>`
et renvoient au commit source.

Ces commits arrivent sur `main` sans passer par le poste : faire `git pull` avant de modifier
le dépôt, sinon la poussée suivante est refusée.

Le job écrit dans ce dépôt avec une clé de déploiement SSH par dépôt source (Settings, Deploy
keys, droit d'écriture coché). La clé privée correspondante est le secret Actions
`DEPLOY_REPO_SSH_KEY` du backend ou du frontend. Pour révoquer l'accès d'un dépôt, supprimer sa
clé ici.

**Production : par pull request.** Sur un tag de version (`v3.5.0`), le job `prepare-prod` de la
CI pousse dans ce dépôt une branche `prod/<dépôt>-<version>` qui inscrit la version dans
`prod/kustomization.yaml`. Le résumé de l'exécution sur GitHub donne le lien vers la pull
request. La fusionner déploie la version.

Avant de fusionner :

- si le backend et le frontend changent tous les deux et que l'un exige la nouvelle version de
  l'autre, fusionner d'abord celui dont l'autre dépend ;
- si la version contient une migration Flyway, lancer d'abord une sauvegarde à la demande : une
  migration ne s'annule pas en revenant à l'image précédente.

**Retour arrière en production comme en staging :** remettre l'étiquette précédente dans le
`kustomization.yaml` de l'environnement, commiter et pousser. Argo CD remplace les pods. Le backend s'arrête
avant que le nouveau ne démarre (stratégie `Recreate`) : l'API est indisponible pendant environ une minute.

### Modifier un réglage du backend

`base/backend.env` liste tous les réglages du backend, rangés par thème. Une ligne commentée
(`#LEARNING_QUIZ_PASS_THRESHOLD=0.7`) montre la valeur par défaut du code sans l'imposer. Une
ligne `# secret NOM` signale une valeur fournie par un SealedSecret.

- Pour tous les environnements, décommenter la ligne dans `base/backend.env`.
- Pour un seul, copier la ligne sans le `#` dans le `backend.env` de cet environnement.

Commiter et pousser puis synchroniser la production dans Argo CD. Le nom du ConfigMap change
avec son contenu : le backend redémarre de lui-même avec la nouvelle valeur.

Pour voir les valeurs reçues par un environnement :

```bash
kubectl kustomize k8s/butterfly/prod | grep -A80 'name: backend-config'
```

Après l'ajout d'une variable dans le backend, `scripts/check-backend-env.sh` signale qu'elle
manque au catalogue. Il signale aussi un nom inconnu dans un `backend.env`, par exemple une
faute de frappe qui laisserait la valeur par défaut sans rien dire :

```bash
scripts/check-backend-env.sh ../butterfly
```

La CI lance la même vérification à chaque pull request.

### Modifier un secret

```bash
k8s/butterfly/seal-secrets.sh staging backend-secrets
```

puis commiter et pousser. Le contrôleur met à jour le Secret, mais les pods gardent les
anciennes valeurs, lues à leur démarrage. Les redémarrer, sur le serveur :

```bash
kubectl -n butterfly-staging rollout restart deployment backend
```

Exception : MySQL ne lit `mysql-credentials` qu'à l'initialisation d'une base vierge. Pour
changer un mot de passe existant, le modifier d'abord dans MySQL (`ALTER USER`), puis
dans le secret.

### Consulter les e-mails du staging (Mailpit)

L'interface n'est pas exposée. Elle s'ouvre par un tunnel SSH, comme Argo CD :

```bash
ssh -t -L 8025:127.0.0.1:8025 <utilisateur>@<serveur> \
  kubectl --kubeconfig .kube/config port-forward -n butterfly-staging svc/mailpit 8025:8025
```

puis http://localhost:8025.

### Démonstration en ligne

L'environnement `demo` sert à montrer Butterfly puis se remet à zéro. Il diffère de la
production sur trois points : pas de sauvegarde, une réservation mémoire plus basse pour le
backend et des comptes créés à la main. Les e-mails passent par Brevo comme en production :
une personne invitée reçoit son lien d'activation.

**Mise en service** comme pour un autre environnement (section précédente) :

1. Enregistrement DNS `A` de `demo.butterfly.cheridanh.fr` vers le serveur.
2. Secrets : `k8s/butterfly/seal-secrets.sh demo`. Les secrets de sauvegarde ne sont pas
   demandés. Le compte administrateur saisi ici est celui de la démo : le ranger à part.
3. Version : les deux `newTag` de `demo/kustomization.yaml` suivent ceux de la production.
   À chaque nouvelle version, les mettre à jour dans la même pull request.
4. Commiter les secrets chiffrés et `k8s/apps/butterfly-demo.yaml` puis pousser sur `main`.

**Préparer une démonstration.** Charger les contenus depuis le poste par l'API publique.
Créer d'abord `demo/.env.demo` ignoré par Git à partir de l'exemple puis y saisir le
compte administrateur de la démo :

```bash
cp demo/.env.demo.example demo/.env.demo
```

```bash
node --env-file=demo/.env.demo demo/seed.mjs
```

`DEMO_SKIP_ACCOUNTS=true` ne charge que les blocs. Se connecter ensuite en administrateur pour
créer les comptes des personnes invitées puis leur assigner les blocs depuis l'écran
« Membres » de chaque bloc.

**Remettre à zéro** sur le serveur depuis une copie de ce dépôt :

```bash
scripts/reset-demo-k8s.sh
```

Le script vide la base, les fichiers téléversés et le cache puis redémarre le backend : Flyway
recrée le schéma et l'administrateur de la démo est recréé. Tous les comptes créés pendant la
démonstration cessent de fonctionner. Le namespace `butterfly-demo` est écrit en dur dans le
script qui ne peut donc pas toucher au staging ni à la production. Relancer ensuite le
chargement des contenus depuis le poste.

### Étendre la lecture seule

Le composant `components/read-only-root` est activé en staging. Avant de l'activer ailleurs,
vérifier sur le staging après sa synchronisation :

- que tous les pods sont `Running` : `kubectl -n butterfly-staging get pods` ;
- qu'une connexion, un dépôt de fichier et l'envoi d'un e-mail fonctionnent ;
- que la sauvegarde passe : lancer un Job à la demande (voir « Sauvegardes »).

Un dossier oublié se voit dans les journaux du conteneur (`Read-only file system`). Ajoutez
alors un volume `emptyDir` pour ce dossier dans `components/read-only-root/kustomization.yaml`.

Puis ajoutez au `kustomization.yaml` de `demo/` et enfin de `prod/` :

```yaml
components:
  - ../components/read-only-root
```

Une fois la production à jour, retirez la ligne `KSV-0014` de `.trivyignore` : Trivy vérifiera
de nouveau la lecture seule partout. Cette exception expire le 31 janvier 2027. Passé cette
date, la CI échoue tant que la ligne n'est pas retirée.

### Vérifier les manifestes en local

La CI génère les manifestes de chaque environnement puis les valide. Pour lancer la même
vérification avant une pull request (kustomize et kubeconform installés) :

```bash
mkdir -p rendered
for env in staging demo prod; do kustomize build "k8s/butterfly/$env" > "rendered/$env.yaml"; done
kubeconform -strict -summary -kubernetes-version 1.36.0 -schema-location default \
  -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' \
  rendered/*.yaml k8s/infrastructure k8s/apps
scripts/check-rendered-manifests.py k8s/apps/project-butterfly.yaml rendered/*.yaml
```

Le dossier `rendered/` est ignoré par Git.

### Journaux

```bash
kubectl -n butterfly-staging logs deployment/backend -f
kubectl -n butterfly-staging logs deployment/backend --previous   # avant le dernier redémarrage
```

### Données

Les volumes (base de données, fichiers téléversés) sont des dossiers du serveur, créés par
le provisionneur `local-path` de k3s. Ils survivent aux redémarrages et aux mises à jour,
mais pas à la perte du serveur : d'où la sauvegarde ci-dessous.

## Sauvegardes

Chaque nuit à 3 h 30, le CronJob `backup` exporte la base MySQL et copie les fichiers
téléversés vers un stockage objet S3, hors du serveur, avec restic.

- **Chiffrées** sur le serveur, avant l'envoi : le stockage ne voit que des données
  illisibles. Sans le mot de passe du dépôt restic, personne ne peut les relire, pas même
  leur propriétaire.
- **Dédupliquées** : seul ce qui a changé depuis la veille est envoyé.
- **Rétention** : 7 sauvegardes quotidiennes, 4 hebdomadaires et 6 mensuelles. Les plus
  anciennes sont supprimées automatiquement.

Chaque environnement a son propre dépôt restic, dans un dossier du bucket
(`.../butterfly-backups/staging`, `.../butterfly-backups/prod`).

Avec la clé Sealed Secrets (gestionnaire de mots de passe) et ce dépôt Git, ces sauvegardes
suffisent à reconstruire un serveur perdu.

### Mise en service

1. Chez le fournisseur S3, créer un bucket privé (par exemple `butterfly-backups`) dans une
   région européenne, puis une clé d'accès limitée à ce seul bucket.
2. Chiffrer les accès : `k8s/butterfly/seal-secrets.sh staging backup-credentials`.
3. Ajouter `secrets/backup-credentials.sealed.yaml` à la liste `resources` du
   `kustomization.yaml` de l'environnement, puis commiter et pousser.

Le premier passage crée le dépôt restic, chiffré avec le mot de passe saisi.

### Lancer une sauvegarde à la demande

Sur le serveur, par exemple avant une opération risquée ou pour tester :

```bash
kubectl -n butterfly-staging create job --from=cronjob/backup backup-manuel-$(date +%s)
kubectl -n butterfly-staging get jobs                     # COMPLETE à 1/1 quand c'est fini
kubectl -n butterfly-staging logs job/<nom> -c dump       # export de la base
kubectl -n butterfly-staging logs job/<nom> -c restic     # envoi et rétention
```

### Restaurer

Une sauvegarde n'est fiable qu'une fois sa restauration essayée. À tester sur le staging
avant la mise en production, puis de temps en temps.

Sur le serveur, avec restic (`sudo apt install restic`). Les accès se saisissent sans écho,
pour ne pas les laisser dans l'historique du shell :

```bash
read -r -p 'Dépôt : ' RESTIC_REPOSITORY
read -r -s -p 'Mot de passe du dépôt : ' RESTIC_PASSWORD; echo
read -r -p 'Région : ' AWS_DEFAULT_REGION
read -r -s -p 'Identifiant de clé : ' AWS_ACCESS_KEY_ID; echo
read -r -s -p 'Clé secrète : ' AWS_SECRET_ACCESS_KEY; echo
export RESTIC_REPOSITORY RESTIC_PASSWORD AWS_DEFAULT_REGION AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY

restic snapshots                                    # sauvegardes disponibles
restic restore latest --target ~/restauration       # ou un identifiant à la place de latest
```

Le dossier `~/restauration` contient alors `backup/butterfly.sql` et `app/uploads/`.

Base de données : le dump recrée chaque table, en remplaçant son contenu actuel.

```bash
kubectl -n butterfly-staging exec -i mysql-0 -- \
  sh -c 'mysql -u root -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"' \
  < ~/restauration/backup/butterfly.sql
```

Fichiers téléversés :

```bash
tar -C ~/restauration/app/uploads -c . \
  | kubectl -n butterfly-staging exec -i deployment/backend -- tar -x --no-overwrite-dir -C /app/uploads
```

`--no-overwrite-dir` laisse intacts les dossiers déjà présents. Sans cette option, tar tente de
rétablir les droits et la date du dossier racine du volume qui appartient à root et échoue
(`Cannot utime: Operation not permitted`).

Puis vider le cache Redis : il garde des données lues avant la restauration, que le backend
continuerait sinon de servir. Redémarrer le backend ne suffit pas, le cache est dans Redis et
non dans le backend.

```bash
kubectl -n butterfly-staging exec deployment/redis -- redis-cli FLUSHALL
```

Les sessions ouvertes après la sauvegarde ne sont plus reconnues : se reconnecter.

Enfin, supprimer la copie locale et les accès chargés dans la session :

```bash
rm -rf ~/restauration
unset RESTIC_REPOSITORY RESTIC_PASSWORD AWS_DEFAULT_REGION AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
```

Les fichiers téléversés après la sauvegarde restent sur le volume : la restauration ajoute et
remplace des fichiers, elle n'en supprime aucun. Sans lien dans la base restaurée, ils ne
sont plus affichés.

Le mot de passe root de MySQL n'est pas à saisir : `sh -c` le lit dans les variables du
conteneur, où Kubernetes l'a placé depuis le secret `mysql-credentials`.

## Supervision

La surveillance tourne hors du serveur : un outil installé dessus tomberait avec lui et ne
pourrait pas prévenir de sa propre panne. Deux services externes s'en chargent et envoient les
alertes par e-mail.

| Quoi | Service | Comment |
|---|---|---|
| Le site répond | UptimeRobot | Appel de l'API toutes les 5 minutes |
| Les sauvegardes réussissent | Healthchecks.io | Signal envoyé par le CronJob `backup` |
| Le serveur va bien | Healthchecks.io | Signal envoyé par `server/healthcheck.sh` |

Le certificat n'a pas de contrôle propre : cert-manager le renouvelle et un certificat expiré
ferait aussitôt échouer le contrôle du site.

### Disponibilité du site (UptimeRobot)

Un moniteur HTTP(S) par environnement, intervalle de 5 minutes, sur :

```text
https://butterfly.cheridanh.fr/api/v1/auth/registration
```

Cette adresse publique traverse toute la chaîne : Traefik, nginx, backend, puis MySQL, que
l'état de l'inscription oblige à lire. La page d'accueil, servie par nginx seul, répondrait
encore avec le backend ou la base en panne. L'adresse n'est pas soumise à la limitation de débit.

### Sauvegardes (Healthchecks.io)

Un contrôle par environnement, de type Cron :

- planning `30 3 * * *`, fuseau `Europe/Paris`, comme le CronJob ;
- délai de grâce d'une heure.

Le CronJob signale son début, puis sa réussite ou son échec. Sans signal de réussite dans le
délai, Healthchecks.io envoie une alerte : il détecte un échec, mais aussi une sauvegarde qui ne
s'est pas lancée. Healthchecks.io affiche aussi la durée de chaque sauvegarde.

L'adresse de signalement du contrôle se chiffre comme les autres secrets, puis s'ajoute à la
liste `resources` du `kustomization.yaml` de l'environnement
(`secrets/backup-heartbeat.sealed.yaml`) :

```bash
k8s/butterfly/seal-secrets.sh prod backup-heartbeat
```

Ce secret est facultatif : sans lui, la sauvegarde tourne normalement sans rien signaler.

### Serveur (Healthchecks.io)

`server/healthcheck.sh` vérifie chaque jour que k3s tourne, qu'aucun redémarrage n'est en attente
et qu'aucun disque n'est rempli à plus de 85 %. Il signale la réussite ou l'échec avec la liste
des problèmes. L'installation est décrite en tête du script.

Contrôle de type Cron : planning `17 9 * * *`, fuseau `Europe/Paris` (celui du serveur, réglé par
`harden.sh`), délai de grâce d'une heure. Une alerte arrive aussi si le serveur est éteint ou injoignable
puisque le signal cesse.

Une alerte « redémarrage en attente » se traite par `sudo reboot` à un moment calme : le site est
coupé quelques minutes.
