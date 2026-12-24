import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from main import (
    _discover_instruction_links,
    _external_fetch_status,
    build_application_enrichment,
    discover_application_links,
    extract_document_requirements,
    normalize_job,
)


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


class ApplicationEnrichmentTests(unittest.TestCase):
    def test_no_external_application_url(self):
        result = asyncio.run(
            build_application_enrichment(
                {"Where to apply": "E-mail apply@example.com"},
                {"application_url": "https://euraxess.ec.europa.eu/jobs/1"},
            )
        )
        self.assertEqual(result["status"], "NO_CANDIDATE_URL")

    def test_native_requirements_are_preserved_without_external_url(self):
        result = asyncio.run(
            build_application_enrichment(
                {
                    "Requirements": (
                        "Required Application Package: Curriculum Vitae (CV), "
                        "Motivation Letter, Degree certificates and academic transcripts."
                    )
                },
                {
                    "source_url": "https://euraxess.ec.europa.eu/jobs/419721",
                    "application_url": "",
                },
            )
        )
        self.assertEqual(
            result["document_requirements"]["academic_cv"]["status"], "REQUIRED"
        )
        self.assertEqual(
            result["document_requirements"]["motivation_letter"]["status"], "REQUIRED"
        )
        self.assertEqual(
            result["document_requirements"]["transcripts"]["source_url"],
            "https://euraxess.ec.europa.eu/jobs/419721",
        )

    def test_external_pages_merge_document_evidence(self):
        sources = [
            {
                "url": "https://host.example/apply",
                "final_url": "https://host.example/apply",
                "fetch_status": "SUCCESS",
                "readable_text_excerpt": "The application must include a CV.",
                "instruction_links": ["https://host.example/documents"],
                "cache_status": "MISS",
            },
            {
                "url": "https://host.example/documents",
                "final_url": "https://host.example/documents",
                "fetch_status": "SUCCESS",
                "readable_text_excerpt": "Please submit a motivation letter.",
                "instruction_links": [],
                "cache_status": "MISS",
            },
        ]
        with patch("main._fetch_external_page", new=AsyncMock(side_effect=sources)):
            result = asyncio.run(
                build_application_enrichment(
                    {"Where to apply": "Apply: https://host.example/apply"},
                    {
                        "source_url": "https://euraxess.ec.europa.eu/jobs/1",
                        "application_url": "",
                    },
                )
            )
        self.assertEqual(
            result["document_requirements"]["academic_cv"]["status"], "REQUIRED"
        )
        self.assertEqual(
            result["document_requirements"]["motivation_letter"]["status"], "REQUIRED"
        )
        self.assertEqual(len(result["external_sources"]), 2)

    def test_valid_apply_link(self):
        links = discover_application_links(
            {"Where to apply": "Apply online: https://host.example/apply"},
            {"application_url": ""},
        )
        self.assertEqual(links, ["https://host.example/apply"])

    def test_how_to_apply_link(self):
        links = discover_application_links(
            {
                "Additional Information": "How to apply: https://host.example/how-to-apply"
            },
            {"application_url": ""},
        )
        self.assertEqual(links, ["https://host.example/how-to-apply"])

    def test_follow_one_labeled_instruction_link_with_two_page_cap(self):
        first = {
            "url": "https://host.example/apply",
            "final_url": "https://host.example/apply",
            "fetch_status": "SUCCESS",
            "readable_text_excerpt": "Application portal. Required Documents available.",
            "instruction_links": ["https://host.example/required-documents"],
            "cache_status": "MISS",
        }
        second = {
            "url": "https://host.example/required-documents",
            "final_url": "https://host.example/required-documents",
            "fetch_status": "SUCCESS",
            "readable_text_excerpt": "The application must include a CV.",
            "instruction_links": ["https://host.example/another"],
            "cache_status": "MISS",
        }
        with patch(
            "main._fetch_external_page", new=AsyncMock(side_effect=[first, second])
        ) as fetch:
            result = asyncio.run(
                build_application_enrichment(
                    {"Where to apply": "Apply: https://host.example/apply"},
                    {"application_url": ""},
                )
            )
        self.assertEqual(fetch.await_count, 2)
        self.assertEqual(len(result["external_sources"]), 2)
        self.assertEqual(
            result["external_sources"][1]["final_url"],
            "https://host.example/required-documents",
        )

    def test_instruction_link_excludes_login_and_upload_links(self):
        html = """
        <a href='/login'>Required Documents</a>
        <a href='/upload'>How to Apply</a>
        <a href='/docs'>Application Instructions</a>
        """
        self.assertEqual(
            _discover_instruction_links(html, "https://host.example/apply"),
            ["https://host.example/docs"],
        )

    def test_generic_homepage_rejected(self):
        links = discover_application_links(
            {"Where to apply": "Website: https://host.example/"},
            {"application_url": ""},
        )
        self.assertEqual(links, [])

    def test_login_and_captcha_classification(self):
        self.assertEqual(
            _external_fetch_status(FakeResponse(200), "Please log in to continue"),
            "LOGIN_REQUIRED",
        )
        self.assertEqual(_external_fetch_status(FakeResponse(403), ""), "BLOCKED")
        self.assertEqual(
            _external_fetch_status(FakeResponse(200), "short"), "JS_REQUIRED"
        )

    def test_unverified_application_portal_requires_review(self):
        source = {
            "url": "https://host.example/apply",
            "final_url": "https://host.example/apply",
            "fetch_status": "SUCCESS",
            "readable_text_excerpt": "Apply through our online application portal.",
            "instruction_links": [],
            "cache_status": "MISS",
        }
        with patch("main._fetch_external_page", new=AsyncMock(return_value=source)):
            result = asyncio.run(
                build_application_enrichment(
                    {"Where to apply": "Apply online: https://host.example/apply"},
                    {"application_url": ""},
                )
            )
        self.assertTrue(result["enrichment_summary"]["external_portal_dependency"])
        self.assertTrue(result["enrichment_summary"]["manual_review_required"])

    def test_broken_url_failure(self):
        source = {
            "url": "https://broken.example/apply",
            "final_url": "https://broken.example/apply",
            "fetch_status": "FAILED",
            "readable_text_excerpt": "",
            "cache_status": "MISS",
        }
        with patch("main._fetch_external_page", new=AsyncMock(return_value=source)):
            result = asyncio.run(
                build_application_enrichment(
                    {"Where to apply": "Apply: https://broken.example/apply"},
                    {"application_url": ""},
                )
            )
        self.assertEqual(result["status"], "UNAVAILABLE")

    def test_redirect_source_is_preserved(self):
        source = {
            "url": "https://host.example/apply",
            "final_url": "https://host.example/instructions",
            "fetch_status": "SUCCESS",
            "readable_text_excerpt": "The application must include a CV.",
            "cache_status": "MISS",
        }
        with patch("main._fetch_external_page", new=AsyncMock(return_value=source)):
            result = asyncio.run(
                build_application_enrichment(
                    {"Where to apply": "Apply: https://host.example/apply"},
                    {"application_url": ""},
                )
            )
        self.assertEqual(
            result["external_sources"][0]["final_url"],
            "https://host.example/instructions",
        )

    def test_explicit_document_requirements(self):
        source = {
            "final_url": "https://host.example/apply",
            "readable_text_excerpt": "The application must include a CV and motivation letter. Upload a copy of your degree and grades. Reference letters are provided upon request.",
        }
        requirements, summary = extract_document_requirements(source)
        self.assertEqual(requirements["academic_cv"]["status"], "REQUIRED")
        self.assertEqual(requirements["motivation_letter"]["status"], "REQUIRED")
        self.assertEqual(requirements["transcripts"]["status"], "REQUIRED")
        self.assertEqual(requirements["degree_certificates"]["status"], "REQUIRED")
        self.assertEqual(requirements["recommendation_letters"]["status"], "OPTIONAL")
        self.assertTrue(summary["document_requirements_verifiable"])

    def test_eligibility_does_not_require_degree_document(self):
        source = {
            "final_url": "https://host.example/apply",
            "readable_text_excerpt": "Applicants must hold a Master's degree.",
        }
        requirements, _ = extract_document_requirements(source)
        self.assertEqual(requirements["degree_certificates"]["status"], "UNKNOWN")

    def test_english_eligibility_does_not_require_proof(self):
        source = {
            "final_url": "https://host.example/apply",
            "readable_text_excerpt": "Excellent English is required.",
        }
        requirements, _ = extract_document_requirements(source)
        self.assertEqual(requirements["proof_of_english"]["status"], "UNKNOWN")

    def test_explicit_research_proposal(self):
        source = {
            "final_url": "https://host.example/apply",
            "readable_text_excerpt": "Please submit a five-page research proposal.",
        }
        requirements, _ = extract_document_requirements(source)
        self.assertEqual(requirements["phd_research_proposal"]["status"], "REQUIRED")

    def test_proposal_only_mentioned_is_unknown(self):
        source = {
            "final_url": "https://host.example/apply",
            "readable_text_excerpt": "The candidate will develop a research proposal.",
        }
        requirements, _ = extract_document_requirements(source)
        self.assertEqual(requirements["phd_research_proposal"]["status"], "UNKNOWN")

    def test_js_shell_detection(self):
        self.assertEqual(
            _external_fetch_status(
                FakeResponse(200), "Enable JavaScript to view this page"
            ),
            "JS_REQUIRED",
        )

    def test_native_normalization_has_no_enrichment_when_called_directly(self):
        normalized = normalize_job(
            "1",
            "https://euraxess.ec.europa.eu/jobs/1",
            {"Job Information": "", "Work Location(s)": "", "Contact": ""},
        )
        self.assertNotIn("application_enrichment", normalized)


if __name__ == "__main__":
    unittest.main()
