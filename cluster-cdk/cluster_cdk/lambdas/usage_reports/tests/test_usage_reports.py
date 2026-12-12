import pytest
from unittest.mock import Mock, patch
import importlib
import json

from datetime import datetime

USER_MAPPING_MOCK_DATA = {
    "admin": ["superuser"],
    "johnsproject": ["johnuser"],
}

GET_COST_DATA_MOCK_DATA = {
    'superuser': {
        'USW2-EC2': {'cost': 0.7971830784, 'unit': 'USD'},
        'USW2-EBS-STORAGE': {'cost': 31.7062581715, 'unit': 'USD'},
        'USW2-SOMETHING-FREE': {'cost': 0.0, 'unit': 'USD'},
        'USW2-SOMETHING-ALMOST-FREE': {'cost': 2.4881e-06, 'unit': 'USD'},
        'User Total': {'cost': 33.25, 'unit': 'USD'}
    },
    'johnuser': {
        'USW2-EC2': {'cost': 0.04900000784, 'unit': 'USD'},
        'USW2-EBS-STORAGE': {'cost': 0.0005299383, 'unit': 'USD'},
        'USW2-SOMETHING-FREE': {'cost': 0.0, 'unit': 'USD'},
        'USW2-SOMETHING-ALMOST-FREE': {'cost': 1.3969e-06, 'unit': 'USD'},
        'User Total': {'cost': 0.049531343, 'unit': 'USD'},
    }
}

class TestUsageReport:
    # def setup_env(self, monkeypatch):
    #     monkeypatch.setenv("LAB_SHORT_NAME", "MOCKLAB")

    def test_send_email_to_portal(self, monkeypatch):
        import usage_reports
        monkeypatch.setenv("LAB_SHORT_NAME", "MOCKLAB")
        importlib.reload(usage_reports)

        email_payload = {
                "to": {"username": "test-user"},
                "from": {"username": "osl-admin"},
                "cc": {
                    "username": "osl-admin",
                    "email": ["overseer@mail.com"],
                },
                "subject": "OpenScienceLab Costs and Usage Report",
                "html_body": "Hi",
            }

        with (
            patch("usage_reports.requests.post") as mock_post,
            patch("usage_reports.encryptedjwt") as _,
        ):
            usage_reports.send_email_to_portal(email_payload)

        mock_post.assert_called_once()


    # def test_get_cost_data():


    def test_monthly_cadence(self, monkeypatch) -> None:
        import usage_reports
        monkeypatch.setenv("CADENCE", "MONTHLY")
        monkeypatch.setenv("LAB_SHORT_NAME", "MOCKLAB")
        importlib.reload(usage_reports)

        fixed = datetime(2026, 12, 7)

        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed
        monkeypatch.setattr("usage_reports.datetime", FrozenDateTime)

        with (
            patch("usage_reports.get_cost_data") as mock_cost_data,
            patch("usage_reports.set_sso_secret") as _,
            patch("usage_reports.send_email_to_portal") as _,
        ):
            usage_reports.main()

        mock_cost_data.assert_called_once_with(start_date=datetime(2026, 11, 1), end_date=datetime(2026,12,1))

    def test_weekly_cadence(self, monkeypatch) -> None:
        import usage_reports
        monkeypatch.setenv("CADENCE", "WEEKLY")
        monkeypatch.setenv("LAB_SHORT_NAME", "MOCKLAB")
        importlib.reload(usage_reports)

        fixed = datetime(2026, 12, 15)

        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed
        monkeypatch.setattr("usage_reports.datetime", FrozenDateTime)

        with (
            patch("usage_reports.get_cost_data") as mock_cost_data,
            patch("usage_reports.set_sso_secret") as _,
            patch("usage_reports.send_email_to_portal") as _,
        ):
            usage_reports.main()

        mock_cost_data.assert_called_once_with(start_date=datetime(2026, 12, 7), end_date=datetime(2026,12,14))

    def test_email_send_request(self, monkeypatch) -> None:
        import usage_reports
        monkeypatch.setenv("CADENCE", "WEEKLY")
        monkeypatch.setenv("USER_MAPPING", json.dumps(USER_MAPPING_MOCK_DATA))
        monkeypatch.setenv("LAB_SHORT_NAME", "MOCKLAB")
        importlib.reload(usage_reports)

        with (
            patch("usage_reports.get_cost_data") as mock_cost_data,
            patch("usage_reports.set_sso_secret") as _,
            patch("usage_reports.send_email") as mock_send_email,
            patch("usage_reports.send_email_to_portal") as _,
        ):
            mock_cost_data.return_value = GET_COST_DATA_MOCK_DATA
            usage_reports.main()

        assert mock_send_email.call_args_list[0].args[0]["user_costs"] == {
            'superuser': {
                'USW2-EC2': {'cost': 0.8, 'unit': 'USD'},
                'USW2-EBS-STORAGE': {'cost': 31.71, 'unit': 'USD'},
                'User Total': {'cost': 33.25, 'unit': 'USD'},
            },
            'total': {'cost': 32.5, 'unit': 'USD'}
        }
        assert mock_send_email.call_args_list[0].args[0]["billing_group_name"] == "admin"
        assert mock_send_email.call_args_list[0].args[0]["cluster_name"] == "MOCKLAB"

        assert mock_send_email.call_args_list[1].args[0]["user_costs"] == {
            'johnuser': {
                'USW2-EC2': {'cost': 0.05, 'unit': 'USD'},
                'User Total': {'cost': 0.049531343, 'unit': 'USD'}
            },
            'total': {'cost': 0.05, 'unit': 'USD'}
        }
        assert mock_send_email.call_args_list[1].args[0]["billing_group_name"] == "johnsproject"
        assert mock_send_email.call_args_list[1].args[0]["cluster_name"] == "MOCKLAB"
