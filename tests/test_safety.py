import pytest

from app.safety import screen


@pytest.mark.parametrize("text", [
    "अचानक दिखाई नहीं दे रहा", "अचानक दूर का नहीं दिख रहा", "दूर का दिखना बंद हो गया", "dikhai nahi de raha", "nazar chali gayi", "आँख में बहुत तेज़ दर्द है",
    "bahut dard ho raha hai", "aankh mein chot lagi hai", "आँख में चूना चला गया", "मवाद आ रहा है",
    "aankh ke saamne parda aa gaya", "koi dard nahi hai lekin dikhai nahi de raha",
    "नहीं, पर अचानक धुंधला हो गया"])
def test_red_flags(text):
    assert screen(text) == "red_flag"


@pytest.mark.parametrize("text", [
    "aankh mein jalan hai", "आँख लाल है", "थोड़ी खुजली है", "dard nahi ja raha", "dard kam nahi hai",
    "nahi dard hai", "दर्द ठीक नहीं हुआ", "haan taklif hai", "मेरे को दूर का नहीं दिख रहा है", "paas ka kam dikhta hai", "जलान हो रही है", "खुजलि है", "aankh se pani aata hai"])
def test_symptoms(text):
    assert screen(text) == "symptom"


@pytest.mark.parametrize("text", [
    "नहीं", "koi taklif nahi hai", "कोई तकलीफ़ नहीं है", "nahi koi dard nahi", "nahi, dard nahi hai",
    "no pain", "मेरा नाम राम लाल है", "doctor ko dikhana hai", "appointment chahiye"])
def test_no_symptom(text):
    assert screen(text) is None
