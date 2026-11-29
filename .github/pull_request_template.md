<!--
  Titre de la PR au format Conventional Commits en anglais :
  feat(demo): ..., fix(k8s): ..., chore(config): ..., chore(release): ...
  Les PR de mise en production préparées par la CI gardent leur propre description.
-->

## Objectif

<!-- Le besoin ou le problème en une ou deux phrases. -->

## Changements

<!-- Ce qui change et sur quels environnements : Compose, staging, prod, démo. -->

-

## Vérifications

- [ ] `scripts/check-backend-env.sh` passe (catalogues des réglages complets)
- [ ] `docker compose config` sans erreur si `docker-compose.yml` change
- [ ] `kubectl kustomize` sans erreur sur chaque overlay modifié
- [ ] Aucun secret en clair : uniquement des `SealedSecret`
- [ ] Redémarrage de MySQL ou de Redis prévu : moment du déploiement choisi
- [ ] README et CHANGELOG à jour

## Points d'attention

<!-- Ordre de déploiement, action manuelle sur le VPS, retour arrière possible. -->
