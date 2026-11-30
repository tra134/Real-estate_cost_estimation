# Airflow with the two runtime dependencies of the `dn` CLI. The project code itself is NOT
# copied in: compose bind-mounts src/, dags/ and data/, so editing code needs no rebuild.
# Airflow itself is not a project dependency (pyproject.toml); it lives only in this image.
FROM apache/airflow:3.0.6-python3.12

RUN pip install --no-cache-dir "httpx>=0.27" "protego>=0.3"

USER root
# `dn` = the console script from pyproject.toml, without installing the package.
RUN printf '#!/bin/sh\nexec python -m dnprice.cli "$@"\n' > /usr/local/bin/dn \
    && chmod 755 /usr/local/bin/dn
USER airflow

ENV PYTHONPATH=/opt/dnprice/src
