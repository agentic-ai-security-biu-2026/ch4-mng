# One small Red Hat UBI image for every service. Python standard library only,
# no pip installs. Runs as a non-root user in group 0, so it also fits OpenShift.
FROM registry.access.redhat.com/ubi9/python-312-minimal:latest
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY services/ services/
USER 1001
