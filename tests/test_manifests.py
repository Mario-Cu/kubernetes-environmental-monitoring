"""Mistakes in the manifests that Kubernetes would accept without a word."""

import json
from pathlib import Path
from typing import Any

import yaml

K8S = Path(__file__).parent.parent / "k8s"


def documents() -> list[dict[str, Any]]:
    files = [f for f in K8S.rglob("*.yaml") if f.name != "kustomization.yaml"]
    return [d for f in files for d in yaml.safe_load_all(f.read_text()) if d and "kind" in d]


def workloads() -> list[dict[str, Any]]:
    return [d for d in documents() if d["kind"] in ("Deployment", "StatefulSet")]


def test_every_manifest_is_applied() -> None:
    listed = set(yaml.safe_load((K8S / "kustomization.yaml").read_text())["resources"])
    found = set()
    for file in K8S.rglob("*.yaml"):
        text = yaml.safe_load_all(file.read_text())
        if file.name != "kustomization.yaml" and any(d and "kind" in d for d in text):
            found.add(str(file.relative_to(K8S)))
    assert found == listed


def test_versions_are_fixed() -> None:
    for workload in workloads():
        for container in workload["spec"]["template"]["spec"]["containers"]:
            tag = container["image"].rpartition(":")[2]
            assert tag not in ("", "latest", container["image"])


def test_no_pod_runs_as_root_or_without_limits() -> None:
    for workload in workloads():
        pod = workload["spec"]["template"]["spec"]
        assert pod["securityContext"]["runAsNonRoot"] is True
        assert pod["automountServiceAccountToken"] is False
        for container in pod["containers"]:
            assert container["securityContext"]["allowPrivilegeEscalation"] is False
            assert container["securityContext"]["capabilities"] == {"drop": ["ALL"]}
            assert "memory" in container["resources"]["limits"]


def test_services_point_at_pods_and_stay_inside_the_cluster() -> None:
    apps = {w["spec"]["template"]["metadata"]["labels"]["app"] for w in workloads()}
    services = [d for d in documents() if d["kind"] == "Service"]
    assert {s["spec"]["selector"]["app"] for s in services} <= apps
    assert all(s["spec"].get("type", "ClusterIP") == "ClusterIP" for s in services)


def test_the_dashboard_uses_the_data_source_that_is_provisioned() -> None:
    source = yaml.safe_load((K8S / "grafana/datasource.yaml").read_text())["datasources"][0]["uid"]
    dashboard = json.loads((K8S / "grafana/dashboards/environment.json").read_text())

    def uids(node: Any) -> list[str]:
        if isinstance(node, dict):
            own = [node["datasource"]["uid"]] if "datasource" in node else []
            return own + [u for value in node.values() for u in uids(value)]
        return [u for value in node for u in uids(value)] if isinstance(node, list) else []

    assert set(uids(dashboard)) == {source}
