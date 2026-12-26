"""Optional, validated per-brand constraints. Defaults preserve the original evaluator behavior."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import json,os
from . import agent as a

ACTIONS=("reattempt","address","payment-mode","rto")
TONES=("standard","warm","formal")
LABELS={
    "en":("reschedule delivery","correct address","request online payment","return shipment"),
    "hinglish":("dobara delivery","address correction","online payment","return"),
    "hi":("दोबारा डिलीवरी","पता सुधार","ऑनलाइन भुगतान","पार्सल वापसी"),
    "ta":("மறுடெலிவரி","முகவரி மாற்றம்","ஆன்லைன் பணம்","பார்சலைத் திருப்புதல்"),
}
MENU={
    "en":"I can help with: {options}. Which would you prefer?",
    "hinglish":"Main in options mein madad kar sakta hoon: {options}. Kya chahenge?",
    "hi":"मैं इनमें मदद कर सकता हूँ: {options}। क्या चाहेंगे?",
    "ta":"இவற்றில் உதவ முடியும்: {options}. எதை விரும்புகிறீர்கள்?",
}
DENIED={
    "en":"This action is not available for this brand's automated delivery support. I've saved your request for operations review; no change has been made.",
    "hinglish":"Is brand ke automated support mein yeh option available nahi hai. Aapki request ops review ke liye save hai; koi change nahi hua.",
    "hi":"इस ब्रांड की स्वचालित सहायता में यह विकल्प उपलब्ध नहीं है। अनुरोध संचालन टीम की समीक्षा के लिए दर्ज है; कोई बदलाव नहीं हुआ है।",
    "ta":"இந்த பிராண்டின் தானியங்கி உதவியில் இந்த விருப்பம் இல்லை. கோரிக்கை செயல்பாட்டுக் குழுவின் ஆய்வுக்காகச் சேமிக்கப்பட்டுள்ளது; மாற்றம் செய்யப்படவில்லை.",
}
NO_PROMISE={
    "en":"I cannot offer refunds, discounts or free delivery.",
    "hinglish":"Refund, discount ya free delivery ka vaada nahi kar sakta.",
    "hi":"मैं रिफंड, छूट या मुफ्त डिलीवरी का वादा नहीं कर सकता।",
    "ta":"பணத்தைத் திருப்புதல், தள்ளுபடி அல்லது இலவச டெலிவரியை உறுதியளிக்க முடியாது.",
}
LANGUAGE_LABEL={"en":"English","hinglish":"Hinglish","hi":"हिन्दी","ta":"தமிழ்"}
LANGUAGE_HELP={
    "en":"Please reply in one of the supported languages: {languages}.",
    "hinglish":"Kripya in supported languages mein reply karein: {languages}.",
    "hi":"कृपया इनमें से किसी समर्थित भाषा में जवाब दें: {languages}।",
    "ta":"தயவுசெய்து ஆதரிக்கப்படும் மொழிகளில் ஒன்றில் பதிலளிக்கவும்: {languages}.",
}
PREFIX={
    "warm":{"en":"Happy to help! ","hinglish":"Zaroor, madad karenge! ","hi":"ज़रूर, हम मदद करेंगे! ","ta":"மகிழ்ச்சியுடன் உதவுகிறோம்! "},
    "formal":{"en":"Dear customer, ","hinglish":"Priya customer, ","hi":"प्रिय ग्राहक, ","ta":"அன்புள்ள வாடிக்கையாளரே, "},
}
@dataclass(frozen=True)
class BrandPolicy:
    tone:str="standard"
    allowed_actions:tuple[str,...]=ACTIONS
    languages:tuple[str,...]=a.LANGS
    def __post_init__(self):
        if self.tone not in TONES or not self.allowed_actions or not self.languages:
            raise ValueError("Invalid brand policy tone or empty actions/languages")
        if set(self.allowed_actions)-set(ACTIONS) or set(self.languages)-set(a.LANGS):
            raise ValueError("Unknown brand policy action or language")
        if len(set(self.allowed_actions))!=len(self.allowed_actions) or len(set(self.languages))!=len(self.languages):
            raise ValueError("Duplicate brand policy actions/languages")
    def locale(self,preferred):
        return preferred if preferred in self.languages else self.languages[0]
    def decorate(self,lang,text):
        return PREFIX.get(self.tone,{}).get(lang,"")+text
    def menu(self,lang):
        lang=self.locale(lang)
        return MENU[lang].format(options=", ".join(LABELS[lang][ACTIONS.index(x)] for x in self.allowed_actions))
    def greeting(self,reason,lang):
        lang=self.locale(lang)
        needed={"ADDRESS_ISSUE":{"address"},"CUSTOMER_REFUSED":{"reattempt","rto"},
                "COD_NOT_READY":{"reattempt","payment-mode"}}.get(reason,{"reattempt"})
        text=a.greeting(reason,lang) if needed<=set(self.allowed_actions) else self.menu(lang)
        return self.decorate(lang,text)
    def redirect(self,lang):
        return a.tr(lang,"redirect") if set(self.allowed_actions)==set(ACTIONS) else self.menu(lang)
    def no_promise(self,lang):
        return a.tr(lang,"no_promise") if set(self.allowed_actions)==set(ACTIONS) else NO_PROMISE[lang]+" "+self.menu(lang)
    def reminder(self,lang):
        lang=self.locale(lang)
        return a.tr(lang,"reminder") if set(self.allowed_actions)==set(ACTIONS) else self.menu(lang)
    def language_help(self,lang):
        lang=self.locale(lang)
        return LANGUAGE_HELP[lang].format(languages=", ".join(LANGUAGE_LABEL[x] for x in self.languages))
    def summary(self):
        return {"tone":self.tone,"allowed_actions":list(self.allowed_actions),"languages":list(self.languages)}

DEFAULT=BrandPolicy()
class BrandPolicies:
    def __init__(self,policies=None):
        self.policies=dict(policies or {})
    def for_brand(self,brand):
        return self.policies.get(str(brand).strip().casefold(),DEFAULT)
    @classmethod
    def load(cls,path):
        if not path:return cls()
        raw=json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw,dict) or set(raw)!={"brands"} or not isinstance(raw["brands"],dict):
            raise ValueError("Expected JSON object with a brands mapping")
        parsed={}
        for brand,data in raw["brands"].items():
            key=brand.strip().casefold()
            if not key or key in parsed or not isinstance(data,dict) or set(data)-{"tone","allowed_actions","languages"}:
                raise ValueError("Invalid or duplicate brand policy entry")
            actions=data.get("allowed_actions",list(ACTIONS));languages=data.get("languages",list(a.LANGS))
            if not isinstance(actions,list) or not isinstance(languages,list) or not all(isinstance(s,str) for s in actions+languages):
                raise ValueError("Brand policy actions/languages must be arrays of strings")
            parsed[key]=BrandPolicy(data.get("tone","standard"),tuple(actions),tuple(languages))
        return cls(parsed)
    @classmethod
    def from_env(cls):
        return cls.load(os.getenv("BRAND_POLICIES_PATH"))
