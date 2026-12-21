"""An operator team's scope is read from its organisation in one place. "MTN: Demo operator" is MTN: before, only the exact text "MTN"
was, so that account fell to "other" and its weekly report carried messages that named no operator at all."""
import pytest

from checkam import access, store


@pytest.mark.parametrize("org,op", [("MTN", "mtn"), ("MTN: Demo operator", "mtn"), ("mtn - Douala", "mtn"), ("MTN Cameroon", "mtn"), ("Orange Money", "orange"),
                                    ("Nexttel", "nexttel"), ("Other: Blue Mobile", "other"), ("Other operator: Blue Mobile", "other"), ("Demo operator", "other"), ("", "other")])
def test_the_operator_is_read_from_the_first_word_of_the_organisation(org, op):
    assert access.operator_of(org) == op
    assert access.Account("x@example.org", "operator", org).operator == op


def test_the_account_and_the_store_agree():
    store.add_analyst("mtn.scope@example.org", "a-long-test-password", "M", "MTN: Demo operator", role="operator")
    assert store.analyst_operator("mtn.scope@example.org") == "mtn"


def test_an_operator_organisation_must_start_with_an_operator_or_say_other():
    assert access.valid_org("operator", "MTN: Fraud desk") and access.valid_org("operator", "Other: Blue Mobile")
    assert not access.valid_org("operator", "Demo operator")
    assert access.Account("x@example.org", "regulator", "MTN").operator == ""  # only operator teams are limited
