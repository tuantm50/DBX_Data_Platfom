"""Aiven Kafka connection options for Spark (SASL_SSL + SCRAM, CA as inline PEM). Secrets come from scope `aiven`:
kafka_bootstrap (host:port of the SASL listener), kafka_user, kafka_password, kafka_ca_pem (content of ca.pem)."""
SCOPE = "aiven"
# Databricks runtimes ship a shaded Kafka client; the login module name differs between runtimes, so try both.
LOGIN_MODULES = [
    "kafkashaded.org.apache.kafka.common.security.scram.ScramLoginModule",
    "org.apache.kafka.common.security.scram.ScramLoginModule",
]


def kafka_option_sets(dbutils, mechanism="SCRAM-SHA-256"):
    g = lambda k: dbutils.secrets.get(SCOPE, k)
    bootstrap, user, pwd, ca = g("kafka_bootstrap"), g("kafka_user"), g("kafka_password"), g("kafka_ca_pem")
    for module in LOGIN_MODULES:
        yield {
            "kafka.bootstrap.servers": bootstrap,
            "kafka.security.protocol": "SASL_SSL",
            "kafka.sasl.mechanism": mechanism,
            "kafka.sasl.jaas.config": f'{module} required username="{user}" password="{pwd}";',
            "kafka.ssl.truststore.type": "PEM",
            "kafka.ssl.truststore.certificates": ca,
        }
