"""What outlives the cluster: the public address and the HTTPS certificate for getrumi.me.

A stack of its own, so the cluster (deploy_k8s) can be destroyed and made again while getrumi.me's
DNS records, which point here, stay right.
"""

import pulumi
import pulumi_gcp as gcp

DOMAIN = "getrumi.me"
labels = {"app": "rumi"}

# The Gateway's address: k8s/gke/gateway.yaml asks for it by name. Global, because the
# gke-l7-global-external-managed load balancer is. getrumi.me's A record points to it.
address = gcp.compute.GlobalAddress(
    "rumi-gateway-ip",
    name="rumi-gateway-ip",
    description="The GKE Gateway's address (getrumi.me)",
    labels=labels,
)

# The certificate, managed by Google, which issues and renews it. Google checks that we own the domain
# through a CNAME record under getrumi.me (DNS authorization), so the certificate can be ready before
# the domain points here.
authorization = gcp.certificatemanager.DnsAuthorization(
    "rumi-dns-authorization",
    name="rumi-getrumi-me",
    domain=DOMAIN,
    labels=labels,
)
certificate = gcp.certificatemanager.Certificate(
    "rumi-certificate",
    name="rumi-getrumi-me",
    managed=gcp.certificatemanager.CertificateManagedArgs(
        domains=[DOMAIN], dns_authorizations=[authorization.id]
    ),
    labels=labels,
)
# The map the Gateway names (its networking.gke.io/certmap annotation): getrumi.me -> the certificate
certificate_map = gcp.certificatemanager.CertificateMap(
    "rumi-certmap", name="rumi-certmap", labels=labels
)
gcp.certificatemanager.CertificateMapEntry(
    "rumi-certmap-getrumi-me",
    name="rumi-getrumi-me",
    map=certificate_map.name,
    hostname=DOMAIN,
    certificates=[certificate.id],
    labels=labels,
)

# The two records to add where getrumi.me's DNS is managed (Namecheap): the address, and the CNAME
# that proves we own the domain.
dns_records = pulumi.Output.all(address.address, authorization.dns_resource_records).apply(
    lambda args: (
        [f"{DOMAIN}. A {args[0]}"]
        + [f"{record['name']} {record['type']} {record['data']}" for record in args[1]]
    )
)
pulumi.export("gateway_ip", address.address)
pulumi.export("dns_records", dns_records)
