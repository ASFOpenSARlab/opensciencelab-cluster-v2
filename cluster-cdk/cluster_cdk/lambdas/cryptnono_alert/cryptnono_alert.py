import base64
import gzip
import json
import logging
import os
import subprocess
import sys

import boto3
from kubernetes import client as k8s_client, config as k8s_config

sns = boto3.client("sns")

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
logging.basicConfig(
    stream=sys.stdout,
)
logger = logging.getLogger()
logger.setLevel(logging.DEBUG if LOG_LEVEL.lower() == "debug" else logging.INFO)

LAB_SHORT_NAME = os.getenv("LAB_SHORT_NAME", "UNKNOWN")
CLUSTER_NAME = os.getenv("CLUSTER_NAME", LAB_SHORT_NAME)
AWS_CLI_PATH = os.getenv("AWS_CLI_PATH", "/opt/awscli/aws")
KUBECONFIG = os.getenv("KUBECONFIG", "/tmp/eks.conf")


def get_eks_api():
    """use awscli to generate a KUBECONFIG for the cluster"""
    # Hacky way to set up kubectl
    result = subprocess.run(
        [
            AWS_CLI_PATH,
            "eks",
            "update-kubeconfig",
            "--name",
            CLUSTER_NAME,
            "--kubeconfig",
            KUBECONFIG,
            "--alias",
            "eks",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        raise Exception(f"Could not generate KUBECONF file: {result.stdout}")

    # Uhhggg.. Stupid hack because you can't change the aws path in kubeconfig file
    # https://stackoverflow.com/a/71222634/21674565
    with open(KUBECONFIG, "r") as file:
        content = file.read()
    content = content.replace("command: aws", f"command: {AWS_CLI_PATH}")
    with open(KUBECONFIG, "w") as file:
        file.write(content)

    # Read kubeconfig file
    k8s_config.load_kube_config(config_file=KUBECONFIG)
    return k8s_client.CoreV1Api()


def get_user_pod_on_node(namespace: str, node_name: str) -> str:
    if not node_name or node_name == "unknown":
        return "unknown"

    v1 = get_eks_api()

    pods = v1.list_namespaced_pod(
        namespace=namespace,
        field_selector=f"spec.nodeName={node_name}",
    )
    user_pods = [
        p.metadata.name for p in pods.items if p.metadata.name.startswith("jupyter-")
    ]
    return ", ".join(user_pods) if user_pods else "none found"


def lambda_handler(event, context):

    logger.info("Starting cryptnono alert Lambda...")

    logger.info(f"{event=}")

    if "awslogs" not in event:
        logger.info("Not an AWS Logs event, exiting...")
        return
    payload = gzip.decompress(base64.b64decode(event["awslogs"]["data"]))
    log_data = json.loads(payload)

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

        query_pod = (
            msg.get("resource", {})
            .get("attributes", {})
            .get("k8s.container.name", "unknown")
        )
        if query_pod != "execwhacker":
            logger.info(
                f"Unexpected query container name: {query_pod}. Probably false alarm in user pod. Skipping..."
            )
            return

        user_pod = get_user_pod_on_node(namespace, node)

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
            Subject=f"[{CLUSTER_NAME}] Cryptnono Kill Event Detected",
            Message="\n---\n".join(alerts),
        )
