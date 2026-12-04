-- Cluster à trois nœuds : trois réplicas de chaque donnée (RF = 3).
CREATE KEYSPACE IF NOT EXISTS mobility
WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3};
