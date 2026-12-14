"""Real scholarship posts shared in WhatsApp groups came back as "fake visa or scholarship offer". A listing site that has
existed for years passing on an offer is how real ones travel; what a fake needs (a fee, a number, a new site) still counts."""
import pytest

from checkam import agents, notices
from checkam.adapters import linkcheck

UBC = """University of British Columbia Scholarships in Canada 2027 | Fully Funded

Host Country: Canada

Eligible Country: All Countries

Benefits:
* Full Scholarship with $30,000 Stipend Per Year

Click here to apply >>
https://www.scholarshipregion.com/university-of-british-columbia-scholarships/

Shared by Scholarship Region
Join our WhatsApp channel: https://whatsapp.com/channel/0029VbDDeFN3GJOvYnu5Cd28"""
WORLD_BANK = """Joint Japan/World Bank Graduate Scholarship Program 2027 | Fully Funded
Host Country: Netherlands
Benefits: full scholarship with living allowances, travel costs and health insurance
Click here to apply https://www.scholarshipregion.com/joint-japan-world-bank-graduate-scholarship/"""
INTERNSHIP = """Getty is inviting applications for its 2027-2028 Graduate Internships ($52,500 Grant + relocation support)
Learn more and apply: https://careersandopportunities.com/2026/09/14/internship-17/"""


@pytest.fixture
def age(monkeypatch):
    def set_to(days):
        monkeypatch.setattr(agents, "_site_age", lambda case, host, trace: 6000 if host == "whatsapp.com" else days)
    set_to(2300)
    return set_to


def card(text):
    return agents.run_check(text, persist=False, echo=False)


@pytest.mark.parametrize("text", [UBC, WORLD_BANK, INTERNSHIP])
def test_an_offer_passed_on_by_an_old_listing_site_is_not_called_a_scam(age, text):
    c = card(text)
    assert c["verdict"] == "cant_tell"
    assert "own website" in c["headline"] and not c["questions"]


@pytest.mark.parametrize("extra", ["Pay the 25,000 FCFA application fee to 677 12 34 56 to reserve your place.",
                                   "Send your passport and your full name to 677 12 34 56.",
                                   "Congratulations, you have been selected!"])
def test_what_a_fake_needs_still_counts(age, extra):
    assert card(UBC + "\n" + extra)["verdict"] in ("scam", "suspicious")


def test_a_new_site_passing_on_an_offer_is_still_a_warning(age):
    age(40)
    assert card(UBC)["verdict"] in ("scam", "suspicious")


def test_a_page_anyone_can_build_is_not_a_listing_site(age):
    assert card(UBC.replace("www.scholarshipregion.com", "scholarships-ubc.blogspot.com"))["verdict"] in ("scam", "suspicious")


def test_a_government_lottery_on_somebody_elses_site_is_not_a_relayed_offer(age):
    text = "CANADA VISA LOTTERY 2027. Scholarship and work permit from the Canada Government. Click here to apply https://visa-offers.com/canada"
    assert card(text)["verdict"] in ("scam", "suspicious")


@pytest.mark.parametrize("text,who", [
    ("Host Country: Canada. Eligible Country: All Countries", None),
    ("Contact us for a visa photo", None),
    ("SMART Scholarship Program in USA 2027", None),
    ("Summer school in France, open to students", None),
    ("CANADA VISA LOTTERY 2027", "the Canadian government"),
    ("Je suis agent de l'ambassade du Canada", "the Canadian government"),
    ("US embassy: your green card is ready", "the US government"),
    ("The British government invites you", "the UK government"),
])
def test_naming_a_country_is_not_its_government_speaking(text, who):
    said = linkcheck.claimed(text)
    assert (said and said[0]) == who


def test_eligible_grants_something_only_when_said_of_the_reader():
    assert not notices.grants_something("Eligible: All countries")
    assert notices.grants_something("You are eligible for a free bonus")
    assert notices.grants_something("Votre numéro a été déclaré éligible à un bonus")


def test_a_link_is_measured_against_an_operator_only_when_the_message_speaks_as_one(age):
    said = lambda text: " ".join(w["text"] for w in card(text)["why"])
    assert "operator website" not in said("90 Best Websites to Earn Money Online in 2026 https://studentguide.me/90-best-websites/")
    assert "not one of their sites" in said("MTN MoMo: open https://momo-bonus-claim.com now to receive your 50,000 FCFA bonus")
