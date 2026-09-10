# docs/dev/06-odoo-pipeline.md's "one base image" -- built on top of the
# official Odoo image (already a correct, maintained Odoo + Python +
# wkhtmltopdf combination for this release line) rather than compiling
# Odoo from source ourselves.
#
# Pinned to the 17.0 release line, not "latest" -- for a fully
# reproducible pin to one exact digest, run:
#   docker pull odoo:17.0 && docker inspect odoo:17.0 --format '{{index .RepoDigests 0}}'
# and replace the FROM line below with that digest.
FROM odoo:17.0

USER root

# curl: the dashboard's health checks (deployment_engine/coolify_engine.py
# sets health_check_path=/web/health) need it to be present in the image --
# the stock odoo image doesn't ship it, which 128ed the first real Odoo
# deploy tested against this image ("Healthcheck logs: wget: not found").
# python3-yaml: entrypoint.sh reads the customer repo's runcify.yaml.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl python3-yaml \
    && rm -rf /var/lib/apt/lists/*

COPY entrypoint.sh /runcify-entrypoint.sh
RUN chmod +x /runcify-entrypoint.sh

USER odoo

ENTRYPOINT ["/runcify-entrypoint.sh"]
