import json
import logging
import os
import pathlib
import sys
from copy import deepcopy
from datetime import datetime, timedelta

import boto3
import jinja2
import requests
from opensarlab_backend.auth import encryptedjwt

SSO_SECRET = None
SSO_SECRET_ARN = os.getenv("SSO_SECRET_ARN")
LAB_SHORT_NAME = os.getenv("LAB_SHORT_NAME", "UNKNOWN")
CLUSTER_NAME = os.getenv("CLUSTER_NAME", LAB_SHORT_NAME)
PORTAL_DOMAIN = os.getenv("PORTAL_DOMAINS", "").split(",")[0].strip()
SNS_ALERT_TOPIC_ARN = os.getenv("ALERT_SNS_TOPIC_ARN")

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
logging.basicConfig(
    stream=sys.stdout,
)
logger = logging.getLogger()
logger.setLevel(logging.DEBUG if LOG_LEVEL.lower() == "debug" else logging.INFO)

file_directory = pathlib.Path(__file__).parent
JINJA_LOADER = jinja2.Environment(
    loader=jinja2.FileSystemLoader(f"{file_directory}"),
    autoescape=jinja2.select_autoescape(),
    undefined=jinja2.StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
)

billing_client = boto3.client("ce")

CADENCE = os.getenv("CADENCE", "").upper()

TIME_FORMAT = "%Y-%m-%d"

"""
USER_MAPPING is a { str: list[str] } dictionary that associates users with
"billing entities", like: { ENTITY: USERS }

Ex.:
    { "admin": ["admin1", "admin2"], "billing_group_1": ["billing_user_1"] }
"""
USER_MAPPING = json.loads(str(os.getenv("USER_MAPPING", {})))
USAGE_REPORT_CC_EMAILS = (os.getenv("USAGE_REPORT_CC_EMAILS", "")).split(",")


def send_email_to_portal(email_payload):
    """Proxy an email through portal endpoint"""
    encrypted_data = encryptedjwt.encrypt(email_payload, sso_token=SSO_SECRET)
    portal_email_url = f"https://{PORTAL_DOMAIN}/portal/hub/user/email"

    # Send Request
    response = requests.post(url=portal_email_url, data=encrypted_data, timeout=15)
    logger.info(
        f"Sent '{email_payload['subject']}' to '{email_payload['to']}' via "
        f"'{portal_email_url}' with return status of {response.status_code}"
    )

    # Raise an exception on failure
    response.raise_for_status()


def set_sso_secret():
    """Grab the SSO secret for sending emails. Die if this fails. No Exception Handling"""
    global SSO_SECRET
    ssm_client = boto3.client("secretsmanager")
    SSO_SECRET = ssm_client.get_secret_value(SecretId=SSO_SECRET_ARN)["SecretString"]


def get_cluster_cost_data(start_date: datetime, end_date: datetime) -> dict:
    """
    :param start_date: Inclusive start date for cost search
    :type start_date: datetime

    :param end_date: Exclusive start date for cost search
    :type end_date: datetime

    :return: dictionary mapping clusters to incurred costs
    :rtype: dict
    """
    cluster_costs = billing_client.get_cost_and_usage(
        TimePeriod={
            "Start": start_date.strftime(TIME_FORMAT),
            "End": end_date.strftime(TIME_FORMAT),
        },
        Granularity="MONTHLY",
        Filter={
            "Tags": {
                "Key": "osl-billing",
                "Values": [f"{CLUSTER_NAME}"],
                "MatchOptions": [
                    "EQUALS",
                ],
            },
        },
        Metrics=[
            "BilledCost",
        ],
        GroupBy=[
            {"Type": "DIMENSION", "Key": "USAGE_TYPE"},
        ],
    )

    total = 0
    costs = {}
    for n in cluster_costs["ResultsByTime"][0]["Groups"]:
        amount = float(n["Metrics"]["BilledCost"]["Amount"])
        total = total + float(amount)
        costs[n["Keys"][0]] = {
            "cost": float(n["Metrics"]["BilledCost"]["Amount"]),
            "unit": n["Metrics"]["BilledCost"]["Unit"],
        }

    # set `units` only if all units match the first unit in the list
    first_unit = next(iter(costs.items()))[1]["unit"]
    units = first_unit if all([n["unit"] == first_unit for n in costs.values()]) else ""

    costs["Cluster Total"] = {"cost": round(total, 2), "unit": units}

    return {CLUSTER_NAME: costs}


def get_user_cost_data(start_date: datetime, end_date: datetime) -> dict:
    """
    :param start_date: Inclusive start date for cost search
    :type start_date: datetime

    :param end_date: Exclusive start date for cost search
    :type end_date: datetime

    :return: dictionary mapping users to incurred costs
    :rtype: dict
    """

    billing_tags = billing_client.get_cost_and_usage(
        TimePeriod={
            "Start": start_date.strftime(TIME_FORMAT),
            "End": end_date.strftime(TIME_FORMAT),
        },
        Granularity="MONTHLY",
        Metrics=[
            "BilledCost",
        ],
        GroupBy=[
            {"Type": "TAG", "Key": "osl-billing"},
        ],
    )

    users = [
        n["Keys"][0].split("/")[-1]
        for n in billing_tags["ResultsByTime"][0]["Groups"]
        if f"{CLUSTER_NAME}/" in n["Keys"][0]
    ]

    users_costs = {}

    for user in users:
        user_costs = billing_client.get_cost_and_usage(
            TimePeriod={
                "Start": start_date.strftime(TIME_FORMAT),
                "End": end_date.strftime(TIME_FORMAT),
            },
            Granularity="MONTHLY",
            Filter={
                "Tags": {
                    "Key": "osl-billing",
                    "Values": [f"{CLUSTER_NAME}/{user}"],
                    "MatchOptions": [
                        "EQUALS",
                    ],
                },
            },
            Metrics=[
                "BilledCost",
            ],
            GroupBy=[
                {"Type": "DIMENSION", "Key": "USAGE_TYPE"},
            ],
        )

        total = 0
        costs = {}

        for n in user_costs["ResultsByTime"][0]["Groups"]:
            amount = float(n["Metrics"]["BilledCost"]["Amount"])
            total = total + float(amount)
            costs[n["Keys"][0]] = {
                "cost": float(n["Metrics"]["BilledCost"]["Amount"]),
                "unit": n["Metrics"]["BilledCost"]["Unit"],
            }

        first_unit = next(iter(costs.items()))[1]["unit"]
        units = (
            first_unit if all([n["unit"] == first_unit for n in costs.values()]) else ""
        )

        costs["User Total"] = {"cost": round(total, 2), "unit": units}

        users_costs[user] = costs

    logger.info(f"Users Costs: {json.dumps(users_costs)}")
    return users_costs


def send_email(
    email_template_params,
    email_template,
    recipient_username: str,
    timespan: str,
    cc_users: list[str] = [],
    cc_emails: list[str] = [],
) -> bool | None:
    email_payload = {
        "to": {"username": recipient_username},
        "from": {"username": "osl-admin"},
        "cc": {
            "username": cc_users,
        },
        "subject": f"OpenScienceLab Costs and Usage Report {timespan}",
        "html_body": email_template.render(email_template_params),
    }

    if len(cc_emails) > 0:
        email_payload["cc"]["email"] = cc_emails

    try:
        send_email_to_portal(email_payload)
        return True
    except requests.exceptions.RequestException:
        logger.exception("There was a problem sending error email, using SNS")

        exception_message = (
            "Could not send cost data email via Portal:\n\n"
            f"{json.dumps(email_template_params, default=str, indent=2)}"
        )
        if SNS_ALERT_TOPIC_ARN:
            sns_client = boto3.client("sns")
            sns_client.publish(
                TopicArn=SNS_ALERT_TOPIC_ARN,
                Message=exception_message,
                Subject=f"Exception alert from {CLUSTER_NAME}",
            )


def format_cost_data(cost_data) -> dict[str, dict[str, dict[str, str]]]:
    """
    :param cost_data: output from a boto3 'ce' `get_cost_and_usage()` call,
    transformed by `transform_cost_data()`
    :type cost_data: dict

    :return: dictionary mapping: users -> cost names -> cost amounts and cost units
    :rtype: dict[str, dict[str, dict[str, str]]]
    """
    cost_data_dupe = deepcopy(cost_data)

    # Transform all costs to strings with two decimal places, like J.KK or XX.YY
    for billing_entity_name, user_data in cost_data_dupe.items():
        if (
            "total" in billing_entity_name.lower()
            or billing_entity_name == "infra_cost"
        ):
            continue
        for _, metric_data in user_data.items():
            metric_data["cost"] = f"{metric_data['cost']:.2f}"

    if "infra_cost" in cost_data_dupe.keys():
        cost_data_dupe["infra_cost"]["cost"] = (
            f"{cost_data_dupe['infra_cost']['cost']:.2f}"
        )

    cost_data_dupe["total"]["cost"] = f"{cost_data_dupe['total']['cost']:.2f}"

    return cost_data_dupe


def transform_cost_data(
    cost_data, infra_cost, billing_entity
) -> dict[str, dict[str, dict[str, str | float]]]:
    """
    :param cost_data: output from a boto3 'ce' `get_cost_and_usage()` call
    :type cost_data: dict

    :param infra_cost: output from a boto3 'ce' `get_cost_and_usage()` call
    :type infra_cost: dict

    :param billing_entity: the name of the billing entity, must be a key in USER_MAPPING
    :type billing_entity: str

    :return: dictionary mapping: users -> cost names -> cost amounts and cost units
    :rtype: dict[str, dict[str, dict[str, str | float]]]
    """
    # remove costs for users who aren't associated with a billing entity
    billing_entity_costs = {
        username: user_costs
        for username, user_costs in cost_data.items()
        if username in USER_MAPPING[billing_entity]
    }

    # Compute a total cost for each user under the billing entity,
    # and round each cost to two digits
    # TODO Fix units
    billing_entity_costs["total"] = {"cost": 0.0, "unit": "USD"}
    for billing_entity_name, costs in billing_entity_costs.items():
        if billing_entity_name == "total":
            continue
        for metric, metric_data in costs.items():
            if "total" in metric.lower():
                continue
            billing_entity_costs["total"]["cost"] = (
                billing_entity_costs["total"]["cost"] + metric_data["cost"]
            )
            if not metric_data["unit"] == billing_entity_costs["total"]["unit"]:
                billing_entity_costs["total"]["unit"] = ""
            metric_data["cost"] = round(metric_data["cost"], 2)

    # Don't show metrics if they're free (cost == 0)
    # Filter all costs down to only users in USER_MAPPING (not "total" or "infra_cost"
    # since they don't match the access pattern)
    billing_entity_costs_filtered = {
        username: {
            metric: metric_data
            for metric, metric_data in user_costs.items()
            if metric_data.get("cost", 0) >= 0.01
        }
        for username, user_costs in billing_entity_costs.items()
        if any([True for n in USER_MAPPING.values() if username in n])
    }

    # Add infrastructure costs to non-admin entities
    if billing_entity != "admin":
        billing_entity_costs["total"]["cost"] = (
            billing_entity_costs["total"]["cost"] + infra_cost["cost"]
        )

        billing_entity_costs_filtered["infra_cost"] = deepcopy(infra_cost)

    billing_entity_costs["total"]["cost"] = round(
        billing_entity_costs["total"]["cost"], 2
    )

    billing_entity_costs_filtered["total"] = billing_entity_costs["total"]

    return billing_entity_costs_filtered


def main():
    set_sso_secret()

    current_date = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if not CADENCE:
        raise ValueError("CADENCE is not set")
    elif CADENCE.strip() == "WEEKLY":
        # Check the previous week offset by one day since logs take a day to be available
        # Searches from start_date (inclusive) till end_date (exclusive)
        start_date = current_date - timedelta(days=8)
        end_date = current_date - timedelta(days=1)
        timespan = "week"
        # Make a string matching Dec 1-7, 2026 | Mar 29-Apr 4, 2026 | Dec 28, 2026-Jan 3, 2027
        # Turn exlusive end_date to appear inclusive on the emails
        if start_date.strftime("%Y") == end_date.strftime("%Y"):
            if start_date.strftime("%b") == end_date.strftime("%b"):
                # Same month timespan
                time_str = f"{start_date.strftime("%b %-d")}-{(end_date - timedelta(days=1)).strftime("%-d, %Y")}"
            else:
                # Same year timespan
                time_str = f"{start_date.strftime("%b %-d")}-{(end_date - timedelta(days=1)).strftime("%b %-d")}, {start_date.strftime("%Y")}"
        else:
            # Absolute timespan
            time_str = f"{start_date.strftime("%b %-d, %Y")}-{(end_date - timedelta(days=1)).strftime("%b %-d, %Y")}"
    elif CADENCE.strip() == "MONTHLY":
        # Run this sometime after the first day of the month to include the last day of last month
        start_date = current_date.replace(month=current_date.month - 1, day=1)
        end_date = current_date.replace(day=1)
        timespan = "month"
        time_str = start_date.strftime("%B %Y")
    else:
        raise ValueError("CADENCE must be one of ['WEEKLY', 'MONTHLY']")

    cost_data = get_user_cost_data(
        start_date=start_date,
        end_date=end_date,
    )
    cluster_cost_data = get_cluster_cost_data(
        start_date=start_date,
        end_date=end_date,
    )

    email_template = JINJA_LOADER.get_template("usage_report_email.j2")

    if "admin" in USER_MAPPING:
        USER_MAPPING["admin"].append(CLUSTER_NAME)
        cost_data = cost_data | cluster_cost_data

    num_billing_entities = len(USER_MAPPING.keys())
    if "admin" in USER_MAPPING.keys() and len(USER_MAPPING.keys()) > 1:
        num_billing_entities = num_billing_entities - 1

    infra_cost = {
        "cost": float(cluster_cost_data[CLUSTER_NAME]["Cluster Total"]["cost"])
        / num_billing_entities,
        "unit": cluster_cost_data[CLUSTER_NAME]["Cluster Total"]["unit"],
    }

    for billing_entity in USER_MAPPING.keys():
        transformed_cost_data = transform_cost_data(
            cost_data, infra_cost, billing_entity
        )

        formatted_cost_data = format_cost_data(transformed_cost_data)

        # identify users who incurred charges in the last billing cycle
        active_users = {
            cost_entity: [
                user
                for user in USER_MAPPING[cost_entity]
                if user in transformed_cost_data
            ]
            for cost_entity in USER_MAPPING
        }

        email_template_params = {
            "costs": formatted_cost_data,
            "user_mapping": active_users,
            "billing_group_name": billing_entity,
            "cluster_name": CLUSTER_NAME,
            "timespan": timespan,
            "time_str": time_str,
        }

        cc_users = ["osl-admin"]
        recipient = "osl-admin"
        if len(USER_MAPPING[billing_entity]) == 1:
            recipient = USER_MAPPING[billing_entity][0]
        if len(USER_MAPPING[billing_entity]) > 1:
            recipient = USER_MAPPING[billing_entity][0]
            cc_users = cc_users + USER_MAPPING[billing_entity][1:]

        send_email(
            email_template_params,
            email_template,
            recipient,
            timespan=time_str,
            cc_users=cc_users,
            cc_emails=USAGE_REPORT_CC_EMAILS,
        )


def lambda_handler(event, _context):
    try:
        if event.get("cadence"):
            global CADENCE 
            CADENCE = event.get("cadence")
        main()
    except Exception:
        logger.exception("Uncaught Exception:")

    return {"statusCode": 200, "body": "Usage reports successful!"}


if __name__ == "__main__":
    lambda_handler("event", "context")
