"""Shared text handling for Hindi in Devanagari or Roman letters."""
import re
import unicodedata

# Speech recognition mixes up long and short vowels, so they are treated as the same.
VOWELS = str.maketrans("औौऐैईीऊू", "ओोएेइिउु")
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower()).replace("\u093c", "")
    return unicodedata.normalize("NFC", text).replace("ँ", "ं").translate(DIGITS).translate(VOWELS)


def clauses(text: str) -> list[list[str]]:
    """Split into clauses of words. 'but' starts a new clause."""
    out = []
    for part in re.split(r"[,.;!?।|\n]+", normalise(text)):
        words, current = re.findall(r"[\w\u0900-\u097f]+", part), []
        for w in words:
            if w in {"lekin", "magar", "but", "लेकिन", "मगर", "पर"}:
                out.append(current)
                current = []
            else:
                current.append(w)
        out.append(current)
    return [c for c in out if c]


def words(text: str) -> list[str]:
    return [w for c in clauses(text) for w in c]


def says_name(text: str, name: str) -> bool:
    """True if the name was said, even if it was heard as separate words."""
    said, target = words(text), "".join(words(name))
    return any("".join(said[i:j]) == target for i in range(len(said))
               for j in range(i + 1, min(i + 3, len(said)) + 1))


def wordset(text: str) -> set[str]:
    return set(normalise(text).split())


NO = wordset("nahi nahin nai nhi na no nope नहीं नही ना न galat गलत mat मत")
YES = wordset("haan han haa ha yes हां हा sahi सही theek thik ठीक bilkul बिल्कुल ok okay ji जी")
SURGERY = wordset("operation opration surgery ऑपरेशन आपरेशन सर्जरी motiyabind motiabind मोतियाबिंद cataract")


def yes_no(text: str) -> str | None:
    found = set(words(text))
    no, yes = found & NO, found & (YES - wordset("ji जी"))
    if no and yes:
        return None
    if no:
        return "no"
    return "yes" if yes or found & wordset("ji जी") else None
