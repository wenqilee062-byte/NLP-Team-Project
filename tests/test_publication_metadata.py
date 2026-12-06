"""Publisher checks never turn name-only or wrong-DOI responses into identity proof."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("publication_audit", Path(__file__).parents[1] / "scripts/check_publication_metadata.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def assess(author, doi="10.1234/test"):
    return module.publisher_assessment({"message": {"DOI": doi, "author": [author]}}, "10.1234/test")


def test_exact_doi_required_even_for_target_orcid():
    assert assess({"given": "Lu", "family": "Chen", "ORCID": "https://orcid.org/0000-0001-8687-4806"}, "10.9999/wrong")["status"] == "identifier_mismatch"


def test_full_name_only_is_pending_identity():
    assert assess({"given": "Lu", "family": "Chen"})["status"] == "publisher_name_only"
    assert assess({"given": "L.", "family": "Chen"})["status"] == "target_name_not_listed"


def test_affiliation_must_belong_to_the_named_author():
    raw = {"message": {"DOI": "10.1234/test", "author": [
        {"given": "Lu", "family": "Chen"},
        {"given": "Someone", "family": "Else", "affiliation": [{"name": "Shanghai Jiao Tong University"}]},
    ]}}
    assert module.publisher_assessment(raw, "10.1234/test")["status"] == "publisher_name_only"


def test_target_author_specific_orcid_and_sjtu_corroboration():
    assert assess({"given": "Lu", "family": "Chen", "ORCID": "https://orcid.org/0000-0001-8687-4806"})["status"] == "target_orcid_corroborated"
    assert assess({"given": "Lu", "family": "Chen", "affiliation": [{"name": "Shanghai Jiao Tong University, China"}]})["status"] == "target_name_sjtu_corroborated"
    assert assess({"given": "Lu", "family": "Chen", "ORCID": "https://orcid.org/0000-0000-0000-0000"})["status"] == "publisher_orcid_conflict"


def test_xml_abstract_cleaning_keeps_words_and_unescapes():
    assert module.clean("<jats:p>A &amp; B</jats:p>") == "A & B"
