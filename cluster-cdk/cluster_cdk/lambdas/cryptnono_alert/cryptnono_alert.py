import base64
import gzip
import json
import os
import subprocess

import boto3
from kubernetes import client, config

sns = boto3.client("sns")


def get_user_pod_on_node(cluster_name: str, namespace: str, node_name: str) -> str:
    if not node_name or node_name == "unknown":
        return "unknown"

    # Update kubeconfig using the AWS CLI layer
    subprocess.run(
        [
            "aws",
            "eks",
            "update-kubeconfig",
            "--name",
            cluster_name,
            "--kubeconfig",
            "/tmp/kubeconfig",
        ],
        check=True,
    )
    config.load_kube_config(config_file="/tmp/kubeconfig")
    v1 = client.CoreV1Api()

    pods = v1.list_namespaced_pod(
        namespace=namespace,
        field_selector=f"spec.nodeName={node_name}",
    )
    user_pods = [
        p.metadata.name for p in pods.items if p.metadata.name.startswith("jupyter-")
    ]
    return ", ".join(user_pods) if user_pods else "none found"


def lambda_handler(event, context):
    payload = gzip.decompress(base64.b64decode(event["awslogs"]["data"]))
    log_data = json.loads(payload)

    cluster_name = os.environ["CLUSTER_NAME"]
    namespace = os.environ["K8S_NAMESPACE"]
    alerts = []

    for log_event in log_data.get("logEvents", []):
        msg = json.loads(log_event["message"])
        body = json.loads(msg.get("body", "{}"))
        node = (
            msg.get("resource", {})
            .get("attributes", {})
            .get("k8s.node.name", "unknown")
        )
        user_pod = get_user_pod_on_node(cluster_name, namespace, node)

        alerts.append(
            f"User Pod: {user_pod}\n"
            f"Node: {node}\n"
            f"Matched Rule: {body.get('matched')}\n"
            f"Command: {body.get('cmdline')}\n"
            f"Time: {body.get('timestamp')}"
        )

    if alerts:
        sns.publish(
            TopicArn=os.environ["ALERT_SNS_TOPIC_ARN"],
            Subject=f"[{cluster_name}] Cryptnono Kill Event Detected",
            Message="\n---\n".join(alerts),
        )
