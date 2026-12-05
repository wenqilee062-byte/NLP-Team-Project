"""Identity checks must never splice different authors' names, IDs and affiliations."""
import copy
import unittest

from scholar_a.identity import DEFAULT_CROSSREF_DOI, DEFAULT_ORCID, extract_orcid_dois, verify_identity


def fixtures():
    orcid = {
        "orcid-identifier": {"path": DEFAULT_ORCID, "uri": f"https://orcid.org/{DEFAULT_ORCID}"},
        "person": {"name": {
            "given-names": {"value": "Lu"}, "family-name": {"value": "Chen"}, "path": DEFAULT_ORCID,
        }},
        "activities-summary": {
            "employments": {"affiliation-group": []},
            "works": {"group": [{"work-summary": [{"external-ids": {"external-id": [{
                "external-id-type": "doi", "external-id-value": DEFAULT_CROSSREF_DOI,
                "external-id-relationship": "self",
            }]}}]}]},
        },
    }
    crossref = {"message": {
        "DOI": DEFAULT_CROSSREF_DOI,
        "author": [{
            "given": "Lu", "family": "Chen", "ORCID": f"https://orcid.org/{DEFAULT_ORCID}",
            "authenticated-orcid": False,
            "affiliation": [{"name": "X-LANCE lab, Shanghai Jiao Tong University, Shanghai, China"}],
        }],
    }}
    return orcid, crossref


class VerifyIdentityTests(unittest.TestCase):
    def test_publisher_link_is_valid_with_explicit_authentication_limits(self):
        orcid, crossref = fixtures()
        before = copy.deepcopy((orcid, crossref))
        valid, notes = verify_identity(orcid, crossref)
        self.assertTrue(valid)
        self.assertIn("employments are empty", " ".join(notes))
        self.assertIn("authenticated-orcid=false", " ".join(notes))
        self.assertIn("does not validate every work", " ".join(notes))
        self.assertEqual((orcid, crossref), before)
        self.assertTrue(verify_identity(orcid, crossref["message"])[0])

    def test_different_authors_cannot_supply_name_id_and_institution(self):
        for missing_from_target in ("ORCID", "affiliation", "given"):
            with self.subTest(field=missing_from_target):
                orcid, crossref = fixtures()
                target = crossref["message"]["author"][0]
                other = copy.deepcopy(target)
                if missing_from_target == "given":
                    target["given"] = "Someone"
                    other["ORCID"] = "https://orcid.org/0000-0002-7102-9826"
                else:
                    target.pop(missing_from_target)
                    other["given"], other["family"] = "Kai", "Yu"
                crossref["message"]["author"].append(other)
                self.assertFalse(verify_identity(orcid, crossref)[0])

    def test_wrong_or_inconsistent_orcid_is_rejected(self):
        for location in ("record", "publisher", "expected"):
            with self.subTest(location=location):
                orcid, crossref = fixtures()
                if location == "record":
                    orcid["orcid-identifier"]["uri"] = "https://orcid.org/0000-0002-5284-5393"
                elif location == "publisher":
                    crossref["message"]["author"][0]["ORCID"] = "https://orcid.org/0000-0002-5284-5393"
                kwargs = {"expected_orcid": "0000-0002-5284-5393"} if location == "expected" else {}
                self.assertFalse(verify_identity(orcid, crossref, **kwargs)[0])

    def test_reversed_name_or_credit_name_does_not_override_structured_identity(self):
        for location in ("record", "publisher"):
            with self.subTest(location=location):
                orcid, crossref = fixtures()
                if location == "record":
                    name = orcid["person"]["name"]
                    name["given-names"]["value"], name["family-name"]["value"] = "Chen", "Lu"
                    name["credit-name"] = {"value": "Lu Chen"}
                else:
                    author = crossref["message"]["author"][0]
                    author["given"], author["family"] = "Chen", "Lu"
                self.assertFalse(verify_identity(orcid, crossref)[0])

    def test_real_institution_must_belong_to_matching_author(self):
        orcid, crossref = fixtures()
        crossref["message"]["author"][0]["affiliation"] = [{"name": "Beihang University"}]
        self.assertFalse(verify_identity(orcid, crossref)[0])

    def test_missing_or_unlinked_doi_does_not_pass(self):
        for doi in (None, "10.9999/not-in-record", "not a DOI"):
            with self.subTest(doi=doi):
                orcid, crossref = fixtures()
                crossref["message"]["DOI"] = doi
                self.assertFalse(verify_identity(orcid, crossref)[0])
        orcid, crossref = fixtures()
        orcid["activities-summary"]["works"] = {}
        self.assertFalse(verify_identity(orcid, crossref)[0])

    def test_absent_authentication_is_unknown_not_false_or_true(self):
        orcid, crossref = fixtures()
        crossref["message"]["author"][0].pop("authenticated-orcid")
        valid, notes = verify_identity(orcid, crossref)
        self.assertTrue(valid)
        self.assertIn("authenticated-orcid is unknown", " ".join(notes))
        self.assertNotIn("authenticated-orcid=false", " ".join(notes))

    def test_empty_or_malformed_input_is_unverified(self):
        for orcid, crossref in (({}, {}), (None, []), ({"person": None}, {"message": None})):
            with self.subTest(orcid=orcid):
                valid, notes = verify_identity(orcid, crossref)
                self.assertFalse(valid)
                self.assertTrue(notes)
        orcid, crossref = fixtures()
        self.assertFalse(verify_identity(orcid, crossref, institution="")[0])


class ExtractOrcidDoisTests(unittest.TestCase):
    def test_deduplicates_normalizes_and_ignores_non_paper_ids(self):
        works = {"group": [{"work-summary": [{"external-ids": {"external-id": [
            {"external-id-type": "DOI", "external-id-value": "https://doi.org/10.1145/ABC", "external-id-relationship": "self"},
            {"external-id-type": "doi", "external-id-value": "doi:10.1145/abc"},
            {"external-id-type": "doi", "external-id-value": "10.5555/other"},
            {"external-id-type": "doi", "external-id-value": "10.5555/journal", "external-id-relationship": "part-of"},
            {"external-id-type": "doi", "external-id-value": "unknown"},
            {"external-id-type": "eid", "external-id-value": "10.5555/not-a-doi-field"},
            {"external-id-type": "doi", "external-id-url": {"value": "https://doi.org/10.5555/guess"}},
            None,
        ]}}]}]}
        expected = ["10.1145/abc", "10.5555/other"]
        self.assertEqual(extract_orcid_dois(works), expected)
        self.assertEqual(extract_orcid_dois({"activities-summary": {"works": works}}), expected)

    def test_no_doi_or_malformed_works_is_an_empty_pool(self):
        for record in (
            {}, None, {"activities-summary": None}, {"group": None},
            {"group": [None, {"work-summary": [None, {"title": {"title": {"value": "LGESQL"}}}]}]},
        ):
            with self.subTest(record=record):
                self.assertEqual(extract_orcid_dois(record), [])


if __name__ == "__main__":
    unittest.main()
