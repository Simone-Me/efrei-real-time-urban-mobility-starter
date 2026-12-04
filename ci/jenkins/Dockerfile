FROM jenkins/jenkins:lts-jdk21
USER root
# docker-cli : uniquement le client "docker" (Debian 13). Le démon est celui de l'hôte,
# partagé via /var/run/docker.sock (voir ci/docker-compose.yml).
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv python3-pip docker-cli git curl \
 && rm -rf /var/lib/apt/lists/*
USER jenkins
