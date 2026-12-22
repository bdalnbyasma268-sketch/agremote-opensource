<div align="center" dir="rtl">

# 📱 AgRemote — النسخة الأولى مفتوحة المصدر (Open Source v1.0)

**تحكّم في وكيل Antigravity IDE اللي على كمبيوترك من موبايلك من أي مكان — اكتب أوامر، وافق على الخطوات، بدّل الموديل، وتابع الردود لحظة بلحظة عبر واجهة ويب سريعة (PWA).**

### 🌐 الموقع الرسمي والنسخة الجاهزة للتحميل (بـ لينك ثابت):
## 👉 [https://agremote.tonytek.store](https://agremote.tonytek.store)

[![Official Website](https://img.shields.io/badge/Official%20Site-agremote.tonytek.store-1456FF?style=for-the-badge)](https://agremote.tonytek.store)
[![Edition](https://img.shields.io/badge/Edition-Open%20Source%20v1.0%20(Source%20Only)-059669?style=for-the-badge)](#الفرق-بين-النسخة-المفتوحة-v1-والنسخة-الجاهزة-على-الموقع)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](server.py)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=for-the-badge)](LICENSE)

</div>

---

<div dir="rtl">

## ما هو AgRemote وموقع `agremote.tonytek.store`؟

**AgRemote** هو برنامج خفيف من تطوير **TonyTek** يخليك تتابع وتتحكم في **Antigravity IDE** على جهازك الشخصي من موبايلك مباشرةً وأنت بره البيت أو بعيد عن الشاشة:
- تقرأ شات الوكيل بالكامل (كود، جداول، خطوات التفكير، الصور).
- تبعت أوامر جديدة للوكيل (كتابة أو بالصوت أو مع صور).
- توافق أو ترفض طلبات الأذونات وتنفيذ الأوامر (`Allow / Deny / Run`) بضغطة واحدة.
- تفتح محادثات قديمة أو تبدأ محادثة جديدة أو تغيّر الموديل من موبايلك.

> 💡 **تنبيه مهم:** هذا المستودع يحتوي على **النسخة الأولى مفتوحة المصدر (Open Source v1.0 — كود مصدري فقط)** بدون أي ملفات تشغيل جاهزة (`.exe` أو `.deb`) أو خدمات سحابية.
>
> **لو عايز برنامج جاهز للتثبيت بضغطة واحدة (لويندوز / لينكس / ماك)، أو عايز لينك ثابت ما بيتغيرش حتى بعد ريستارت الكمبيوتر، حمّل النسخة الرسمية الأحدث مباشرةً من موقعنا:**
> 👉 **[https://agremote.tonytek.store](https://agremote.tonytek.store)**

---

## الفرق بين النسخة المفتوحة v1 والنسخة الجاهزة على الموقع

| الميزة | النسخة المفتوحة v1 (هذا المستودع) | النسخة الرسمية الجاهزة (`agremote.tonytek.store`) |
| :--- | :---: | :---: |
| **نوع التوزيع** | كود Python مصدري فقط (بدون `.exe` أو مثبتات) | برنامج جاهز للتثبيت (`Windows .exe` • `Linux .deb / APT` • `macOS`) |
| **اللينك العام** | رابط مؤقت (`trycloudflare.com`) يتغير مع كل تشغيل أو LAN محلي | **لينك ثابت (Fixed Link)** لا يتغير حتى بعد إعادة التشغيل |
| **طريقة الإعداد** | تشغيل يدوي من سطر الأوامر (`python3 server.py`) | معالج إعداد رسومي + **QR Code** + تشغيل تلقائي مع النظام |
| **إدارة عدة أجهزة بحساب Google** | ❌ (محلي فقط) | ✅ لوحة `أجهزتي` على `agremote.tonytek.store` |
| **التحديثات التلقائية وأحدث إصدار (`v2.x+`)** | ❌ (النسخة الأولى v1.0) | ✅ تحديثات مستمرة وتحسينات أداء وأمان |
| **التحكم في الشات والموافقات والموديلات** | ✅ متاح بالكامل | ✅ متاح بالكامل |

---

## كيف تعمل النسخة المفتوحة v1.0؟ (المعمارية)

يتكوّن المشروع المفتوح من **6 ملفات أساسية فقط** بدون أي تعقيد أو اعتماديات ضخمة:

```text
agremote-opensource/
├── server.py          # السيرفر المحلي (HTTP/1.1 + SSE) + المصادقة بالباسورد (PBKDF2) + نفق مؤقت
├── agchat.py          # جسر JavaScript عبر Chrome DevTools Protocol لقراءة والتحكم في شات Antigravity
├── cdp.py             # عميل WebSocket محلي للاتصال بمنفذ DevTools (127.0.0.1:9333)
├── i18n.py            # دعم اللغتين العربية والإنجليزية
├── chat.html          # واجهة الموبايل التفاعلية (PWA، وضع ليلي/نهاري، إملاء صوتي، موافقات فورية)
├── screen.html        # عرض شاشة الكمبيوتر والتحكم باللمس
├── manifest.json      # إعدادات تثبيت الواجهة كتطبيق على شاشة الموبايل (PWA)
└── requirements.txt   # الاعتماديات (websockets + Pillow)
```

### مبدأ الأمان في الكود
- لا يُخزّن الباسورد كنص صريح؛ بل يُشفّر محلياً بـ **`PBKDF2-HMAC-SHA256` (200,000 دورة)** مع حماية ضد التخمين (`Rate Limiting`).
- جميع رسائلك وأكوادك تظل على جهازك المحلي وتُرسل مباشرة لموبايلك عبر الجلسة المشفرة.

---

## طريقة تشغيل النسخة المفتوحة v1 من الكود (للمطورين)

### المتطلبات
- **Python 3.10+**
- **Antigravity IDE** مثبت على جهازك
- *(اختياري لرابط الإنترنت المؤقت)* أداة **`cloudflared`** في الـ `PATH`

### خطوات التشغيل
1. استنساخ المستودع:
   ```bash
   git clone https://github.com/bdalnbyasma268-sketch/agremote-opensource.git
   cd agremote-opensource
   ```

2. تثبيت الاعتماديات:
   ```bash
   pip install -r requirements.txt
   ```

3. تشغيل السيرفر:
   ```bash
   python3 server.py
   ```
   - في أول تشغيل سيطلب منك اختيار **باسورد (8 حروف على الأقل)**.
   - سيفتح السيرفر على `http://127.0.0.1:8765/app` وعلى رابط شبكة الـ Wi-Fi المحلية.
   - إذا كانت `cloudflared` مثبتة، سينشئ تلقائياً **رابط إنترنت مؤقت** (`https://*.trycloudflare.com/app`) تفتحه من موبايلك.

### خيارات سطر الأوامر (CLI Options)
```bash
python3 server.py --no-tunnel      # تشغيل محلي فقط (Wi-Fi / localhost) بدون نفق عام
python3 server.py --set-password   # تغيير الباسورد وتسجيل خروج كل الأجهزة
PORT=9000 python3 server.py        # تغيير رقم البورت
```

---

## تريد النسخة الجاهزة بلينك ثابت بدون سطر أوامر؟

بدلاً من تشغيل Python والرابط المؤقت يدوياً في كل مرة، يمكنك تحميل البرنامج الجاهز مجاناً من الموقع الرسمي:

👉 **[تحميل AgRemote الجاهز من agremote.tonytek.store](https://agremote.tonytek.store)**

</div>

---

## English Overview

**AgRemote** (by **TonyTek** — [https://agremote.tonytek.store](https://agremote.tonytek.store)) lets you control the **Antigravity IDE** agent running on your PC directly from your phone: read rich replies, send prompts (text, voice, images), approve/deny tool permissions, switch models, and switch conversations from anywhere.

### About This Repository (Open Source v1.0)
This repository contains the **initial v1.0 Open Source / Community Edition** — **pure Python & HTML source code only** (no `.exe`, no `.deb`, no prebuilt binaries, no cloud backend). It runs locally on LAN or via a temporary `cloudflared` quick tunnel.

- Want a **fixed permanent link** that survives reboots?
- Want a **one-click desktop installer** for Windows (`.exe`), Linux (`.deb` / APT), or macOS with QR setup, Google device sync, and auto-updates?

👉 **Download the official desktop edition at [https://agremote.tonytek.store](https://agremote.tonytek.store)**

### Quick Start (From Source)
```bash
git clone https://github.com/bdalnbyasma268-sketch/agremote-opensource.git
cd agremote-opensource
pip install -r requirements.txt
python3 server.py
```

## License

This Open Source v1.0 edition is released under the [MIT License](LICENSE).
