import difflib

from checkam.similarity import _plain, is_near_copy

# two real MTN notices from Stop Arnaque 237 (already masked): same template, different amounts and dates.
# Before the fix the evaluation scored this pair 0.02 and left one visible while grading the other.
A = "You have transferred 850 XAF to [NAME] ([PHONE:671-guawdw]) from your mobile money account [ACCOUNT] at 2026-09-16 10:01:55 FEES 5 FCFA. Your new balance: 213 XAF. Message from sender: 1. Message to receiver: . Financial Transaction Id: [TXN_ID]. Back-to-School is Here... MoMo Got You! For any transactions from XAF 5,237,  stand a chance to win everyday : A Laptop + XAF 50,000 + a Home Box every day. Dial *126*6# or download the New MoMo App : link[.]mtn[.]cm/NewMoMoAppRef. More info: 8787 | WhatsApp 650 528 787"
B = "Your payment of 500 XAF to MTN Bundle Boost has been completed at 2026-09-29 07:16:06. Your new balance: 53 XAF. Fee was 0 XAF. Message: Receiver's number(Numero destinataire) [PHONE:671-bqvcpz]. Transaction Id: [TXN_ID]. Back-to-School is Here... MoMo Got You! For any transactions from XAF 5,237,  stand a chance to win everyday : A Laptop + XAF 50,000 + a Home Box every day. Dial *126*6# or download the New MoMo App : link[.]mtn[.]cm/NewMoMoAppRef. More info: 8787 | WhatsApp 650 528 787."


def test_long_template_copies_are_caught():
    assert len(A) > 200 and is_near_copy(A, B)
    # the old call (autojunk on) misses them, which is the leak this guards against
    assert difflib.SequenceMatcher(None, _plain(A), _plain(B)).ratio() < 0.75


def test_different_messages_are_not_copies():
    assert not is_near_copy(A, "Maman je suis bien arrivé à Douala, je t'appelle ce soir après le travail.")
    assert not is_near_copy("", A)
