"""Build the scam script library (web/src/content/library.json) from the labelled Stop Arnaque 237 messages.

Every scam message is put in one scheme, the explanations below are written by hand per scheme, and the
examples are real messages from the data with every number, name and link taken out. The script stops with
an error if a long digit run or a +237 number is still in the output. The channel and "what they ask for" bars
are counted from the data: the channel field of each placed message, and the asks recorded for it in
reports.caller_asked or public_alerts.requested_actions.

  python api/scripts/build_library.py
"""
import datetime
import json
import re
import sys
from collections import Counter
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checkam.wording import typeset_fr  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "data" / "sample" / "messages.parquet"
REPORTS = ROOT / "data" / "sample" / "reports.parquet"
ALERTS = ROOT / "data" / "sample" / "public_alerts.parquet"
OUT = ROOT / "web" / "src" / "content" / "library.json"
I18N = ROOT / "web" / "src" / "i18n"

# what the scammer asked for: reports.caller_asked (R- ids) and public_alerts.requested_actions (A- ids),
# both coded with the dataset's REQUESTED_ACTIONS list; "nothing_yet" is not an ask, so it is left out
NOT_AN_ASK = {"nothing_yet"}
TOP_ASKS = 5

ORDER = ["momo_reversal", "code_theft", "fake_prize", "fake_job", "gov_handout", "investment",
         "pay_first", "fake_seller", "friend_request", "romance", "threat"]

# a few records carry tags that point two ways; these are placed by reading the message
OVERRIDES = {
    "A-596d59a6": "fake_prize",      # "MTN offers 10 000 FCFA to anyone who dials a code": a prize bait
    "A-f4d98ede": "momo_reversal",   # a fake Mobile Money credit SMS
    "R-089218ec": "pay_first",       # goods promised, "send the transport"
    "R-46377eb6": "pay_first",       # fake foundation credit used to pull in fees
    "R-1fe95be7": "friend_request",  # a contact abroad asks you to pay a tailor first
    "A-fefdc258": "fake_prize",
}

# "minist" only at the start of a word: inside a word it would also match "administratif"
GOV = re.compile(r"\bminist|fonction publique|minfopra|chef de l'[ée]tat|pr[ée]sident|paul biya|elecam|concours|minpostel", re.I)


def scheme_of(r) -> str:
    if r["id"] in OVERRIDES:
        return OVERRIDES[r["id"]]
    t = set(r["scam_types"] or [])
    if "romance" in t:
        return "romance"
    if "investment_ponzi_crypto" in t:
        return "investment"
    if "fake_seller_delivery" in t:
        return "fake_seller"
    if "threat_extortion" in t:
        return "threat"
    if {"hacked_account_money", "family_emergency"} <= t:
        return "friend_request"  # the account was taken earlier; what reaches the reader is a friend in trouble asking for money
    if t & {"credential_request", "fake_agent_support", "hacked_account_money"}:
        return "code_theft"
    if "wrong_number_reversal" in t:
        return "momo_reversal"
    if t & {"deposit_withdrawal_trap", "account_blocked"}:
        return "code_theft"
    if "family_emergency" in t:
        return "friend_request"
    if t & {"fake_job", "fake_concours_admission"}:
        return "gov_handout" if GOV.search(r["text"]) else "fake_job"
    if t & {"fake_prize_promo", "phishing_link"}:
        return "gov_handout" if GOV.search(r["text"]) else "fake_prize"
    if t & {"advance_fee", "loan_scam"}:
        return "pay_first"
    if "official_impersonation" in t:
        return "gov_handout"  # a minister's or the head of state's name on an announcement nobody made
    raise SystemExit(f"no scheme for {r['id']} {sorted(t)}: add a rule or an override")


# examples chosen by reading the messages: verbatim ones, short enough for a card
EXAMPLES = {
    "momo_reversal": ["A-5e480655", "R-649d902d"],
    "code_theft": ["R-0003e2c0", "A-29cc4019"],
    "fake_prize": ["A-efd89527", "A-307eded0", "A-3ddde545"],
    "fake_job": ["A-33129042", "A-7d5db679", "A-95267d39"],
    "gov_handout": ["A-de5b56d1", "A-bd5a57b3"],
    "investment": ["R-ce78baf4", "R-e4d1f3c6"],
    "pay_first": ["A-3844fc10", "R-089218ec"],
    "fake_seller": ["R-3d9f783a", "R-c3f08813"],
    "friend_request": ["A-601a9ea5"],
    "romance": ["R-68286ca8"],
    "threat": ["R-85a3d9fd"],
}

# translations of the examples, written by hand from the anonymised text (placeholders kept as they are)
TRANSLATIONS = {
    "A-5e480655": {"en": "MobileMoney You have received 33700 XAF from [name] (6XX XXX XXX) on your mobile money account 2026-05-17 Message from the sender: Your new balance is: 68870 FCFA. Fee: 0 XAF. Transaction ID: [transaction ID]. Save with MoMoApp! Just one percent fee on withdrawals and transfers."},
    "R-649d902d": {"fr": "S'il vous plaît, j'ai envoyé de l'argent à ce numéro par erreur. S'il vous plaît, remboursez-moi."},
    "R-0003e2c0": {"fr": "Désolé, mais s'il vous plaît, j'ai envoyé de l'argent à votre numéro par erreur. Pouvez-vous entrer votre code PIN ? Votre numéro a été suspendu."},
    "A-29cc4019": {"en": "Your account will be blocked / You have been selected / Urgent, confirm here"},
    "A-efd89527": {"en": "Congratulations! MTN 26th anniversary gift. Take part in our special 26th anniversary survey and win 26 000 FCFA offered by MTN!"},
    "A-307eded0": {"en": "WELCOME TO THE ORANGE PRIME PROMO 2016 SERVICE. Bravo!! Sir/Madam, for the year 2016, thanks to your many top-ups, after a draw in the 10 regions your number has won! You receive a bonus of [380,000 F] and a stay in Kribi. Please contact your Orange PRIME PROMO service in partnership with EXPRESS UNION on the standard number <<6XX XXX XXX>> for the details. Orange thanks you for your loyalty."},
    "A-3ddde545": {"en": "Congratulations to all former MTN customers. Dear customer, please confirm your MTN number to activate your free data. Deadline: 27 December. Enter your MTN number below and click Verify"},
    "A-33129042": {"en": "Hello everyone, we inform you that the Kribi autonomous port has launched a recruitment with training and a job offer for those interested. You can leave us a message whatever your town, and the file registration fee is compulsory: 7500 francs CFA, seven thousand five hundred francs CFA. Please share the information, it could help others"},
    "A-7d5db679": {"en": "Job offers recruitment. Carrefour Market is running a short campaign. Carrefour Market is launching a big recruitment to help young people. To apply you need a level of education or a diploma. Age 18 or more. Offers available in Douala and Yaoundé"},
    "A-95267d39": {"en": "Big job opportunity at Camair-Co! Looking for a stable job? Camair-Co is recruiting 201 young Cameroonians in several towns of the country…!"},
    "A-de5b56d1": {"en": "Hello! Welcome. 2025 Development Fund grant of President Paul Biya. Development Fund 2025. A grant of 85 000 FCFA to citizens. How to get it, I just received mine. Click here [link]"},
    "A-bd5a57b3": {"en": "The Minister of the Public Service and Administrative Reform informs young Cameroonians that a special recruitment of twenty-four thousand young people, started on the very high instructions of the Head of State, is open across the whole national territory."},
    "R-ce78baf4": {"fr": "« Si tu m'envoies seulement 30 000 F, je les double avant midi et tu auras 60 000 » ; après mon envoi, il a dit « ajoute 20 000 F pour que l'argent t'arrive maintenant »"},
    "R-e4d1f3c6": {"en": "Africa Investment (Telegram): Groq products. Invest today, earn tomorrow! A safe and profitable opportunity within reach! Our Groq products: 1 000 FCFA, 300 days, daily income 330 FCFA; 3 000 FCFA, 1 020 FCFA; 5 000 FCFA, 1 750 FCFA; 10 000 FCFA, 3 700 FCFA; 30 000 FCFA, 11 700 FCFA; 50 000 FCFA, 20 500 FCFA; 100 000 FCFA, 44 000 FCFA. Sign-up bonus 550 FCFA. Minimum withdrawal 500 FCFA. Withdrawal fee 5%. Referral bonus: level 1 32%, level 2 3%, level 3 1%. Deposit and withdrawal 24/7. Top up through Orange. [link]"},
    "A-3844fc10": {"fr": "Nos intérêts ne sont que de 104 FCFA ; les 6 000 FCFA, c'est pour le dossier de demande"},
    "R-089218ec": {"fr": "Ils m'ont demandé d'appeler un numéro : leur voiture serait en panne avec des marchandises de plusieurs millions venues du Nigeria, et la puce achetée au Nigeria ne peut pas appeler. Après mon appel, ils m'ont remercié et ont dit qu'ils voulaient me donner des marchandises pour ma bonne action, un gros sac de riz, une télé, un ordinateur portable, et que je devais envoyer le transport, mais j'ai refusé"},
    "R-3d9f783a": {"fr": "J'ai contacté ce gars et je lui ai dit que je cherchais une chaîne WhatsApp ; il a dit qu'il en avait une à vendre. Il m'a dit qu'il la vendait 20 000 F, j'ai accepté et je lui ai demandé comment se ferait le transfert de propriété. Il a dit qu'il me ferait administrateur de la chaîne, ce qu'il a fait, et qu'après mon virement il me ferait propriétaire. J'ai fait ma part et je lui ai envoyé l'argent. Quand je lui demande de me faire administrateur, il ne dit plus rien et il m'a bloqué."},
    "R-c3f08813": {
        "en": "Please, I have a problem and I wish you could share it so that others don't fall victim. The person behind this profile is a scammer who does online clothes pre-orders and delivery. My girlfriend ordered a dress from her through her WhatsApp group run by these two numbers 6XX XXX XXX and 6XX XXX XXX. She ordered dresses on 26 September and paid cash because she did not know they were scammers. Today, Tuesday, they removed her from the group and blocked her everywhere. We don't have money to go and report it to the police and we believe karma will catch them. Please, we beg you to post it so others are warned.",
        "fr": "S'il vous plaît, j'ai un problème et j'aimerais que vous le partagiez pour que d'autres ne tombent pas dans le piège. La personne derrière ce profil est une arnaqueuse qui fait des précommandes de vêtements en ligne avec livraison. Ma copine lui a commandé une robe via son groupe WhatsApp géré par ces deux numéros 6XX XXX XXX et 6XX XXX XXX. Elle a commandé des robes le 26 septembre et a payé comptant, sans savoir que c'étaient des arnaqueurs. Aujourd'hui, mardi, ils l'ont retirée du groupe et bloquée partout. Nous n'avons pas d'argent pour aller porter plainte à la police et nous croyons que le karma les rattrapera. S'il vous plaît, publiez-le pour prévenir les autres.",
    },
    "A-601a9ea5": {"en": "Hello dear friend! Please send me 30,000 FCFA urgently."},
    "R-68286ca8": {"fr": "Témoin : des groupes sur WhatsApp et d'autres applications, intitulés « # SPÉCIALISTE DE L'AMOUR - ANTIDOTE À VOTRE VIE DE CÉLIBATAIRE # », prétendent faire des rencontres en ligne. La plupart des membres sont les organisateurs eux-mêmes, avec plusieurs numéros et les photos d'autres personnes. Après avoir « mis en relation » une femme, l'un d'eux lui rend visite, filme en secret des moments intimes, vole chez elle, puis se sert de la vidéo pour lui extorquer de l'argent.\nL'administrateur du groupe, numéro 6XX XXX XXX, publie : Si vous rejoignez le groupe pour la première fois, envoyez-moi votre photo, nom, âge, lieu et profession\nAdministrateur : Ajoutez des membres et je vous mets en relation\nAdministrateur : Si vous êtes célibataire et cherchez une vraie relation, écrivez-moi maintenant\nAdministrateur : Ajoutez encore 200 membres et je vous mets en relation, si vous ne pouvez pas payer la mise en relation\nAdministrateur : N'écrivez à aucune dame ici sans l'autorisation de l'administrateur ; vous devez passer par une vérification avant d'être mis en relation. Nous ne publions pas votre photo sans votre permission, mais nous devons garder les photos pour des raisons de sécurité."},
    "R-85a3d9fd": {"fr": "Ces gens m'ont appelé en disant qu'ils étaient des combattants « amba », que quelqu'un leur avait donné mon nom et ma photo en disant que je suis un « black leg » qui ne soutient pas leur combat. Ils ont dit qu'ils me trouvaient quelqu'un de bien, sinon ils seraient déjà venus contre moi et ma famille, et que je devais leur envoyer de l'argent en soutien. J'ai dit que je suis étudiant et que je n'ai pas d'argent ; ils ont commencé à menacer de venir me chercher si je n'envoyais rien, en demandant 100 000 F"},
}

# the hand-written part: how it starts, why it works, red flags, what to do
S = {
    "momo_reversal": {
        "en": {"name": "Fake Mobile Money credit, \"sent by mistake\"",
               "starts": "An SMS that looks like a Mobile Money credit arrives. Then a call or message: \"I sent money to your number by mistake, please send it back.\" Sometimes a crying voice talks about a sick child.",
               "why": "The SMS copies the operator's layout, amounts and fees. The story is urgent and kind people want to help. Returning money feels honest.",
               "flags": ["The credit SMS came from a normal phone number, not from the operator.", "Your real balance did not go up.", "They push you to send it back fast, to a personal number.", "They ask you to type a code or PIN to \"reverse\" it."],
               "todo": ["Dial your balance code yourself: *126# for MTN, #150# for Orange.", "If the money is not in your balance, it never came. Send nothing.", "If a real mistake happened, the operator reverses it. Never send money back yourself."]},
        "fr": {"name": "Faux crédit Mobile Money, « envoyé par erreur »",
               "starts": "Un SMS qui ressemble à un crédit Mobile Money arrive. Puis un appel ou un message : « J'ai envoyé de l'argent sur votre numéro par erreur, renvoyez-le s'il vous plaît. » Parfois une voix en pleurs parle d'un enfant malade.",
               "why": "Le SMS copie la présentation de l'opérateur, les montants et les frais. L'histoire est urgente et les gens gentils veulent aider. Rendre l'argent semble honnête.",
               "flags": ["Le SMS de crédit vient d'un numéro ordinaire, pas de l'opérateur.", "Votre vrai solde n'a pas augmenté.", "On vous presse de renvoyer vite, vers un numéro personnel.", "On vous demande de taper un code ou un PIN pour « annuler »."],
               "todo": ["Composez vous-même le code du solde : *126# chez MTN, #150# chez Orange.", "Si l'argent n'est pas dans votre solde, il n'est jamais arrivé. N'envoyez rien.", "Si une vraie erreur a eu lieu, l'opérateur l'annule. Ne renvoyez jamais l'argent vous-même."]},
    },
    "code_theft": {
        "en": {"name": "Account takeover and code theft",
               "starts": "Someone says they are an agent, from MTN or Orange support, or that your account will be blocked. They ask for a code sent to your phone, your PIN, or to \"confirm here\".",
               "why": "The code really does arrive from the operator, so the request feels official. Fear of a blocked account or the promise of higher commissions makes people act fast.",
               "flags": ["Anyone asking for a PIN, OTP or a code you received.", "\"Your account will be blocked\" with a deadline.", "A caller who wants you to write down personal details and send a photo.", "Someone holding your social media account and asking you to pay to get it back."],
               "todo": ["Never share a PIN or code, even with someone who says they are from the operator. The operator never asks for it.", "Hang up and call the operator's official number yourself.", "If you already gave a code, change your PIN at once and tell the operator.", "Never pay someone who holds your account. Use the platform's own recovery steps."]},
        "fr": {"name": "Vol de compte et de code",
               "starts": "Quelqu'un dit être un agent, le service client MTN ou Orange, ou que votre compte va être bloqué. Il demande un code reçu sur votre téléphone, votre PIN, ou de « confirmer ici ».",
               "why": "Le code arrive vraiment de l'opérateur, donc la demande semble officielle. La peur d'un compte bloqué ou la promesse de meilleures commissions pousse à agir vite.",
               "flags": ["Toute personne qui demande un PIN, un code OTP ou un code reçu.", "« Votre compte sera bloqué » avec une date limite.", "Un appelant qui veut que vous écriviez vos informations et envoyiez une photo.", "Quelqu'un qui tient votre compte de réseau social et demande de payer pour le rendre."],
               "todo": ["Ne donnez jamais un PIN ou un code, même à quelqu'un qui dit venir de l'opérateur. L'opérateur ne le demande jamais.", "Raccrochez et appelez vous-même le numéro officiel de l'opérateur.", "Si vous avez déjà donné un code, changez votre PIN tout de suite et prévenez l'opérateur.", "Ne payez jamais celui qui tient votre compte. Passez par la récupération officielle de la plateforme."]},
    },
    "fake_prize": {
        "en": {"name": "Fake prize, promo or free data",
               "starts": "\"Congratulations!\" A brand (MTN, Orange Money, a supermarket, a drinks company) is said to celebrate an anniversary or a holiday. Fill a survey, confirm your number or call a number to collect a prize, cash or free data.",
               "why": "The brands are real and people know them. The gift sounds small enough to be true, and friends share the post, which makes it look checked.",
               "flags": ["A prize for a draw you never entered.", "A survey or link to \"claim\" money or data.", "You must call a personal number or pay a fee to collect.", "\"I got mine\" from a stranger or a shared post."],
               "todo": ["Check the brand's official page or call its official number yourself.", "Do not click the link and do not enter your number or code.", "Never pay to receive a prize."]},
        "fr": {"name": "Faux gain, fausse promo ou internet gratuit",
               "starts": "« Félicitations ! » Une marque (MTN, Orange Money, un supermarché, une brasserie) fêterait un anniversaire ou une fête. Remplissez un sondage, confirmez votre numéro ou appelez un numéro pour recevoir un lot, de l'argent ou des données gratuites.",
               "why": "Les marques sont vraies et connues. Le cadeau paraît assez petit pour être vrai, et les amis partagent la publication, ce qui la fait paraître vérifiée.",
               "flags": ["Un gain pour un tirage auquel vous n'avez pas participé.", "Un sondage ou un lien pour « réclamer » de l'argent ou des données.", "Il faut appeler un numéro personnel ou payer des frais pour retirer.", "« J'ai reçu le mien » d'un inconnu ou d'une publication partagée."],
               "todo": ["Vérifiez sur la page officielle de la marque ou appelez vous-même son numéro officiel.", "Ne cliquez pas sur le lien et n'entrez ni votre numéro ni un code.", "Ne payez jamais pour recevoir un gain."]},
    },
    "fake_job": {
        "en": {"name": "Fake job or paid internship",
               "starts": "A post says a known company (a port, an airport, a supermarket, a brewery, an oil company, a UN agency) is recruiting hundreds of young people. Send your file by WhatsApp, or pay a small registration fee.",
               "why": "Many young people are looking for work. The company names are real, the numbers of posts are precise, and the post is shared from group to group.",
               "flags": ["A fee to register, open a file or book a training.", "Applications by WhatsApp or a personal number, not the company's site.", "Very large numbers of posts, any town, few requirements.", "No reference you can find on the company's own site or page."],
               "todo": ["Look for the offer on the company's official website or page.", "Never pay to apply for a job.", "Do not send copies of your ID card or diplomas to a WhatsApp number."]},
        "fr": {"name": "Faux emploi ou faux stage rémunéré",
               "starts": "Une publication annonce qu'une entreprise connue (un port, un aéroport, un supermarché, une brasserie, une société pétrolière, une agence de l'ONU) recrute des centaines de jeunes. Envoyez votre dossier sur WhatsApp, ou payez de petits frais d'inscription.",
               "why": "Beaucoup de jeunes cherchent du travail. Les noms d'entreprise sont vrais, le nombre de postes est précis, et la publication circule de groupe en groupe.",
               "flags": ["Des frais pour s'inscrire, ouvrir un dossier ou réserver une formation.", "Candidature par WhatsApp ou un numéro personnel, pas sur le site de l'entreprise.", "Un très grand nombre de postes, toutes les villes, peu de conditions.", "Aucune trace de l'offre sur le site ou la page officielle de l'entreprise."],
               "todo": ["Cherchez l'offre sur le site ou la page officielle de l'entreprise.", "Ne payez jamais pour postuler à un emploi.", "N'envoyez pas de copie de votre CNI ou de vos diplômes à un numéro WhatsApp."]},
    },
    "gov_handout": {
        "en": {"name": "Fake government recruitment, grant or handout",
               "starts": "A post says the Head of State or a ministry (Public Service, Labour, SMEs) is recruiting thousands of young people, opening a concours, or giving a grant, free data or money to every citizen. Click to check your name or to apply.",
               "why": "It uses the names of real ministries and of the President, often near elections, school opening or holidays. It feels like a public notice, and people fear missing out.",
               "flags": ["A grant or recruitment shared only on social media or WhatsApp.", "A link that is not a government website.", "\"Check if your name is on the list\" or \"I just received mine\".", "Any fee to register or to receive the money."],
               "todo": ["Look for the notice on the ministry's official website or in the official press.", "Do not click and do not give your ID number, phone number or code.", "Public recruitment and grants never ask you to pay a stranger."]},
        "fr": {"name": "Faux recrutement public, fausse subvention ou fausse aide",
               "starts": "Une publication annonce que le Chef de l'État ou un ministère (Fonction publique, Travail, PME) recrute des milliers de jeunes, ouvre un concours, ou donne une subvention, des données gratuites ou de l'argent à chaque citoyen. Cliquez pour voir votre nom ou postuler.",
               "why": "Elle utilise les noms de vrais ministères et du Président, souvent près des élections, de la rentrée ou des fêtes. Cela ressemble à un communiqué officiel, et on a peur de rater sa chance.",
               "flags": ["Une subvention ou un recrutement diffusé seulement sur les réseaux sociaux ou WhatsApp.", "Un lien qui n'est pas un site du gouvernement.", "« Vérifiez si votre nom est sur la liste » ou « je viens de recevoir le mien ».", "Des frais pour s'inscrire ou pour recevoir l'argent."],
               "todo": ["Cherchez le communiqué sur le site officiel du ministère ou dans la presse officielle.", "Ne cliquez pas et ne donnez ni votre numéro de CNI, ni votre numéro de téléphone, ni un code.", "Les recrutements et aides publics ne demandent jamais de payer un inconnu."]},
    },
    "investment": {
        "en": {"name": "Investment, money doubling and crypto",
               "starts": "\"Send 30,000 and get 60,000 before noon.\" Or a Telegram or WhatsApp group sells \"products\" or mining machines with a fixed daily income and referral bonuses.",
               "why": "The first small payouts can be real, paid with newer people's money. The tables of returns look serious, and friends who joined bring you in for the referral bonus.",
               "flags": ["Guaranteed daily returns or money doubled in hours.", "Bonuses for bringing in new members.", "After you pay, they ask for \"one more fee\" to release your money.", "Deposits through Mobile Money to personal numbers."],
               "todo": ["Do not send more money to get back money already sent.", "Treat any guaranteed high return as a scam.", "Keep the screenshots and numbers, and report them."]},
        "fr": {"name": "Investissement, argent doublé et crypto",
               "starts": "« Envoie 30 000 et reçois 60 000 avant midi. » Ou un groupe Telegram ou WhatsApp vend des « produits » ou des machines de minage avec un revenu journalier fixe et des bonus de parrainage.",
               "why": "Les premiers petits gains peuvent être réels, payés avec l'argent des nouveaux. Les tableaux de rendement ont l'air sérieux, et des amis déjà inscrits vous font entrer pour le bonus de parrainage.",
               "flags": ["Un rendement journalier garanti ou de l'argent doublé en quelques heures.", "Des bonus pour faire entrer de nouveaux membres.", "Après votre paiement, on demande « encore des frais » pour libérer votre argent.", "Des dépôts par Mobile Money vers des numéros personnels."],
               "todo": ["N'envoyez pas plus d'argent pour récupérer l'argent déjà envoyé.", "Tout gros rendement garanti est une arnaque.", "Gardez les captures et les numéros, et signalez-les."]},
    },
    "pay_first": {
        "en": {"name": "Pay a fee first: loans, goods and funds",
               "starts": "You are promised a loan, a gift of goods or a large transfer from a \"foundation\". First you must pay a small amount: an application fee, transport, or a release fee.",
               "why": "The fee is small next to what is promised, so it feels like a safe bet. A fake credit message or a kind story makes the promise look real.",
               "flags": ["You must pay before you receive anything.", "A large sum from a foundation or a stranger you never asked.", "Goods \"from Nigeria\" or abroad, with transport to pay.", "A loan app that charges an application fee upfront."],
               "todo": ["Never pay to receive money, a loan or a gift.", "Check your real balance with *126# (MTN) or #150# (Orange).", "Use only loan services you can verify, and never pay a fee to a personal number."]},
        "fr": {"name": "Payer d'abord : prêts, marchandises et fonds",
               "starts": "On vous promet un prêt, des marchandises en cadeau ou un gros virement d'une « fondation ». Il faut d'abord payer un petit montant : frais de dossier, transport ou frais de déblocage.",
               "why": "Les frais sont petits à côté de la promesse, alors le risque paraît faible. Un faux message de crédit ou une belle histoire rend la promesse crédible.",
               "flags": ["Il faut payer avant de recevoir quoi que ce soit.", "Une grosse somme d'une fondation ou d'un inconnu que vous n'avez rien demandé.", "Des marchandises « du Nigeria » ou de l'étranger, avec un transport à payer.", "Une application de prêt qui fait payer des frais de dossier d'avance."],
               "todo": ["Ne payez jamais pour recevoir de l'argent, un prêt ou un cadeau.", "Vérifiez votre vrai solde avec *126# (MTN) ou #150# (Orange).", "Utilisez seulement des services de prêt vérifiables, et ne payez jamais de frais à un numéro personnel."]},
    },
    "fake_seller": {
        "en": {"name": "Fake seller online",
               "starts": "A seller on Facebook Marketplace or a WhatsApp group offers phones, power banks, clothes or even a WhatsApp channel. They ask you to pay first, sometimes with a video call \"with the driver\".",
               "why": "Prices are good and the seller looks busy and real. A video call or a group full of buyers builds trust.",
               "flags": ["Full payment before you see the item.", "The seller is in another town and \"the driver\" is ready.", "Pressure to pay now before the item is gone.", "The group or seller blocks people who complain."],
               "todo": ["Pay on delivery, after you see the item, when you can.", "Meet in a public place for hand-to-hand sales.", "Search the seller's number and name for complaints before paying."]},
        "fr": {"name": "Faux vendeur en ligne",
               "starts": "Un vendeur sur Facebook Marketplace ou dans un groupe WhatsApp propose des téléphones, des batteries externes, des vêtements ou même une chaîne WhatsApp. Il demande de payer d'abord, parfois avec un appel vidéo « avec le chauffeur ».",
               "why": "Les prix sont bons et le vendeur paraît actif et réel. Un appel vidéo ou un groupe plein d'acheteurs crée la confiance.",
               "flags": ["Paiement complet avant de voir l'article.", "Le vendeur est dans une autre ville et « le chauffeur » est prêt.", "On vous presse de payer avant que l'article parte.", "Le groupe ou le vendeur bloque ceux qui se plaignent."],
               "todo": ["Payez à la livraison, après avoir vu l'article, quand c'est possible.", "Pour une remise en main propre, rencontrez-vous dans un lieu public.", "Cherchez le numéro et le nom du vendeur pour voir s'il y a des plaintes avant de payer."]},
    },
    "friend_request": {
        "en": {"name": "A friend or contact asks for money",
               "starts": "\"Dear friend, please send me 30,000 urgently.\" Or a contact abroad asks you to pay a local tailor or seller now, promising to pay you back tomorrow.",
               "why": "It comes from a name you know, or from someone who built a friendly chat over days. Helping a friend feels normal.",
               "flags": ["An urgent request with no clear reason.", "A new number, or a known account writing in an unusual way.", "\"Pay now, I will refund you tomorrow.\"", "Money to go to a third person you do not know."],
               "todo": ["Call the person on the number you already had, and talk to them.", "Ask a question only the real person can answer.", "Do not pay a third person on behalf of someone you cannot reach."]},
        "fr": {"name": "Un ami ou un contact demande de l'argent",
               "starts": "« Cher ami, envoie-moi urgemment 30 000. » Ou un contact à l'étranger vous demande de payer tout de suite un tailleur ou un vendeur local, en promettant de vous rembourser demain.",
               "why": "Cela vient d'un nom que vous connaissez, ou de quelqu'un qui a créé une conversation amicale pendant des jours. Aider un ami semble normal.",
               "flags": ["Une demande urgente sans raison claire.", "Un nouveau numéro, ou un compte connu qui écrit de façon inhabituelle.", "« Paie maintenant, je te rembourse demain. »", "L'argent doit aller à une tierce personne que vous ne connaissez pas."],
               "todo": ["Appelez la personne sur le numéro que vous aviez déjà, et parlez-lui.", "Posez une question que seule la vraie personne peut répondre.", "Ne payez pas une tierce personne pour quelqu'un que vous ne pouvez pas joindre."]},
    },
    "romance": {
        "en": {"name": "Romance and dating groups",
               "starts": "A WhatsApp group promises to find you a partner. The admin asks for your photo, name, age, town and job, and asks you to add members or pay to be \"linked up\".",
               "why": "Loneliness is real and the group looks busy. In fact many members are the organisers with several numbers and stolen photos.",
               "flags": ["You must send photos and personal details to join.", "You must pay or add many members to be matched.", "The admin controls who talks to whom.", "Pressure to meet fast, or requests for private videos."],
               "todo": ["Do not send intimate photos or videos.", "Meet only in public places, and tell a friend where you are.", "If someone threatens to share images, do not pay. Keep the evidence and report it."]},
        "fr": {"name": "Groupes de rencontre et arnaque sentimentale",
               "starts": "Un groupe WhatsApp promet de vous trouver un partenaire. L'administrateur demande votre photo, nom, âge, ville et métier, et vous demande d'ajouter des membres ou de payer pour être « mis en relation ».",
               "why": "La solitude est réelle et le groupe paraît actif. En fait, beaucoup de membres sont les organisateurs, avec plusieurs numéros et des photos volées.",
               "flags": ["Il faut envoyer photos et informations personnelles pour entrer.", "Il faut payer ou ajouter beaucoup de membres pour être mis en relation.", "L'administrateur contrôle qui parle à qui.", "On vous presse de vous voir vite, ou on demande des vidéos privées."],
               "todo": ["N'envoyez pas de photos ou vidéos intimes.", "Rencontrez-vous seulement dans des lieux publics, et dites à un proche où vous êtes.", "Si quelqu'un menace de diffuser des images, ne payez pas. Gardez les preuves et signalez-le."]},
    },
    "threat": {
        "en": {"name": "Threats and extortion",
               "starts": "A caller says they are fighters, police or another group with power. Someone \"gave them your name\". Pay for \"support\" or they will come for you or your family.",
               "why": "Fear stops people from thinking. The caller sounds like they know you, and in some areas the threat feels real.",
               "flags": ["Threats against you or your family unless you pay.", "\"Someone gave us your name and photo.\"", "Payment by Mobile Money to a personal number.", "A demand to keep it secret."],
               "todo": ["Do not pay. Paying often brings more demands.", "Keep the number and any messages, and tell people you trust.", "Report it to the police or gendarmerie in person if you can."]},
        "fr": {"name": "Menaces et extorsion",
               "starts": "Un appelant dit être un combattant, un policier ou un autre groupe puissant. Quelqu'un leur « a donné votre nom ». Payez un « soutien » ou ils viendront vous chercher, vous ou votre famille.",
               "why": "La peur empêche de réfléchir. L'appelant semble vous connaître, et dans certaines zones la menace paraît réelle.",
               "flags": ["Des menaces contre vous ou votre famille si vous ne payez pas.", "« Quelqu'un nous a donné votre nom et votre photo. »", "Paiement par Mobile Money vers un numéro personnel.", "On exige que vous gardiez le secret."],
               "todo": ["Ne payez pas. Payer amène souvent d'autres demandes.", "Gardez le numéro et les messages, et parlez-en à des personnes de confiance.", "Signalez-le à la police ou à la gendarmerie en personne si vous le pouvez."]},
    },
}

PLACEHOLDER = {
    "NAME": ("[name]", "[nom]"), "TXN_ID": ("[transaction ID]", "[ID de transaction]"), "ACCOUNT": ("[account]", "[compte]"),
}
TOKEN = re.compile(r"\[([A-Z_]+)(?::([^\]]*))?\]")
PHONE = re.compile(r"(?:\+\s?237[\s.-]?)?(?<!\d)6(?:[\s.-]?\d){8}(?!\d)")
LINK = re.compile(r"(?:h(?:xx|tt)ps?://)?[^\s\"'<>]*\[\.\][^\s\"'<>]*")


def anonymise(text: str, lang: str) -> str:
    fr = lang == "fr"

    def tok(m):
        kind, arg = m.group(1), m.group(2) or ""
        if kind == "PHONE":
            return "+XX XXX XXX XXX" if arg.startswith("intl") else "6XX XXX XXX"
        if kind in PLACEHOLDER:
            return PLACEHOLDER[kind][1 if fr else 0]
        return "[...]"

    text = TOKEN.sub(tok, text)
    text = LINK.sub("[lien]" if fr else "[link]", text)
    text = PHONE.sub("6XX XXX XXX", text)
    return text.strip()


LEAKS = [
    ("8 or more digits in a row", re.compile(r"\d{8,}")),
    ("a +237 number", re.compile(r"\+\s?237")),
    ("a Cameroon mobile number", re.compile(r"(?<!\d)6(?:[\s.-]?\d){8}(?!\d)")),
    ("a raw data token", re.compile(r"\[(?:PHONE|NAME|TXN_ID|ACCOUNT|CREDEN)[^\]]*\]")),
    ("a live or defanged link", re.compile(r"https?://\S|hxxps?://|\[\.\]")),
]


def check_anonymised(obj) -> list:
    found = []

    def walk(x, path):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, f"{path}.{k}")
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")
        elif isinstance(x, str):
            for what, rx in LEAKS:
                for m in rx.finditer(x):
                    found.append(f"{path}: {what}: {m.group(0)!r}")

    walk(obj, "$")
    return found


def _fr_typeset(o, french=False):
    """Every French string gets the non-breaking space before : ; ? ! that the site's own text already has."""
    if isinstance(o, dict):
        return {k: _fr_typeset(v, french or k == "fr") for k, v in o.items()}
    if isinstance(o, list):
        return [_fr_typeset(v, french) for v in o]
    return typeset_fr(o) if french and isinstance(o, str) else o


def load_asks(con) -> dict:
    """Record id -> the codes of what the person was asked to do, one per code, from the two detail tables.
    A report with multi_scam set lists several scams the person has met, so its asks belong to no single scheme."""
    asks = {}
    for path, col, keep in ((REPORTS, "caller_asked", "NOT coalesce(multi_scam, false)"), (ALERTS, "requested_actions", "true")):
        for rid, codes in con.execute(f"SELECT id, {col} FROM read_parquet(?) WHERE {keep}", [str(path)]).fetchall():
            kept = sorted({c for c in codes or [] if c and c not in NOT_AN_ASK})
            if kept:
                asks[rid] = kept
    return asks


def check_ask_labels(codes) -> list:
    """Every ask code shown on the page needs a label in both languages, or the page would print the raw code."""
    missing = []
    for lang in ("en", "fr"):
        words = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))
        missing += [f"{lang}.json: lib_ask_{c}" for c in sorted(codes) if f"lib_ask_{c}" not in words]
    return missing


def main():
    con = duckdb.connect()
    asks_of = load_asks(con)
    rows = [dict(zip(["id", "text", "scam_types", "language", "channel", "text_type", "origin"], r)) for r in con.execute(
        "SELECT id, text, scam_types, language, channel, text_type, origin FROM read_parquet(?) WHERE label = 'scam' AND origin <> 'example' ORDER BY id",
        [str(SRC)]).fetchall()]
    total_labelled = con.execute("SELECT count(*) FROM read_parquet(?) WHERE origin <> 'example'", [str(SRC)]).fetchone()[0]
    by_id = {r["id"]: r for r in rows}
    placed = {r["id"]: scheme_of(r) for r in rows}
    counts = Counter(placed.values())
    missing = set(ORDER) - set(S)
    if missing or set(counts) - set(ORDER):
        raise SystemExit(f"scheme list out of step: {missing or set(counts) - set(ORDER)}")

    schemes = []
    for key in ORDER:
        examples = []
        for eid in EXAMPLES[key]:
            r = by_id.get(eid)
            if r is None:
                print(f"warning: example {eid} is no longer in the data, skipped", file=sys.stderr)
                continue
            if placed[eid] != key:
                raise SystemExit(f"example {eid} sits in {placed[eid]}, not {key}")
            lang = r["language"] or "en"
            # record ids are left out of the output: some are 8 plain digits and would trip the leak check
            ex = {"lang": lang, "channel": r["channel"], "kind": r["text_type"],
                  "text": anonymise(r["text"], lang), "translation": TRANSLATIONS.get(eid, {})}
            for want in ("en", "fr"):
                if want != lang and want not in ex["translation"]:
                    raise SystemExit(f"example {eid} ({lang}) needs a {want} translation")
            examples.append(ex)
        # where the messages in this scheme reached people, from the channel field of every placed message
        channels = Counter(by_id[i]["channel"] or "unknown" for i, k in placed.items() if k == key)
        # what they asked for, from the same placed messages: only those whose record says what was asked
        with_asks = [i for i, k in placed.items() if k == key and i in asks_of]
        asks = Counter(c for i in with_asks for c in asks_of[i])
        schemes.append({"key": key, "count": counts.get(key, 0),
                        "channels": [{"channel": c, "count": n} for c, n in sorted(channels.items(), key=lambda x: (-x[1], x[0]))],
                        "asks_from": len(with_asks),
                        "asks": [{"ask": c, "count": n} for c, n in sorted(asks.items(), key=lambda x: (-x[1], x[0]))[:TOP_ASKS]],
                        "en": S[key]["en"], "fr": S[key]["fr"], "examples": examples})

    unlabelled = check_ask_labels({a["ask"] for s in schemes for a in s["asks"]})
    if unlabelled:
        raise SystemExit("ask codes with no label: " + ", ".join(unlabelled))

    out = {
        "generated": datetime.date.today().isoformat(),
        "source": "Stop Arnaque 237 labelled messages (data/sample/messages.parquet)",
        "labelled_messages": total_labelled,
        "scam_messages": len(rows),
        "retold_accounts": sum(1 for r in rows if r["text_type"] == "retold"),
        "note": "Each scam message is counted in one scheme only. Examples are real messages with numbers, names and links removed.",
        "schemes": schemes,
    }
    out["schemes"] = [_fr_typeset(x) for x in schemes]
    leaks = check_anonymised(out)
    if leaks:
        print("ANONYMISATION CHECK FAILED:", file=sys.stderr)
        for x in leaks:
            print("  " + x, file=sys.stderr)
        raise SystemExit(1)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    n_ex = sum(len(s["examples"]) for s in schemes)
    print(f"{len(rows)} scam messages of {total_labelled} labelled -> {len(schemes)} schemes, {n_ex} examples")
    for s in schemes:
        asked = ", ".join(f"{a['ask']} {a['count']}" for a in s["asks"]) or "none recorded"
        print(f"  {s['count']:3d}  {s['key']:15s} {s['en']['name']}  [asks from {s['asks_from']}: {asked}]")
    print("anonymisation check: passed (no 8+ digit run, no +237, no mobile number, no raw token, no link)")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
