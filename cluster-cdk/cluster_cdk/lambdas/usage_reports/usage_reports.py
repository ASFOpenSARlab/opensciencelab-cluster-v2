import logging
import os
import sys

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

logging.basicConfig(
    stream=sys.stdout,
)
logger = logging.getLogger()
logger.setLevel(logging.DEBUG if LOG_LEVEL.lower() == "debug" else logging.INFO)


def run_main() -> None:
    """
    Main function to run the usage reports.
    """
    logger.info("Running usage reports...")


def lambda_handler(_event, _context):
    try:
        run_main()
    except Exception:
        logger.exception("Uncaught Exception:")

    return {"statusCode": 200, "body": "Usage reports successful!"}


if __name__ == "__main__":
    lambda_handler("event", "context")
