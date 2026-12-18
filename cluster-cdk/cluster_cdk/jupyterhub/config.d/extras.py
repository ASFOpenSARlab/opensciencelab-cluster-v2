# The variable "c" is a global variable representing the Config instance.
# This code will be appended to the end of the jupyterhub config.
# Linters like Flake8 often fail to recognize "magic" variables like "c".
# Therefore we apply "noqa: F821"

import os

# Custom Templates
c.JupyterHub.template_paths = ["/usr/local/share/jupyterhub/templates/custom/"]  # noqa: F821

# Give prometheus scraper access to the /hub/metrics endpoint
prometheus_token = os.getenv("PROMETHEUS_SCRAPER_TOKEN")

if prometheus_token:
    # Ensure lists exist if not initialized earlier
    if not isinstance(c.JupyterHub.services, list):  # noqa: F821
        c.JupyterHub.services = []  # noqa: F821
    if not isinstance(c.JupyterHub.load_roles, list):  # noqa: F821
        c.JupyterHub.load_roles = []  # noqa: F821

    c.JupyterHub.services.append(  # noqa: F821
        {
            "name": "jh-prometheus-scraper",
            "api_token": prometheus_token,
        }
    )

    c.JupyterHub.load_roles.append(  # noqa: F821
        {
            "name": "jh-prometheus-scraper",
            "scopes": ["read:metrics"],
            "services": ["jh-prometheus-scraper"],
        }
    )
