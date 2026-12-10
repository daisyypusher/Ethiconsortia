-- Track unsupported school database engines separately from direct connection setup.
ALTER TABLE public.school_registration_requests
  DROP CONSTRAINT IF EXISTS school_registration_requests_database_type_check;
ALTER TABLE public.school_registration_requests
  ADD CONSTRAINT school_registration_requests_database_type_check CHECK (database_type IN (
    'PostgreSQL', 'MySQL', 'MariaDB', 'Microsoft SQL Server', 'Oracle', 'Oracle Database',
    'SQLite', 'IBM Db2', 'SAP HANA', 'CockroachDB', 'TiDB', 'YugabyteDB', 'Firebird',
    'Informix', 'MongoDB', 'CouchDB', 'Couchbase', 'Amazon DynamoDB', 'Apache Cassandra',
    'ScyllaDB', 'Google Cloud Firestore', 'Snowflake', 'Google BigQuery', 'Amazon Redshift',
    'Azure Synapse Analytics', 'Databricks', 'Neo4j', 'Elasticsearch', 'OpenSearch',
    'Redis', 'ClickHouse', 'Not sure yet', 'Other', 'Other / not listed'
  ));

CREATE TABLE IF NOT EXISTS public.school_database_integration_requests (
  request_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  registration_id bigint NOT NULL UNIQUE
    REFERENCES public.school_registration_requests(registration_id) ON DELETE CASCADE,
  engine_name text NOT NULL CHECK (char_length(engine_name) BETWEEN 2 AND 120),
  engine_version text NOT NULL DEFAULT '',
  hosting_model text NOT NULL DEFAULT 'unknown'
    CHECK (hosting_model IN ('unknown','school_managed','cloud_managed','on_premises','private_network')),
  api_available text NOT NULL DEFAULT 'unknown'
    CHECK (api_available IN ('unknown','yes','no')),
  documentation_url text NOT NULL DEFAULT '',
  technical_notes text NOT NULL DEFAULT '',
  assessment_status text NOT NULL DEFAULT 'preliminary_complete'
    CHECK (assessment_status IN ('preliminary_complete','needs_clarification')),
  assessment_result jsonb NOT NULL DEFAULT '{}'::jsonb,
  review_status text NOT NULL DEFAULT 'submitted'
    CHECK (review_status IN (
      'submitted','under_review','needs_information','approved_for_evaluation',
      'declined','implementation_planned','implemented'
    )),
  reviewed_by bigint REFERENCES public.platform_managers(manager_id),
  reviewed_at timestamptz,
  reviewer_notes text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS school_database_integration_requests_status_created
  ON public.school_database_integration_requests(review_status, created_at DESC);

ALTER TABLE public.school_database_integration_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON TABLE public.school_database_integration_requests FROM anon, authenticated;
