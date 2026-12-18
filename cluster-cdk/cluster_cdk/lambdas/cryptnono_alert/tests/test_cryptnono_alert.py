import base64
import gzip
import json
import pathlib
import sys
from unittest.mock import MagicMock, patch
import pytest

# Add parent directory (cluster_cdk/lambdas/cryptnono_alert) to sys.path
# sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import cryptnono_alert


def make_awslogs_event(log_messages: list[dict]) -> dict:
    """Helper to build a Base64-encoded, Gzip-compressed CloudWatch Logs event."""
    payload = {
        "messageType": "DATA_MESSAGE",
        "owner": "123456789012",
        "logGroup": "/aws/eks/test-lab/pods",
        "logStream": "cryptnono",
        "logEvents": [
            {
                "id": str(i),
                "timestamp": 1766019360000 + i,
                "message": json.dumps(msg),
            }
            for i, msg in enumerate(log_messages)
        ],
    }
    compressed = gzip.compress(json.dumps(payload).encode("utf-8"))
    encoded = base64.b64encode(compressed).decode("utf-8")
    return {"awslogs": {"data": encoded}}


@pytest.fixture(autouse=True)
def lambda_env(monkeypatch):
    """Set required Lambda environment variables for all tests."""
    monkeypatch.setenv("CLUSTER_NAME", "test-cluster")
    monkeypatch.setenv("K8S_NAMESPACE", "jupyter")
    monkeypatch.setenv(
        "ALERT_SNS_TOPIC_ARN",
        "arn:aws:sns:us-west-2:123456789012:cryptnono-alert-sns-test-cluster",
    )


@patch("cryptnono_alert.sns")
@patch("cryptnono_alert.client.CoreV1Api")
@patch("cryptnono_alert.config.load_kube_config")
@patch("cryptnono_alert.subprocess.run")
def test_lambda_handler_publishes_alert_with_user_pod(
    mock_subprocess, mock_load_kube, mock_core_v1, mock_sns
):
    user_pod = MagicMock()
    user_pod.metadata.name = "jupyter-alice"

    cryptnono_pod = MagicMock()
    cryptnono_pod.metadata.name = "cryptnono-ds-xyz"

    mock_pod_list = MagicMock()
    mock_pod_list.items = [user_pod, cryptnono_pod]
    mock_core_v1.return_value.list_namespaced_pod.return_value = mock_pod_list

    event = make_awslogs_event(
        [
            {
                "resource": {
                    "attributes": {
                        "k8s.container.name": "execwhacker",
                        "k8s.node.name": "ip-10-0-1-23.us-west-2.compute.internal",
                    }
                },
                "body": json.dumps(
                    {
                        "action": "killed",
                        "matched": "thisisabannedstring",
                        "cmdline": "sh -c 'sleep 1 && echo thisisabannedstring'",
                        "timestamp": "2026-12-17T16:56:00Z",
                    }
                ),
            }
        ]
    )

    cryptnono_alert.lambda_handler(event, None)

    mock_subprocess.assert_called_once()
    mock_load_kube.assert_called_once_with(config_file="/tmp/kubeconfig")
    mock_core_v1.return_value.list_namespaced_pod.assert_called_once_with(
        namespace="jupyter",
        field_selector="spec.nodeName=ip-10-0-1-23.us-west-2.compute.internal",
    )

    mock_sns.publish.assert_called_once()
    call_kwargs = mock_sns.publish.call_args.kwargs
    assert (
        call_kwargs["TopicArn"]
        == "arn:aws:sns:us-west-2:123456789012:cryptnono-alert-sns-test-cluster"
    )
    assert call_kwargs["Subject"] == "[test-cluster] Cryptnono Kill Event Detected"
    assert "User Pod: jupyter-alice" in call_kwargs["Message"]
    assert "Node: ip-10-0-1-23.us-west-2.compute.internal" in call_kwargs["Message"]
    assert "Matched Rule: thisisabannedstring" in call_kwargs["Message"]
    assert (
        "Command: sh -c 'sleep 1 && echo thisisabannedstring'" in call_kwargs["Message"]
    )


@patch("cryptnono_alert.sns")
@patch("cryptnono_alert.client.CoreV1Api")
@patch("cryptnono_alert.config.load_kube_config")
@patch("cryptnono_alert.subprocess.run")
def test_lambda_handler_no_user_pod_found(
    mock_subprocess, mock_load_kube, mock_core_v1, mock_sns
):
    mock_pod_list = MagicMock()
    mock_pod_list.items = []
    mock_core_v1.return_value.list_namespaced_pod.return_value = mock_pod_list

    event = make_awslogs_event(
        [
            {
                "resource": {
                    "attributes": {
                        "k8s.container.name": "execwhacker",
                        "k8s.node.name": "ip-10-0-1-99.us-west-2.compute.internal",
                    }
                },
                "body": json.dumps(
                    {
                        "action": "killed",
                        "matched": "xmrig",
                        "cmdline": "./xmrig",
                        "timestamp": "2026-12-17T17:00:00Z",
                    }
                ),
            }
        ]
    )

    cryptnono_alert.lambda_handler(event, None)

    mock_sns.publish.assert_called_once()
    assert "User Pod: none found" in mock_sns.publish.call_args.kwargs["Message"]


@patch("cryptnono_alert.sns")
def test_lambda_handler_empty_log_events_does_not_publish(mock_sns):
    event = make_awslogs_event([])

    cryptnono_alert.lambda_handler(event, None)

    mock_sns.publish.assert_not_called()
