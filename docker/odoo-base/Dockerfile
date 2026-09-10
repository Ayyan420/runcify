# docs/dev/06-odoo-pipeline.md's "one base image" -- built on top of the
# official Odoo image (already a correct, maintained Odoo + Python +
# wkhtmltopdf combination for this release line) rather than compiling
# Odoo from source ourselves.
#
# ODOO_VERSION is a real build arg, not a fixed pin -- environments/
# odoo_tasks.py passes settings.ODOO_BASE_IMAGE_TEMPLATE.format(version=
# project.stack_version) as the image *tag* it asks Coolify to run, e.g.
# runcify/odoo-base:18.0 for a project whose stack_version is "18". That
# tag has to actually exist (built once per version with e.g. `docker
# build --build-arg ODOO_VERSION=18.0 -t runcify/odoo-base:18.0 .`) before
# a project on that version can deploy -- registering "20" in
# StackConfig.versions alone does not build the image for you. For a
# fully reproducible pin to one exact digest instead of a moving tag, run:
#   docker pull odoo:${ODOO_VERSION} && docker inspect odoo:${ODOO_VERSION} --format '{{index .RepoDigests 0}}'
# and replace the FROM line below with that digest.
ARG ODOO_VERSION=17.0
FROM odoo:${ODOO_VERSION}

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
