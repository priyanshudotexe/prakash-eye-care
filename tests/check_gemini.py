"""Tries sentences against the real Gemini. Run by hand: python -m tests.check_gemini [first] [last]

Waits between sentences, because the free plan allows only a few requests a minute.
"""
import asyncio
import sys
import time

from dotenv import load_dotenv

from app import safety
from app.understanding import Understander, by_rules
from tests.conftest import NOW     # Monday 28 December 2026

CASES = [
    ("opening", "मेरी माँ को साहब से मिलवाना था", {"intent": "opd"}),
    ("opening", "नंबर लगाना है आज शाम का, लग सकता है क्या", {"intent": "opd", "date": "2026-12-28", "part": "evening"}),
    ("opening", "साहब आज बैठेंगे क्या", {"intent": "opd"}),
    ("opening", "मोतिया बनवाना है बाबूजी का", {"intent": "surgery"}),
    ("opening", "हमको दोबारा कब दिखाने आना है", {"intent": "follow_up"}),
    ("opening", "जो कागज़ दिए थे उसमें क्या लिखा है समझा दीजिए", {"intent": "prescription"}),
    ("opening", "किसी आदमी से बात कराइए", {"intent": "person"}),
    ("opening", "खाना बन गया क्या", {"intent": "unknown"}),
    ("menu", "नहीं बस इतना ही था", {"intent": "goodbye"}),
    ("menu", "ड्रॉप डालना भूल गए तो दो बार डाल दें क्या", {"intent": "medicine_question"}),
    ("screen", "नहीं, सब ठीक है", {"answer": "no", "symptom": None}),
    ("screen", "थोड़ा", {"answer": "yes"}),
    ("screen", "आँख में किरकिरी सी लगती है", {"symptom": "symptom"}),
    ("screen", "अखबार पढ़ने में दिक्कत होती है", {"symptom": "symptom"}),
    ("screen", "आँख के सामने पर्दा सा आ गया", {"symptom": "red_flag"}),
    ("screen", "आँख में चूना चला गया", {"symptom": "red_flag"}),
    ("ask_surgery", "पिछले महीने हुआ था", {"answer": "yes"}),
    ("choose", "तीन बजे के आसपास", {"hour": 15}),
    ("choose", "साढ़े दस बजे आ सकती हूँ मैं", {"hour": 10, "minute": 30}),
    ("choose", "बुध को सवेरे", {"date": "2026-12-30", "part": "morning"}),
    ("choose", "जब भी साहब खाली हों", {"any_time": True}),
    ("choose", "दो जनवरी को", {"date": "2027-01-02"}),
    ("confirm", "हाँ कर दीजिए", {"answer": "yes"}),
    ("confirm", "नहीं, चार बजे करिए", {"hour": 16}),
    ("confirm", "पूरे प्रोसेस का समय 3 से 4 घंटे का रहेगा", {"hour": None, "answer": None}),
]


async def main(cases):
    understand, today, right, rules_right, times = Understander(timeout=20), NOW.date(), 0, 0, []
    for state, text, want in cases:
        began = time.time()
        found = await understand(text, state, today)
        times.append(time.time() - began)
        found.symptom = safety.screen(text) or found.symptom    # as in a call
        got, rules = found.model_dump(), by_rules(text, today).model_dump()
        ok = all(got[k] == v for k, v in want.items())
        right += ok
        rules_right += all(rules[k] == v for k, v in want.items())
        print("ok  " if ok else "MISS", f"{times[-1]:.1f}s", state, "|", text, "|",
              "" if ok else {k: got[k] for k in want}, flush=True)
        await asyncio.sleep(max(0, 4.5 - times[-1]))
    times.sort()
    print(f"Gemini {right}/{len(cases)}, keyword rules alone {rules_right}/{len(cases)}, "
          f"typical {times[len(times) // 2]:.1f}s, slowest {times[-1]:.1f}s")


if __name__ == "__main__":
    load_dotenv()
    first, last = (int(a) for a in (sys.argv[1:] + ["0", str(len(CASES))][len(sys.argv) - 1:])[:2])
    asyncio.run(main(CASES[first:last]))
