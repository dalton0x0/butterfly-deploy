#!/usr/bin/env python3
"""Contrôles des manifestes générés que kubeconform ne fait pas.

kubeconform vérifie la forme de chaque ressource. Ce script vérifie leur cohérence :

  1. chaque conteneur (et conteneur d'initialisation) a une image. Un patch Kustomize
     posé sous la mauvaise clé crée un conteneur sans image que le schéma laisse passer
     mais que Kubernetes refuse ;
  2. chaque type de ressource est autorisé par le projet Argo CD de Butterfly. Un type
     oublié dans la liste bloquerait la synchronisation en production comme ailleurs.

Usage : scripts/check-rendered-manifests.py <projet.yaml> <manifeste.yaml>...
"""
import sys

import yaml


def pod_spec(resource):
    """Spécification du pod d'une ressource qui en porte un, sinon None."""
    kind = resource.get("kind")
    spec = resource.get("spec") or {}
    if kind in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job"):
        return spec.get("template", {}).get("spec")
    if kind == "CronJob":
        return spec.get("jobTemplate", {}).get("spec", {}).get("template", {}).get("spec")
    if kind == "Pod":
        return spec
    return None


def allowed_kinds(project_file):
    with open(project_file, encoding="utf-8") as handle:
        project = yaml.safe_load(handle)
    return {(rule["group"], rule["kind"]) for rule in project["spec"]["namespaceResourceWhitelist"]}


def main(project_file, manifest_files):
    allowed = allowed_kinds(project_file)
    errors = []
    for manifest in manifest_files:
        with open(manifest, encoding="utf-8") as handle:
            for resource in yaml.safe_load_all(handle):
                if not resource:
                    continue
                name = f"{manifest} : {resource['kind']}/{resource['metadata']['name']}"
                api_version = resource["apiVersion"]
                group = api_version.split("/")[0] if "/" in api_version else ""
                if (group, resource["kind"]) not in allowed:
                    errors.append(f"{name} : type {group or 'core'}/{resource['kind']} absent du projet Argo CD")
                spec = pod_spec(resource) or {}
                for key in ("initContainers", "containers"):
                    for container in spec.get(key) or []:
                        if not container.get("image"):
                            errors.append(f"{name} : conteneur {container.get('name')} sans image ({key})")
    for error in errors:
        print(f"::error::{error}")
    if errors:
        sys.exit(1)
    print(f"{len(manifest_files)} fichier(s) vérifié(s) : images et types de ressources conformes.")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:])
