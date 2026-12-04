# Cassandra : réplication et cohérence

## Configuration

- **Kubernetes (Minikube)** : StatefulSet `cassandra` à **3 réplicas** (`cassandra-0`, `cassandra-1`, `cassandra-2`), chacun avec son propre PVC. `podManagementPolicy: OrderedReady` : les pods démarrent l'un après l'autre.
- Service **headless** `cassandra`, pour que chaque membre soit découvert par DNS (`cassandra-0.cassandra.mobility.svc.cluster.local` sert de seed).
- En développement, `docker-compose.yml` lance aussi un cluster de 3 nœuds (`cassandra-1/2/3`) : il sert à répéter les tests, mais les **résultats officiels** ci-dessous sont obtenus sur le StatefulSet.
- Snitch `GossipingPropertyFileSnitch`, datacenter `datacenter1`, rack `rack1`.
- Keyspace créé par l'ETL :
  ```sql
  CREATE KEYSPACE IF NOT EXISTS mobility
    WITH replication = {'class': 'NetworkTopologyStrategy', 'datacenter1': 3};
  ```

## RF ou niveau de cohérence (CL)

- **RF (Replication Factor)** = nombre de copies de chaque donnée : 3 ici. C'est une propriété du keyspace.
- **CL (Consistency Level)** = nombre de réplicas qui doivent répondre pour qu'une requête réussisse. Il se choisit à chaque requête.

| CL | Réponses requises (RF=3) | Nœuds en panne tolérés |
|---|---|---|
| ONE | 1 | 2 |
| QUORUM | 2 (= ⌊3/2⌋ + 1) | 1 |
| ALL | 3 | 0 |

La cohérence est forte si **W + R > RF**. Avec QUORUM en écriture et en lecture, 2 + 2 = 4 > 3 : une lecture voit toujours la dernière écriture. Avec ONE et ONE, 1 + 1 = 2 ≤ 3 : une lecture peut renvoyer une donnée obsolète.

L'application écrit en `LOCAL_QUORUM`.

## Topologie

```bash
kubectl -n mobility exec cassandra-0 -- nodetool status
kubectl -n mobility exec cassandra-0 -- nodetool describecluster
kubectl -n mobility exec cassandra-0 -- nodetool getendpoints mobility consistency_test k1

# shell CQL (le niveau de cohérence se change dans cqlsh)
kubectl -n mobility exec -it cassandra-0 -- cqlsh
cqlsh> CONSISTENCY QUORUM;
cqlsh> SELECT * FROM mobility.consistency_test;
```

> Coller ici la sortie de `nodetool status` (3 lignes `UN`).

## Résultats des scénarios

Table de test : `CREATE TABLE IF NOT EXISTS mobility.consistency_test (id text PRIMARY KEY, value text, written_at timestamp);`

> À compléter avec les sorties réelles, une ligne par opération.

| Scénario | Commande | CL | État des nœuds | Résultat obtenu | Interprétation |
|---|---|---|---|---|---|
| 1. Cluster sain | `INSERT ... 's1-one'` / `SELECT` | ONE | 3 × UN | | |
| 1. Cluster sain | `INSERT ... 's1-quorum'` / `SELECT` | QUORUM | 3 × UN | | |
| 1. Cluster sain | `INSERT ... 's1-all'` / `SELECT` | ALL | 3 × UN | | |
| 2. Un nœud HS | `kubectl -n mobility scale statefulset cassandra --replicas=2`, puis INSERT/SELECT `s2-*` | ONE | 2 × UN, 1 × DN | | |
| 2. Un nœud HS | idem | QUORUM | 2 × UN, 1 × DN | | |
| 2. Un nœud HS | idem | ALL | 2 × UN, 1 × DN | | |
| 3. Retour du nœud | `scale --replicas=3`, `nodetool repair`, SELECT `s2-one` depuis cassandra-2 | ALL | 3 × UN | | |
| 4. Deux nœuds HS | `scale --replicas=1`, puis INSERT/SELECT | ONE | 1 × UN, 2 × DN | | |
| 4. Deux nœuds HS | idem | QUORUM | 1 × UN, 2 × DN | | |
| 4. Deux nœuds HS | idem | ALL | 1 × UN, 2 × DN | | |
| 5. Cohérence | hints désactivés, écriture `s5` pendant la panne, lecture depuis cassandra-2 | ONE | 3 × UN (cassandra-2 sans la donnée) | | |
| 5. Cohérence | idem | QUORUM | 3 × UN | | |

Résultats attendus :
- **Scénario 2** : ONE et QUORUM réussissent, ALL échoue (`Unavailable ... required_replicas 3 alive_replicas 2`).
- **Scénario 3** : la donnée écrite pendant la panne est bien présente. Le *hinted handoff* et le *repair* ont fait converger les données.
- **Scénario 4** : ONE réussit, QUORUM et ALL échouent.
- **Scénario 5** : en ONE, la lecture peut renvoyer 0 ligne (lecture obsolète sur cassandra-2). En QUORUM, la donnée est renvoyée et un *read repair* est déclenché.

## Remarques

- On arrête un nœud avec `kubectl scale statefulset cassandra --replicas=N`, et non avec `kubectl delete pod` : le StatefulSet recréerait aussitôt le pod. Le PVC est conservé : le nœud revient avec ses données et rattrape les écritures manquées.
- Pour le scénario 5, désactiver les hints sur les nœuds encore en vie avec `kubectl -n mobility exec cassandra-0 -- nodetool disablehandoff` (idem cassandra-1), puis les réactiver avec `enablehandoff`.
- Répétition en local avec Docker Compose : `docker stop cassandra-3` / `docker start cassandra-3`, et `docker exec -it cassandra-1 cqlsh`.
- Les niveaux de cohérence ne remplacent pas une stratégie applicative de gestion des conflits. Cassandra applique la règle *last write wins* sur l'horodatage.
- Les 3 pods tournent sur **une seule machine** (le nœud Minikube) : on tolère la panne d'un nœud Cassandra, pas celle de la machine. En production, on les répartirait sur 3 serveurs ou 3 zones de disponibilité.
