"""The two Pulumi programs, run against Pulumi's mocks: nothing is created and no login is needed.
Each test checks what a program asks Google for, and that the names the cluster's manifests and
scripts use (k8s/gke, scripts/deploy-gke.sh) are the ones the programs create."""

import re
import runpy
from pathlib import Path

import pulumi
import pytest
import yaml

DEPLOYMENT = Path(__file__).resolve().parent.parent


class Recorder(pulumi.runtime.Mocks):
    """Answers every resource with its own inputs, plus the outputs Google would add."""

    def __init__(self):
        self.resources = {}

    def new_resource(self, args):
        self.resources[args.name] = (args.typ, args.inputs)
        outputs = dict(args.inputs)
        if args.typ == "gcp:compute/globalAddress:GlobalAddress":
            outputs["address"] = "203.0.113.7"
        if args.typ == "gcp:certificatemanager/dnsAuthorization:DnsAuthorization":
            outputs["dnsResourceRecords"] = [
                {"name": "_acme-challenge.getrumi.me.", "type": "CNAME", "data": "x.goog."}
            ]
        return [f"{args.name}-id", outputs]

    def call(self, args):
        return {}


def run(program: str) -> tuple[dict, dict]:
    """Runs a program with its stack's settings (Pulumi.prod.yaml): (its resources, its globals)."""
    config = yaml.safe_load((DEPLOYMENT / program / "Pulumi.prod.yaml").read_text())["config"]
    pulumi.runtime.set_all_config({key: str(value) for key, value in config.items()})
    mocks = Recorder()
    pulumi.runtime.set_mocks(mocks, project=program, stack="prod", preview=False)
    names = {}

    @pulumi.runtime.test
    def program_run():
        names.update(runpy.run_path(str(DEPLOYMENT / program / "__main__.py")))

    program_run()
    return mocks.resources, names


def resolve(output: pulumi.Output):
    """The value of a program's output, once the mocks have answered."""
    seen = []

    @pulumi.runtime.test
    def wait():
        return output.apply(seen.append)

    wait()
    return seen[0]


def by_type(resources: dict, typ: str) -> list[dict]:
    return [inputs for kind, inputs in resources.values() if kind == typ]


def gke_manifests() -> list[dict]:
    files = (DEPLOYMENT / "k8s" / "gke").glob("*.yaml")
    return [doc for file in files for doc in yaml.safe_load_all(file.read_text()) if doc]


def script_setting(name: str) -> str:
    """A setting at the top of scripts/deploy-gke.sh, e.g. zone=us-east4-a."""
    script = (DEPLOYMENT / "scripts" / "deploy-gke.sh").read_text()
    return re.search(rf"^{name}=(\S+)", script, re.MULTILINE).group(1)


def test_base_makes_the_address_and_certificate_the_gateway_names():
    resources, _ = run("deploy_base")
    gateway = next(doc for doc in gke_manifests() if doc["kind"] == "Gateway")

    (address,) = by_type(resources, "gcp:compute/globalAddress:GlobalAddress")
    assert address["name"] == gateway["spec"]["addresses"][0]["value"]
    (certificate_map,) = by_type(resources, "gcp:certificatemanager/certificateMap:CertificateMap")
    assert (
        certificate_map["name"] == gateway["metadata"]["annotations"]["networking.gke.io/certmap"]
    )

    domain = script_setting("domain")
    (entry,) = by_type(resources, "gcp:certificatemanager/certificateMapEntry:CertificateMapEntry")
    assert entry["hostname"] == domain
    (certificate,) = by_type(resources, "gcp:certificatemanager/certificate:Certificate")
    assert certificate["managed"]["domains"] == [domain]
    assert len(certificate["managed"]["dnsAuthorizations"]) == 1  # issued once DNS proves ownership

    routes = [doc for doc in gke_manifests() if doc["kind"] == "HTTPRoute"]
    assert [domain] in [route["spec"].get("hostnames") for route in routes]


def test_base_lists_both_dns_records():
    _, names = run("deploy_base")
    assert resolve(names["dns_records"]) == [
        "getrumi.me. A 203.0.113.7",
        "_acme-challenge.getrumi.me. CNAME x.goog.",
    ]


@pytest.fixture(scope="module")
def k8s():
    resources, _ = run("deploy_k8s")
    return resources


def test_cluster_is_where_the_deploy_script_looks(k8s):
    (cluster,) = by_type(k8s, "gcp:container/cluster:Cluster")
    assert cluster["name"] == script_setting("cluster")
    assert cluster["location"] == script_setting("zone")  # zonal: GKE's free tier covers one


def test_cluster_has_what_the_manifests_need(k8s):
    (cluster,) = by_type(k8s, "gcp:container/cluster:Cluster")
    # The api's ServiceAccount acts as rumi-api through this pool (k8s/gke/api.yaml)
    assert cluster["workloadIdentityConfig"]["workloadPool"] == "rumi-ac215.svc.id.goog"
    assert cluster["gatewayApiConfig"]["channel"] == "CHANNEL_STANDARD"  # gateway.yaml
    assert cluster["secretManagerConfig"]["enabled"] is True  # the SecretProviderClass
    assert cluster["privateClusterConfig"]["enablePrivateNodes"] is True
    assert cluster["removeDefaultNodePool"] is True


def test_nodes_run_as_their_own_account_with_workload_identity(k8s):
    (pool,) = by_type(k8s, "gcp:container/nodePool:NodePool")
    assert pool["nodeCount"] == 2
    node = pool["nodeConfig"]
    assert node["serviceAccount"] == "rumi-gke-nodes@rumi-ac215.iam.gserviceaccount.com"
    assert node["machineType"] == "e2-standard-2"
    assert node["workloadMetadataConfig"]["mode"] == "GKE_METADATA"


def test_private_nodes_get_out_through_nat(k8s):
    (subnet,) = by_type(k8s, "gcp:compute/subnetwork:Subnetwork")
    assert subnet["region"] == "us-east4"
    (nat,) = by_type(k8s, "gcp:compute/routerNat:RouterNat")
    assert nat["sourceSubnetworkIpRangesToNat"] == "ALL_SUBNETWORKS_ALL_IP_RANGES"
