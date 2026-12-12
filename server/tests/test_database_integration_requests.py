import unittest

from app.school_onboarding import assess_database_request, DIRECT_DATABASE_ENGINES, SUPPORTED_DIRECT_INTEGRATIONS


class DatabaseIntegrationAssessmentTests(unittest.TestCase):
    def test_direct_engines_are_not_sent_to_request_assessment(self):
        self.assertEqual(
            DIRECT_DATABASE_ENGINES,
            {"postgresql", "mysql", "mariadb", "microsoft sql server", "oracle", "oracle database"},
        )

    def test_rest_json_api_is_supported_without_being_a_database_engine(self):
        self.assertIn("rest / json api", SUPPORTED_DIRECT_INTEGRATIONS)
        self.assertNotIn("rest / json api", DIRECT_DATABASE_ENGINES)

    def test_relational_engine_gets_read_only_connector_assessment(self):
        result = assess_database_request("IBM Db2", "cloud_managed", "yes")
        self.assertEqual(result["assessment_status"], "preliminary_complete")
        self.assertEqual(result["engine_category"], "relational_database")
        self.assertEqual(result["recommended_path"], "evaluate_read_only_sql_connector")
        self.assertFalse(result["direct_connector_available"])
        self.assertTrue(result["manual_review_required"])

    def test_nosql_private_network_flags_gateway_review(self):
        result = assess_database_request("MongoDB", "private_network", "no")
        self.assertEqual(result["engine_category"], "nosql_or_search_database")
        self.assertIn(
            "Private or on-premises hosting may require a school-managed secure agent or gateway.",
            result["security_considerations"],
        )
        self.assertTrue(any("No API was reported" in item for item in result["security_considerations"]))

    def test_unknown_engine_is_routed_to_technical_discovery(self):
        result = assess_database_request("A proprietary school database", "unknown", "unknown")
        self.assertEqual(result["engine_category"], "custom_or_unknown")
        self.assertEqual(result["recommended_path"], "technical_discovery_required")
        self.assertTrue(result["manual_review_required"])


if __name__ == "__main__":
    unittest.main()
