# Data Pipeline

Vous devez développer cette partie à partir des clients API du dossier `data_pipeline/sources/`.

Pistes de travail :
1. extraction des véhicules Dott et des données météo ;
2. validation et nettoyage des données ;
3. transformation des unités et calcul des indicateurs ;
4. horodatage de chaque collecte (snapshot) ;
5. chargement dans PostgreSQL et Cassandra ;
6. gestion des erreurs, logs et répétition des collectes.

Attention : `current_fuel_percent` est le nom du champ GBFS. Pour les vélos électriques Dott, il est exploité comme indicateur de charge/énergie, après validation des valeurs.

## Transformations (`transform.py`)

Fonctions pures, sans réseau ni base de données :
- `vehicles_to_dataframe(raw)` : normalise et filtre les véhicules GBFS ;
- `compute_fleet_stats(df)` : KPI de la flotte ;
- `weather_to_record(payload)` : aplatit une réponse Open-Meteo (horodatage converti en UTC).

**`is_available` est une estimation** (`not is_disabled and not is_reserved`), calculée à partir des indicateurs publiés dans le flux GBFS. Ce n'est pas une garantie commerciale : un véhicule marqué disponible peut ne pas être louable (état physique, zone restreinte, règles internes Dott non publiées).

Une date `last_reported` située dans le futur est considérée comme aberrante et remplacée par une valeur manquante (le véhicule est conservé).
