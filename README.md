# dawami-voice

توليد التعليق الصوتي لشروحات «كيفية الاستخدام» بتطبيق دوامي عبر Gemini TTS (صوت Bodi).

- `texts/<lang>.json`: جمل كل موضوع (تُصدَّر من مستودع دوامي: `tools/help/voice_manifest.py --by-topic`).
- `out/<lang>/<topic>.<hash>.ogg`: صوت الموضوع كاملاً (التقطيع لجمل يتم بمستودع دوامي).
- `langs.txt`: اللغات التي يكمل التشغيل المجدول توليدها كل ساعة.
- المفتاح: Secret باسم `GEMINI_API_KEY` (لا يُكتب بالملفات أبداً).
