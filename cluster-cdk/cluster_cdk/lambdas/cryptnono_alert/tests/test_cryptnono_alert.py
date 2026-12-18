import base64
import gzip
import json
from unittest.mock import MagicMock, mock_open, patch
import pytest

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
    """Set required Lambda environment variables and module globals for all tests."""
    monkeypatch.setenv("K8S_NAMESPACE", "jupyter")
    monkeypatch.setenv(
        "ALERT_SNS_TOPIC_ARN",
        "arn:aws:sns:us-west-2:123456789012:cryptnono-alert-sns-test-cluster",
    )
    # Patch module-level constant evaluated at import time
    monkeypatch.setattr(cryptnono_alert, "CLUSTER_NAME", "test-cluster")


@pytest.fixture
def mock_aws_k8s():
    """Patch subprocess, file I/O, Kubernetes client, and SNS."""
    with (
        patch("cryptnono_alert.subprocess.run") as mock_subprocess,
        patch("builtins.open", mock_open(read_data="command: aws")) as mock_file,
        patch("cryptnono_alert.k8s_config.load_kube_config") as mock_load_kube,
        patch("cryptnono_alert.k8s_client.CoreV1Api") as mock_core_v1,
        patch("cryptnono_alert.sns") as mock_sns,
    ):
        # Prevent 'Could not generate KUBECONF file' exception
        mock_subprocess.return_value.returncode = 0
        mock_subprocess.return_value.stdout = ""

        yield {
            "subprocess": mock_subprocess,
            "open": mock_file,
            "load_kube": mock_load_kube,
            "core_v1": mock_core_v1,
            "sns": mock_sns,
        }


def test_lambda_handler_publishes_alert_with_user_pod(mock_aws_k8s):
    user_pod = MagicMock()
    user_pod.metadata.name = "jupyter-alice"

    cryptnono_pod = MagicMock()
    cryptnono_pod.metadata.name = "cryptnono-ds-xyz"

    mock_pod_list = MagicMock()
    mock_pod_list.items = [user_pod, cryptnono_pod]
    mock_aws_k8s[
        "core_v1"
    ].return_value.list_namespaced_pod.return_value = mock_pod_list

    event = make_awslogs_event(
        [
            {
                "resource": {
                    "attributes": {
                        "k8s.container.name": "execwhacker",
                        "k8s.namespace.name": "cryptnono",
                        "k8s.pod.name": "cryptnono-l8plw",
                        "k8s.container.restart_count": "0",
                        "k8s.pod.uid": "e0564745-2934-4210-bf0f-a11fb8279fc1",
                        "k8s.node.name": ("ip-10-0-28-205.us-west-2.compute.internal"),
                    }
                },
                "body": json.dumps(
                    {
                        "pid": 25562,
                        "cmdline": "/bin/bash -c 'echo thisisabannedstring'",
                        "matched": "thisisabannedstring",
                        "source": "execwhacker.bpf",
                        "action": "killed",
                        "event": "Killed process",
                        "level": "info",
                        "timestamp": "2026-12-18T07:32:02.317392Z",
                    }
                ),
            }
        ]
    )

    cryptnono_alert.lambda_handler(event, None)

    mock_aws_k8s["subprocess"].assert_called_once()
    # Matches KUBECONFIG default in cryptnono_alert.py
    mock_aws_k8s["load_kube"].assert_called_once_with(config_file="/tmp/eks.conf")
    mock_aws_k8s["core_v1"].return_value.list_namespaced_pod.assert_called_once_with(
        namespace="jupyter",
        field_selector=("spec.nodeName=ip-10-0-28-205.us-west-2.compute.internal"),
    )

    mock_aws_k8s["sns"].publish.assert_called_once()
    call_kwargs = mock_aws_k8s["sns"].publish.call_args.kwargs
    assert (
        call_kwargs["TopicArn"]
        == "arn:aws:sns:us-west-2:123456789012:cryptnono-alert-sns-test-cluster"
    )
    assert call_kwargs["Subject"] == "[test-cluster] Cryptnono Kill Event Detected"
    assert "User Pod: jupyter-alice" in call_kwargs["Message"]
    assert "Node: ip-10-0-28-205.us-west-2.compute.internal" in call_kwargs["Message"]
    assert "Matched Rule: thisisabannedstring" in call_kwargs["Message"]
    assert "Command: /bin/bash -c 'echo thisisabannedstring'" in call_kwargs["Message"]


def test_lambda_handler_no_user_pod_found(mock_aws_k8s):
    mock_pod_list = MagicMock()
    mock_pod_list.items = []
    mock_aws_k8s[
        "core_v1"
    ].return_value.list_namespaced_pod.return_value = mock_pod_list

    event = make_awslogs_event(
        [
            {
                "resource": {
                    "attributes": {
                        "k8s.container.name": "execwhacker",
                        "k8s.node.name": ("ip-10-0-1-99.us-west-2.compute.internal"),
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

    mock_aws_k8s["sns"].publish.assert_called_once()
    assert (
        "User Pod: none found"
        in mock_aws_k8s["sns"].publish.call_args.kwargs["Message"]
    )


def test_lambda_handler_empty_log_events_does_not_publish(mock_aws_k8s):
    event = make_awslogs_event([])

    cryptnono_alert.lambda_handler(event, None)

    mock_aws_k8s["sns"].publish.assert_not_called()
