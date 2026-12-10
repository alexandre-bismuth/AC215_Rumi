"""The GKE cluster and its network. Only the cluster: what runs on it is k8s/ (scripts/deploy-gke.sh).

- A network whose nodes have no public address; Cloud NAT lets them reach out (Cloud SQL, Gemini,
  GitHub, Notion, Slack), and nothing on the internet can reach them.
- A Standard zonal cluster: one control plane (GKE's free tier covers one zonal cluster's fee) and a
  fixed number of nodes, so the bill is known in advance. Pods scale (the HPA, or by hand); nodes don't.
- Workload Identity, so pods act as Google service accounts without key files; the Gateway API, for
  the load balancer; the Secret Manager add-on, so pods mount secrets straight from Secret Manager.
"""

import pulumi
import pulumi_gcp as gcp

project = pulumi.Config("gcp").require("project")
region = pulumi.Config("gcp").require("region")
config = pulumi.Config("cluster")
zone = config.require("zone")
nodes = config.require_int("nodes")
machine = config.require("machine")
# A service account with only what nodes need (logs, metrics, pulling our images), instead of the
# Compute Engine default account, which can edit most of the project.
node_account = config.require("nodeServiceAccount")
labels = {"app": "rumi"}

network = gcp.compute.Network(
    "rumi-vpc", name="rumi-vpc", auto_create_subnetworks=False, routing_mode="REGIONAL"
)
subnet = gcp.compute.Subnetwork(
    "rumi-subnet",
    name="rumi-subnet",
    region=region,
    network=network.id,
    ip_cidr_range="10.0.0.0/20",  # the nodes; GKE adds its own ranges for pods and Services
    private_ip_google_access=True,  # Google's APIs without going through the NAT
)
router = gcp.compute.Router("rumi-router", name="rumi-router", region=region, network=network.id)
gcp.compute.RouterNat(
    "rumi-nat",
    name="rumi-nat",
    router=router.name,
    region=region,
    nat_ip_allocate_option="AUTO_ONLY",
    source_subnetwork_ip_ranges_to_nat="ALL_SUBNETWORKS_ALL_IP_RANGES",
    log_config=gcp.compute.RouterNatLogConfigArgs(enable=True, filter="ERRORS_ONLY"),
)

cluster = gcp.container.Cluster(
    "rumi",
    name="rumi",
    location=zone,
    network=network.id,
    subnetwork=subnet.id,
    networking_mode="VPC_NATIVE",
    ip_allocation_policy=gcp.container.ClusterIpAllocationPolicyArgs(),  # GKE picks the ranges
    remove_default_node_pool=True,  # the pool below instead, with our settings
    initial_node_count=1,
    deletion_protection=False,  # so scripts/destroy-gke.sh can take it down after the course
    release_channel=gcp.container.ClusterReleaseChannelArgs(channel="REGULAR"),
    private_cluster_config=gcp.container.ClusterPrivateClusterConfigArgs(
        enable_private_nodes=True,  # nodes have private addresses only
        enable_private_endpoint=False,  # the control plane stays reachable (with a Google login)
        master_ipv4_cidr_block="172.16.0.0/28",
    ),
    workload_identity_config=gcp.container.ClusterWorkloadIdentityConfigArgs(
        workload_pool=f"{project}.svc.id.goog"
    ),
    gateway_api_config=gcp.container.ClusterGatewayApiConfigArgs(channel="CHANNEL_STANDARD"),
    secret_manager_config=gcp.container.ClusterSecretManagerConfigArgs(enabled=True),
    resource_labels=labels,
)

node_pool = gcp.container.NodePool(
    "rumi-nodes",
    name="rumi-nodes",
    cluster=cluster.name,
    location=zone,
    node_count=nodes,
    node_config=gcp.container.NodePoolNodeConfigArgs(
        machine_type=machine,
        service_account=node_account,
        oauth_scopes=["https://www.googleapis.com/auth/cloud-platform"],  # IAM decides, not scopes
        disk_size_gb=30,
        disk_type="pd-balanced",
        image_type="COS_CONTAINERD",
        workload_metadata_config=gcp.container.NodePoolNodeConfigWorkloadMetadataConfigArgs(
            mode="GKE_METADATA"  # Workload Identity on these nodes
        ),
        labels=labels,
    ),
    management=gcp.container.NodePoolManagementArgs(auto_repair=True, auto_upgrade=True),
)

pulumi.export("cluster", cluster.name)
pulumi.export("zone", cluster.location)
pulumi.export("nodes", node_pool.node_count)
pulumi.export(
    "get_credentials",
    pulumi.Output.concat(
        "gcloud container clusters get-credentials ",
        cluster.name,
        f" --zone {zone} --project {project}",
    ),
)
