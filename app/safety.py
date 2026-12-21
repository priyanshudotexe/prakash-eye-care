"""Symptom screen. Runs on every sentence before anything else.

The word lists are PLACEHOLDERS: the doctor must write and sign off the real ones.
When unsure this errs towards reporting a symptom.
"""
from .words import NO, clauses, wordset

SYMPTOMS = wordset("""
dard दर्द pain jalan jalaan जलन जलान burning chubhan चुभन pricking lali laali लाली redness khujli खुजली
sujan soojan सूजन swelling dhundhla dhundla dhundhli dhundhlapan धुंधला धुंधली धुंधले धुंधलापन blurry blurred
taklif takleef taqleef तकलीफ pareshani परेशानी dikkat दिक्कत keechad kichad कीचड pani paani पानी watering""")
EYE = wordset("aankh ankh aankhen aankhon eye eyes आंख आंखें आंखों")
RED = wordset("lal laal red लाल")
SEE = wordset("dikh dikhai dikhna dikhta dikhti nazar najar roshni vision दिख दिखाई दिखना दिखता दिखती नजर रोशनी")
SEE_BAD = NO | wordset("band kam gayab chali achanak lost loss बंद कम गायब चली अचानक")
# Trouble seeing far or near things is usually about glasses: a consultation, not an emergency.
FAR_NEAR = wordset("door dur paas pas दूर पास")
LOST = wordset("band gayab chali achanak lost loss बंद गायब चली अचानक")
SEVERE = wordset("tez tej bahut bahot zyada jyada asahniya bardasht severe तेज बहुत ज्यादा असहनीय बर्दाश्त")
SUDDEN = wordset("achanak sudden suddenly अचानक")
ALWAYS_RED = wordset("""
chot चोट injury chemical केमिकल acid एसिड tezab तेजाब chuna चूना khoon खून blood bleeding
mawad मवाद pus peep पीप parda पर्दा curtain chamak चमक flash flashes emergency इमरजेंसी ulti उल्टी""")
FILLER = wordset("koi kisi bhi abhi vagairah wagairah कोई किसी भी अभी वगैरह")
ENDING = wordset("hai hain he h ho raha rahi tha है हैं हो रहा रही था")


def _denied(clause: list[str]) -> bool:
    """True only for plain denials such as "koi dard nahi hai".

    "dard kam nahi hai" and "dard nahi ja raha" are not denials.
    """
    if set(clause) & SEE:
        return False
    body = list(clause)
    while body and body[-1] in ENDING:
        body.pop()
    if len(body) >= 2 and body[-1] in NO and body[-2] in SYMPTOMS | FILLER | ALWAYS_RED:
        return True
    if len(clause) == 2 and clause[0] == "no" and clause[1] in SYMPTOMS:
        return True
    return (len(clause) >= 3 and clause[0] in NO and clause[1] in FILLER
            and set(clause[2:]) <= SYMPTOMS | FILLER)


def screen(text: str) -> str | None:
    """Returns "red_flag", "symptom" or None."""
    found = {w for c in clauses(text) if not _denied(c) for w in c}
    symptom = bool(found & SYMPTOMS or (found & EYE and found & RED))
    poor_sight = bool(found & SEE and found & SEE_BAD)
    glasses = poor_sight and found & FAR_NEAR and not found & (LOST | SEVERE | SUDDEN)
    if found & ALWAYS_RED or (poor_sight and not glasses):
        return "red_flag"
    symptom = symptom or bool(glasses)
    if symptom and found & (SEVERE | SUDDEN):
        return "red_flag"
    return "symptom" if symptom else None
