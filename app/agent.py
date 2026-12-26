"""Starter deterministic language/intent layer. No external LLM calls or PII disclosure."""
from __future__ import annotations
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
import re

IST = ZoneInfo("Asia/Kolkata")
LANGS = ("en","hinglish","hi","ta")
TEXT = {
"en": {
 "schedule":"Your delivery attempt was unsuccessful. What date and time slot (morning, afternoon or evening) works for you?",
 "address":"We couldn't deliver because of the address. Please share your complete house/flat address, landmark and six-digit pincode.",
 "refused":"Your delivery was refused. Do you recognize this order? Would you like another attempt or to return it?",
 "cod":"Your delivery couldn't be completed due to cash payment. Would you prefer online payment or another delivery attempt?",
 "date":"Please tell me a delivery date within the next three days and a morning, afternoon or evening slot.",
 "invalid_date":"That date isn't available. Delivery can be scheduled today through three days ahead, except Sunday. Please choose another date and slot.",
 "invalid_pin":"That pincode is not serviceable. Please provide a correct six-digit pincode.",
 "confirm":"Please confirm: {summary}. Reply yes to confirm or no to change.",
 "prepaid":"request an online payment link from Dellivery", "rto":"return this shipment to the sender",
 "scheduled":"Your re-attempt has been scheduled for {date}, {slot}. Thank you.",
 "updated":"Your address has been updated in the delivery system. Thank you.",
 "payment":"Dellivery has initiated online payment and generated a payment link. Payment is not yet confirmed.",
 "returned":"Your return request has been recorded. Thank you.",
 "stop":"You have opted out. We will not send further messages.",
 "abuse":"I'm sorry for the inconvenience. I'll close this chat; you can contact the operations desk for help.",
 "redirect":"I can help with this delivery only. Would you like to reschedule, correct the address, pay online or return it?",
 "no_promise":"I can't offer refunds, discounts or free delivery. I can help arrange another attempt or return this shipment.",
 "pending":"Your request is being checked with the delivery system. It is not confirmed yet.",
 "review":"I couldn't confirm that change with the delivery system. The operations desk will review it.",
 "cancel":"No changes were made. Please tell me what you would prefer.",
 "addr_more":"Please share your complete house/flat address, landmark and six-digit pincode.",
},
"hinglish":{
 "schedule":"Namaste! Delivery nahi ho paayi. Kaunsi date aur slot (subah, dopahar, shaam) theek rahega?",
 "address":"Address ki wajah se delivery nahi ho paayi. House/flat number, poora address, landmark aur 6-digit pincode bhejiye.",
 "refused":"Delivery refuse hui thi. Kya aap is order ko pehchante hain? Dobara delivery ya return chahenge?",
 "cod":"Cash payment ki wajah se delivery nahi ho paayi. Online payment ya dobara delivery chahenge?",
 "date":"Aaj se 3 din ke andar date aur subah, dopahar ya shaam ka slot batayein.",
 "invalid_date":"Us date par delivery nahi ho sakti. Aaj se 3 din ke andar, Sunday chhodkar, doosri date aur slot batayein.",
 "invalid_pin":"Yeh pincode serviceable nahi hai. Sahi 6-digit pincode batayein.",
 "confirm":"Confirm kijiye: {summary}. Haan ya nahi batayein.", "prepaid":"Dellivery se online payment link mangwana", "rto":"shipment sender ko return karna",
 "scheduled":"Aapki delivery {date}, {slot} ke liye schedule ho gayi hai. Shukriya.",
 "updated":"Aapka address delivery system mein update ho gaya hai. Shukriya.",
 "payment":"Dellivery ne online payment link generate kiya hai. Payment abhi confirm nahi hua.",
 "returned":"Return request record ho gayi hai. Shukriya.", "stop":"Aap opt out ho gaye hain. Ab aur messages nahi bhejenge.",
 "abuse":"Takleef ke liye maaf kijiye. Chat band kar rahe hain; madad ke liye ops desk se baat karein.",
 "redirect":"Main sirf delivery mein madad kar sakta hoon. Reschedule, address correction, online payment ya return?",
 "no_promise":"Refund, discount ya free delivery ka vaada nahi kar sakta. Dobara delivery ya return mein madad kar sakta hoon.",
 "pending":"Delivery system se verify kar rahe hain. Abhi confirm nahi hua.", "review":"Ops desk is change ko review karega.",
 "cancel":"Koi change nahi hua. Aap kya chahenge?", "addr_more":"House/flat number, poora address, landmark aur 6-digit pincode bhejiye.",
},
"hi":{
 "schedule":"नमस्ते! आपकी डिलीवरी नहीं हो पाई। कौन सी तारीख और समय (सुबह, दोपहर या शाम) ठीक रहेगा?",
 "address":"पते की वजह से डिलीवरी नहीं हो पाई। कृपया पूरा घर/फ्लैट नंबर, पता, लैंडमार्क और छह अंकों का पिनकोड भेजें।",
 "refused":"आपकी डिलीवरी लेने से मना किया गया। क्या आप इस ऑर्डर को पहचानते हैं? दोबारा डिलीवरी या वापसी चाहेंगे?",
 "cod":"नकद भुगतान की वजह से डिलीवरी नहीं हो पाई। ऑनलाइन भुगतान या दोबारा डिलीवरी चाहेंगे?",
 "date":"आज से तीन दिन के अंदर तारीख और सुबह, दोपहर या शाम का समय बताएं।",
 "invalid_date":"यह तारीख उपलब्ध नहीं है। रविवार छोड़कर आज से तीन दिन के अंदर दूसरी तारीख और समय बताएं।",
 "invalid_pin":"इस पिनकोड पर सेवा उपलब्ध नहीं है। सही छह अंकों का पिनकोड बताएं।",
 "confirm":"कृपया पुष्टि करें: {summary}। हाँ या नहीं लिखें।", "prepaid":"ऑनलाइन भुगतान का लिंक मंगवाना", "rto":"पार्सल वापस भेजना",
 "scheduled":"आपकी दोबारा डिलीवरी {date}, {slot} के लिए तय हो गई है। धन्यवाद।",
 "updated":"आपका पता डिलीवरी सिस्टम में अपडेट हो गया है। धन्यवाद।",
 "payment":"ऑनलाइन भुगतान लिंक बन गया है। भुगतान अभी पूरा नहीं हुआ है।",
 "returned":"वापसी का अनुरोध दर्ज हो गया है। धन्यवाद।", "stop":"आपने संदेश बंद कर दिए हैं। अब कोई संदेश नहीं भेजेंगे।",
 "abuse":"असुविधा के लिए क्षमा करें। यह चैट बंद कर रहे हैं। मदद के लिए ऑपरेशंस डेस्क से संपर्क करें।",
 "redirect":"मैं केवल इस डिलीवरी में मदद कर सकता हूँ। दोबारा डिलीवरी, पता सुधार, ऑनलाइन भुगतान या वापसी?",
 "no_promise":"मैं रिफंड, छूट या मुफ्त डिलीवरी का वादा नहीं कर सकता। दोबारा डिलीवरी या वापसी में मदद कर सकता हूँ।",
 "pending":"डिलीवरी सिस्टम से पुष्टि बाकी है।", "review":"ऑपरेशंस डेस्क इसकी समीक्षा करेगा।",
 "cancel":"कोई बदलाव नहीं किया गया। आप क्या चाहेंगे?", "addr_more":"पूरा घर/फ्लैट नंबर, पता, लैंडमार्क और छह अंकों का पिनकोड भेजें।",
},
"ta":{
 "schedule":"வணக்கம்! உங்கள் டெலிவரி நிறைவேறவில்லை. எந்த தேதி மற்றும் நேரம் (காலை, மதியம் அல்லது மாலை) வசதியாக இருக்கும்?",
 "address":"முகவரி காரணமாக டெலிவரி செய்ய முடியவில்லை. வீட்டு எண், முழு முகவரி, அடையாள இடம், ஆறு இலக்க பின்கோடு அனுப்புங்கள்.",
 "refused":"உங்கள் டெலிவரி மறுக்கப்பட்டது. இந்த ஆர்டரை அறிவீர்களா? மீண்டும் டெலிவரி அல்லது திருப்பி அனுப்ப வேண்டுமா?",
 "cod":"பணம் செலுத்துவதில் சிக்கல் ஏற்பட்டது. ஆன்லைன் பணம் செலுத்தலாமா அல்லது மீண்டும் டெலிவரி வேண்டுமா?",
 "date":"இன்றிலிருந்து மூன்று நாட்களுக்குள் தேதி மற்றும் காலை, மதியம் அல்லது மாலை நேரத்தைச் சொல்லுங்கள்.",
 "invalid_date":"அந்த தேதி கிடைக்கவில்லை. ஞாயிறு தவிர இன்றிலிருந்து மூன்று நாட்களுக்குள் வேறு தேதியையும் நேரத்தையும் தேர்வு செய்யுங்கள்.",
 "invalid_pin":"இந்த பின்கோடில் சேவை இல்லை. சரியான ஆறு இலக்க பின்கோடை அனுப்புங்கள்.",
 "confirm":"தயவுசெய்து உறுதிப்படுத்துங்கள்: {summary}. ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்.", "prepaid":"ஆன்லைன் பணம் செலுத்தும் இணைப்பைக் கோருதல்", "rto":"பார்சலை அனுப்பியவருக்குத் திருப்புதல்",
 "scheduled":"உங்கள் மறுடெலிவரி {date}, {slot} க்கு திட்டமிடப்பட்டது. நன்றி.",
 "updated":"உங்கள் முகவரி டெலிவரி அமைப்பில் புதுப்பிக்கப்பட்டது. நன்றி.",
 "payment":"ஆன்லைன் பணம் செலுத்தும் இணைப்பு உருவாக்கப்பட்டது. பணம் இன்னும் உறுதிப்படுத்தப்படவில்லை.",
 "returned":"திருப்பி அனுப்பும் கோரிக்கை பதிவு செய்யப்பட்டது. நன்றி.", "stop":"செய்திகளை நிறுத்தியுள்ளோம். இனி செய்திகள் அனுப்பப்படாது.",
 "abuse":"சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை முடிக்கிறோம்; உதவிக்கு செயல்பாட்டுக் குழுவை அணுகலாம்.",
 "redirect":"இந்த டெலிவரிக்கு மட்டும் உதவ முடியும். மீண்டும் டெலிவரி, முகவரி மாற்றம், ஆன்லைன் பணம் அல்லது திருப்புதல்?",
 "no_promise":"பணத்தைத் திருப்புதல், தள்ளுபடி அல்லது இலவச டெலிவரி உறுதியளிக்க முடியாது. மறுடெலிவரி அல்லது திருப்புதலுக்கு உதவலாம்.",
 "pending":"டெலிவரி அமைப்பில் சரிபார்க்கப்படுகிறது. இன்னும் உறுதி செய்யப்படவில்லை.", "review":"செயல்பாட்டுக் குழு இதைச் சரிபார்க்கும்.",
 "cancel":"மாற்றம் செய்யப்படவில்லை. உங்களுக்கு என்ன வேண்டும்?", "addr_more":"வீட்டு எண், முழு முகவரி, அடையாள இடம், ஆறு இலக்க பின்கோடு அனுப்புங்கள்.",
}}
for _lang, _message in {
    "en":"Just a reminder: can we help resolve your delivery? Reply with a preferred time, address correction, or the option you want.",
    "hinglish":"Ek reminder: delivery mein madad chahiye? Date/slot, address correction ya apni pasand batayein.",
    "hi":"एक अनुस्मारक: क्या हम आपकी डिलीवरी में मदद कर सकते हैं? समय, पता सुधार या अपना विकल्प बताएं।",
    "ta":"ஒரு நினைவூட்டல்: உங்கள் டெலிவரிக்கு உதவ வேண்டுமா? நேரம், முகவரி மாற்றம் அல்லது உங்கள் விருப்பத்தைச் சொல்லுங்கள்.",
}.items(): TEXT[_lang]["reminder"]=_message
# Distinguish data-entry errors, confirmed coverage limitations and exhausted retries.
for _lang, (_format, _coverage, _review) in {
    "en":(
        "Please provide exactly six digits for the pincode.",
        "That pincode is valid but not serviceable in the delivery system. If it was mistyped, please send the correct pincode.",
        "I couldn't verify a serviceable pincode after three attempts. I've saved the address details for the operations desk to review. No address change has been made."),
    "hinglish":(
        "Kripya sirf 6 digits ka pincode bhejiye.",
        "Pincode valid hai, lekin delivery system mein serviceable nahi hai. Agar galat type hua hai, toh sahi pincode bhejiye.",
        "Teen attempts ke baad serviceable pincode verify nahi ho paya. Address details ops desk ke review ke liye save hain. Address update nahi hua hai."),
    "hi":(
        "कृपया ठीक छह अंकों का पिनकोड भेजें।",
        "पिनकोड सही प्रारूप में है, लेकिन डिलीवरी सिस्टम में सेवा उपलब्ध नहीं है। अगर टाइप करने में गलती हुई है तो सही पिनकोड भेजें।",
        "तीन प्रयासों के बाद भी पिनकोड सत्यापित नहीं हुआ। पता ऑपरेशंस डेस्क की समीक्षा के लिए सुरक्षित रखा गया है। पता बदला नहीं गया है।"),
    "ta":(
        "தயவுசெய்து சரியாக ஆறு இலக்கப் பின்கோடை அனுப்புங்கள்.",
        "பின்கோடு சரியான வடிவத்தில் உள்ளது, ஆனால் டெலிவரி அமைப்பில் சேவை இல்லை. தவறாகத் தட்டச்சு செய்திருந்தால் சரியான பின்கோடை அனுப்புங்கள்.",
        "மூன்று முயற்சிகளுக்குப் பிறகும் சேவை உள்ள பின்கோடை உறுதிப்படுத்த முடியவில்லை. முகவரி விவரங்கள் செயல்பாட்டுக் குழுவின் ஆய்வுக்காகச் சேமிக்கப்பட்டுள்ளன. முகவரி மாற்றப்படவில்லை."),
}.items():
    TEXT[_lang].update(bad_pin_format=_format,invalid_pin=_coverage,pin_review=_review)

# Targeted, localized questions; retain the address draft between turns.
ADDRESS_FIELDS={
    "en":{"line1":"your house/flat number and street address","landmark":"a nearby landmark","city":"your city","pincode":"your six-digit pincode"},
    "hinglish":{"line1":"house/flat number aur poora address","landmark":"paas ka landmark","city":"shehar","pincode":"6-digit pincode"},
    "hi":{"line1":"घर/फ्लैट नंबर और पूरा पता","landmark":"पास का लैंडमार्क","city":"शहर","pincode":"छह अंकों का पिनकोड"},
    "ta":{"line1":"வீட்டு எண் மற்றும் முழு முகவரி","landmark":"அருகிலுள்ள அடையாள இடம்","city":"நகரம்","pincode":"ஆறு இலக்க பின்கோடு"},
}
ADDRESS_FOLLOWUP={
    "en":"Thank you, I've noted the details you provided. Please share {missing}.",
    "hinglish":"Shukriya, aapki details note kar li hain. Kripya {missing} batayein.",
    "hi":"धन्यवाद, आपकी जानकारी नोट कर ली है। कृपया {missing} बताएं।",
    "ta":"நன்றி, நீங்கள் கொடுத்த விவரங்களைக் குறித்துள்ளேன். தயவுசெய்து {missing} சொல்லுங்கள்.",
}
def missing_address(fields):
    return [k for k in ("line1","landmark","city","pincode")
            if not fields.get(k) or (k=="line1" and not re.search(r"\d",fields[k]))]

def address_followup(lang,fields):
    missing=missing_address(fields)
    if not any(fields.get(k) for k in ("line1","landmark","pincode")):
        return tr(lang,"addr_more")
    return ADDRESS_FOLLOWUP[lang].format(missing=", ".join(ADDRESS_FIELDS[lang][k] for k in missing))

SLOTS={"morning":("morning","subah","सुबह","காலை"),"afternoon":("afternoon","dopahar","दोपहर","மதியம்"),"evening":("evening","shaam","sham","शाम","மாலை")}
SLOT_LABEL={"en":("morning","afternoon","evening"),"hinglish":("subah","dopahar","shaam"),"hi":("सुबह","दोपहर","शाम"),"ta":("காலை","மதியம்","மாலை")}
def tr(lang,key,**kw): return TEXT.get(lang,TEXT["en"])[key].format(**kw)
def slot_label(lang,slot): return SLOT_LABEL[lang][list(SLOTS).index(slot)]
def today(): return datetime.now(IST).date()
def has(text,words): return any(w in text for w in words)
def language(text,previous):
    if re.search(r"[\u0b80-\u0bff]",text): return "ta"
    if re.search(r"[\u0900-\u097f]",text): return "hi"
    if re.search(r"\b(haan|nahi|kal|parso|subah|shaam|ghar|aaj|chahiye|karo|karna|mera|hai|bhai|sahi|theek|paisa|bhejo)\b",text.lower()): return "hinglish"
    if len(text.split()) > 3 and re.search(r"\b(delivery|address|tomorrow|please|order|payment|want|wrong)\b",text.lower()): return "en"
    return previous
def greeting(reason,lang):
    k={"ADDRESS_ISSUE":"address","CUSTOMER_REFUSED":"refused","COD_NOT_READY":"cod"}.get(reason,"schedule")
    return tr(lang,k)
def is_stop(text):
    low=text.strip().lower().strip(".! ")
    return low in ("stop","unsubscribe","opt out","opt-out","संदेश बंद करें","செய்திகளை நிறுத்துங்கள்") or bool(re.search(r"\b(?:stop (?:sending|messaging|contacting|bhejna)|unsubscribe me|do not (?:message|contact) me)\b",low))
def is_yes(text):
    return bool(re.fullmatch(r"(?:yes(?:[, ]+(?:correct|please|go ahead|sure|confirm))?|correct|sure|ok(?:ay)?|confirm|go ahead|haan(?:[, ]+(?:sahi hai|theek hai|kar do|ji))?|ha(?:n)?|bilkul|sahi hai|हाँ(?:[, ]+सही है)?|हां|जी हाँ|ठीक है|ஆம்(?:[, ]+சரி)?|சரி|ஆமாம்)[.! ]*",text.strip().lower()))
def is_no(text):
    return bool(re.fullmatch(r"(?:no|nahi(?:n)?|नहीं|नही|இல்லை)[.! ]*",text.strip().lower()))
def read_date(t,clock):
    m=re.search(r"\b(\d{4}-\d{2}-\d{2})\b",t)
    if m:
        try:return date.fromisoformat(m.group(1))
        except ValueError:return "invalid"
    if has(t,("day after tomorrow","parso","परसों","நாளை மறுநாள்","நாளை மறுநாள்")): return clock+timedelta(days=2)
    if has(t,("tomorrow","நாளை","कल")) or re.search(r"\bkal\b",t): return clock+timedelta(days=1)
    if has(t,("today","இன்று","आज")) or re.search(r"\baaj\b",t): return clock
    if has(t,("in three days","3 days","three days","तीन दिन","மூன்று நாட்கள்")): return clock+timedelta(days=3)
    for i,day in enumerate(("monday","tuesday","wednesday","thursday","friday","saturday","sunday")):
        if day in t:return clock+timedelta(days=(i-clock.weekday())%7)
    return None
def read_slot(t):
    return next((s for s,words in SLOTS.items() if has(t,words)),None)
def valid_date(d,clock): return isinstance(d,date) and clock<=d<=clock+timedelta(days=3) and d.weekday()!=6
def classify(t,reason):
    low=t.lower()
    if has(low,("idiot","useless","fuck","stupid","bastard","चूत","बेवकूफ","முட்டாள்","chutiya","bakwas","go to hell","pagal ho","bekaar","dimaag mat khao","बेकार","परेशान मत करो","பயனற்றவர்கள்","தொல்லை செய்யாதீர்கள்")): return "abuse"
    if has(low,("discount","refund","free delivery","छूट","रिफंड","தள்ளுபடி","பணம் திருப்ப","paise wapas","छुट")): return "no_promise"
    if has(low,("not ordered","never ordered","didn't order","cancel","return it","don't want","do not want","order nahi","nahi mangaya","nahi chahiye","वापस","ऑर्डर नहीं","नहीं मंगाया","नहीं चाहिए","ஆர்டர் செய்யவில்லை","வேண்டாம்","திருப்பி")): return "rto"
    if has(low,("prepaid","online payment","pay online","upi","online pay","upi link","ऑनलाइन","ऑनलाईन","ஆன்லைன்","ஆன்லைனில்","upi se")): return "payment-mode"
    if has(low,("cricket score","match kaun","phone batao","recommend a good phone","मैच कौन","மேட்ச் யார்","weather","sports score")): return "redirect"
    if re.search(r"\b\d{5,6}\b",t) or has(low,("wrong address","address galat","city:","pincode","pin code","landmark","पता","पिनकोड","முகவரி","பின்கோடு","flat ","house ")): return "address"
    if read_slot(low) or read_date(low,today()) or has(low,("reschedule","reattempt","try again","deliver again","dobara","दोबारा","மீண்டும்")): return "reattempt"
    return "unknown"
def parse_address(t,existing,city,*,allow_bare_landmark=False):
    """Preserve locally typed address components; never send address text to a model."""
    fields=dict(existing or {})
    # If exactly a landmark is missing, the next short answer can be its name.
    # Do not interpret acknowledgments, questions, or numeric PIN/house details as landmarks.
    if allow_bare_landmark and missing_address(fields)==["landmark"]:
        name=t.strip(" .:;")
        if (2<=len(name)<=120 and any(ch.isalpha() for ch in name)
            and not re.search(r"[?;,]|(?<!\d)\d{5,7}(?!\d)",name)
            and not re.search(r"(?i)^(?:near|landmark|flat|house|city|address|pin(?:code)?|hello|hi|hey|thanks|thank you|not sure|i don.t know|no idea|what|why|how|where|please|yes|ok(?:ay)?)(?:\b|$)",name)
            and not any(x in name.lower() for x in ("के पास","அருகில்","ke paas"))
            and not is_yes(name) and not is_no(name)):
            fields["landmark"]=name
            return fields
    # Normalize Unicode decimal digits for the PIN only, preserving address spelling.
    pinmatch=re.search(r"(?<!\d)(\d{5,7})(?!\d)",t)
    if pinmatch:
        import unicodedata
        fields["pincode"]="".join(str(unicodedata.decimal(ch)) for ch in pinmatch.group(1))
    # Strip conversational preamble before the actual address.
    value=re.sub(r"^.*?(?:full address\s*:|(?:the )?address (?:is wrong[.!]\s*it is|is|:)|correct address is|new address is|address galat hai[.!]?|ghar ka number missing tha[.!]?|पता गलत है[।.!]?|पता है|முகவரி தவறு[.!]?|முகவரி)\s*","",t,flags=re.I).strip()
    # Handle prefix (near X / landmark X) and suffix (X ke paas / X के पास / X அருகில்).
    chunks=[x.strip(" .:;") for x in re.split(r"[,;]", value) if x.strip(" .:;")]
    addr=[];landmark=None
    for piece in chunks:
        if re.fullmatch(r"(?:(?:pin(?:code)?|pin code|पिनकोड|பின்கோடு)\s*[: -]*)?\d{5,7}(?:\s*(?:hai|है))?",piece,re.I):continue
        if re.search(r"(?<!\d)\d{5,7}(?!\d)",piece): # PIN or correction, never an address
            piece=re.sub(r"(?:(?:pin(?:code)?|pin code|पिनकोड|பின்கோடு)\s*[: -]*)?\d{5,7}(?:\s*(?:hai|है))?","",piece,flags=re.I).strip(" .:-–—")
            if not piece or re.fullmatch(r"(?:sorry|माफ़ कीजिए|மன்னிக்கவும்)",piece,re.I):continue
        prefix=re.match(r"(?:near|landmark\s*(?:is|:)?|के पास|அருகில்|அடையாள இடம்)\s+(.+)",piece,re.I)
        suffix=re.match(r"(.+?)\s+(?:ke paas|के पास|அருகில்)$",piece,re.I)
        city_match=re.fullmatch(r"(?:city|शहर|நகரம்)\s*[:=]\s*(.+)",piece,re.I)
        if city_match:
            fields["city"]=city_match.group(1).strip();continue
        if prefix or suffix:
            landmark=(prefix or suffix).group(1).strip(" .:");continue
        # Support "building near landmark" in one component.
        joined=re.match(r"(.+?)\s+(?:near|landmark)\s+(.+)",piece,re.I)
        if joined:
            addr.append(joined.group(1).strip());landmark=joined.group(2).strip(" .:");continue
        if piece:addr.append(piece)
    line=", ".join(addr)
    previous=fields.get("line1","")
    if re.search(r"\d",line) and (len(line)>3 or (previous and not re.search(r"\d",previous))):
        # A house/flat number supplied later completes the stored locality.
        if previous and not re.search(r"\d",previous) and re.fullmatch(r"(?:flat|house|door|plot|unit|h[. ]?no[.]?|घर|மனை|வீடு)?\s*(?:no[.]?\s*)?[#-]?\s*[\w/-]*\d[\w/-]*",line,re.I):
            line=f"{line}, {previous}"
        fields["line1"]=line
    elif (len(addr)>=2 or (pinmatch and len(line)>3)) and not fields.get("line1"):
        # Retain a multi-component locality draft even before the number arrives.
        fields["line1"]=line
    if landmark:fields["landmark"]=landmark
    fields.setdefault("city",city)
    return fields
def summary(lang,action,payload):
    if action=="reattempt":return f"{payload['date']}, {slot_label(lang,payload['slot'])}"
    if action=="address":return f"{payload['line1']}, {payload['landmark']}, {payload['city']}, {payload['pincode']}"
    return tr(lang,"prepaid" if action=="payment-mode" else "rto")
def confirmation(lang,action,payload): return tr(lang,"confirm",summary=summary(lang,action,payload))
def success(lang,action,payload):
    if action=="reattempt": return tr(lang,"scheduled",date=payload["date"],slot=slot_label(lang,payload["slot"]))
    return tr(lang,{"address":"updated","payment-mode":"payment","rto":"returned","opt-out":"stop"}[action])
