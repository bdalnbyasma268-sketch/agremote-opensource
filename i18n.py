"""English versions of the program's messages (Arabic is the default)."""

EXACT = {
    "شات Antigravity مش ظاهر — افتح لوحة الـ Agent": "The Antigravity chat is not visible. Open the Agent panel",
    "النص فاضي": "The message is empty",
    "مش لاقي خانة الكتابة في الشات": "Could not find the chat input",
    "اتبعت": "Sent",
    "اتبعت (الصورة اتبعتت كملف)": "Sent (the picture was sent as a file)",
    "النص اتكتب بس زرار الإرسال مقفول (الوكيل يمكن لسه شغال)": "Typed, but the send button is disabled (the agent may still be working)",
    "الزرار اختفى": "That button is gone",
    "مش لاقي الزرار": "Button not found",
    "محادثة جديدة": "New conversation",
    "مفيش حاجة شغالة": "Nothing is running",
    "وقفت الوكيل": "Agent stopped",
    "مفيش رسايل أقدم": "No older messages",
    "بيحمّل الرسايل الأقدم": "Loading older messages",
    "المحادثة مش موجودة": "Conversation not found",
    "مش لاقي قايمة الموديلات": "Could not open the model list",
    "الموديل مش موجود": "Model not found",
    "الاختيار اختفى": "That option is gone",
    "مفيش خانة كتابة في السؤال": "This question has no text box",
    "بعتّ إجابتك": "Answer sent",
    "اتكتبت بس زرار Submit مش ظاهر": "Typed, but the Submit button is not visible",
    "Antigravity مفتوح ومتوصل": "Antigravity is open and connected",
    "مش لاقي Antigravity على الجهاز. حط مساره في config.json (ag_path)": "Antigravity was not found. Put its path in config.json (ag_path)",
    "اتفتح Antigravity ومتوصل": "Antigravity opened and connected",
    "بدأ يفتح، استنى شوية": "Opening, please wait",
    "الباسورد القديم غلط": "The current password is wrong",
    "الباسورد الجديد لازم 8 حروف على الأقل": "The new password needs at least 8 characters",
    "الباسورد لازم 8 حروف على الأقل": "The password needs at least 8 characters",
    "اتغير الباسورد. كل الأجهزة التانية اتعملها خروج": "Password changed. All other devices were signed out",
    "اتحفظ الباسورد الجديد، وكل الموبايلات اتعملها خروج": "New password saved. All phones were signed out",
    "محاولات كتير غلط. استنى 15 دقيقة": "Too many wrong attempts. Wait 15 minutes",
    "الباسورد غلط": "Wrong password",
    "لوحة الـ Agent مش ظاهرة في Antigravity": "The Agent panel is not visible in Antigravity",
    "Antigravity مش متوصل. افتحه من القايمة ☰": "Antigravity is not connected. Open it from the ☰ menu",
    "Antigravity مفتوح بالطريقة العادية، فالموبايل مش قادر يوصله": "Antigravity was opened the normal way, so the phone cannot reach it",
    "Antigravity مقفول": "Antigravity is closed",
    "كل الموبايلات اتعملها خروج": "All phones were signed out",
    "اتشال الجهاز": "Device removed",
    "بيجهّز لينك جديد...": "Preparing a new link...",
    "أداة اللينك (cloudflared) مش متسطّبة": "The link tool (cloudflared) is not installed",
    "اتبعت إشعار تجربة": "Test notification sent",
    "الإشعارات اشتغلت": "Notifications on",
    "الإشعارات اتقفلت": "Notifications off",
    "مقدرتش أبعت الإشعار": "Could not send the notification",
    "اتحفظ": "Saved",
    "الوكيل خلّص": "The agent finished",
    "الوكيل مستني موافقتك": "The agent needs your approval",
    "الوكيل بيسألك": "The agent has a question",
    "Antigravity مستني منك حاجة": "Antigravity is waiting for you",
    "Antigravity مفتوح وجاهز للربط": "Antigravity is open and reachable",
    "لوحة الـ Agent ظاهرة": "The Agent panel is visible",
    "خانة الكتابة": "Message box",
    "زرار الإرسال": "Send button",
    "قايمة الموديلات": "Model list",
    "قايمة المحادثات": "Conversation list",
}

PREFIX = [
    ("ضغطت: ", "Pressed: "),
    ("فتحت: ", "Opened: "),
    ("الموديل: ", "Model: "),
    ("اخترت: ", "Chose: "),
    ("ضغطة عند ", "Click at "),
    ("خطأ: ", "Error: "),
]


def tr(msg, lang):
    if lang != "en" or not isinstance(msg, str):
        return msg
    if msg in EXACT:
        return EXACT[msg]
    for ar, en in PREFIX:
        if msg.startswith(ar):
            rest = msg[len(ar):]
            if rest.endswith(" وبعتّها"):
                rest = rest[: -len(" وبعتّها")] + " and sent it"
            return en + rest
    return msg
