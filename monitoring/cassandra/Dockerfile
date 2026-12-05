# Cassandra avec l'agent Prometheus JMX exporter (métriques sur le port 7070).
FROM cassandra:4.1

ADD --chmod=755 --checksum=sha256:8b67ed40485d475648c36d11d21464b484406f85faf912b3363f71a6a7861320 \
    https://repo1.maven.org/maven2/io/prometheus/jmx/jmx_prometheus_javaagent/0.20.0/jmx_prometheus_javaagent-0.20.0.jar \
    /opt/jmx/agent.jar
COPY --chmod=755 jmx.yml /opt/jmx/jmx.yml

ENV JVM_EXTRA_OPTS=-javaagent:/opt/jmx/agent.jar=7070:/opt/jmx/jmx.yml
