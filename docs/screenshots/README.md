# Captures d'écran (preuves de fonctionnement)

| Fichier | Ce qu'il montre |
|---|---|
| `01-jenkins-pipeline.png` | Jenkins → *Stages* : toutes les étapes en vert, build déclenché par « SCM change » (pollSCM) |
| `02-jenkins-tests.png` | Résultats des tests (185 tests) dans Jenkins |
| `03-sonarqube.png` | SonarQube : Quality Gate « Passed », couverture |
| `04-dockerhub.png` | Docker Hub `simone21/mobility-*` avec le tag `<sha>` du commit |
| `05-kubectl-pods.png` | `kubectl -n mobility get pods,svc,pvc` : tout `Running`, images `simone21/...:<sha>` |
| `06-cassandra-nodetool.png` | `nodetool status` : 3 nœuds `UN` |
| `07-cassandra-panne.png` | Grafana pendant un test : « Réplicas Cassandra prêts » à 2, l'API répond toujours |
| `08-grafana.png` | Tableau de bord « Mobility – Supervision » |
| `09-prometheus-targets.png` | Prometheus → Status → Targets : `mobility-api` UP |
| `10-dashboard-streamlit.png` | Dashboard métier : KPI, carte, graphiques |
| `11-rollout-history.png` | `kubectl rollout history deployment/api` puis `rollout undo` |
