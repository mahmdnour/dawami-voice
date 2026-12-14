#!/usr/bin/env python3
"""يولّد التعليق الصوتي لشروحات «دوامي» بـ Gemini TTS: طلب واحد لكل موضوع.

  GEMINI_API_KEY=... python3 gen.py ar [--topics emp.leaves] [--minutes 50]

يقرأ texts/<lang>.json (من tools/help/voice_manifest.py --by-topic بمستودع دوامي).
الحصة المجانية 10 طلبات باليوم، فنجمع عدة مواضيع بطلب واحد (حتى BATCH_CHARS حرف)
ويُكتب out/<lang>/b-<h>.ogg + .json فيه "topics": {id: بصمة نصه} و"lines" لكل الجمل.
الموضوع المعدّل وحده يدخل دفعة جديدة. التقطيع لجمل يتم بمستودع دوامي (split_topic_audio.py).
عند نفاد الحصة اليومية يتوقف بهدوء ويكمل التشغيل المجدول التالي من حيث وقف.
"""
import argparse, base64, hashlib, json, os, subprocess, sys, tempfile, time, urllib.error, urllib.request

API = 'https://generativelanguage.googleapis.com/v1beta'
MODEL = 'gemini-3.8-flash-tts'
VOICE_NAME = 'Bodi'
STYLE = {
    'ar': 'صوت دافئ وواضح وواثق يتكلم العربية الفصحى المبسطة بنبرة مدرّب ودود يشرح تطبيقاً على الموبايل، '
          'بسرعة طبيعية مريحة، ونطق سليم بلا مبالغة أو تمثيل.',
    'en': 'Warm, clear and confident, like a friendly trainer explaining a mobile app. Natural, relaxed pace, no acting.',
    'tr': 'Bir mobil uygulamayı anlatan samimi bir eğitmen gibi sıcak, net ve kendinden emin. Doğal, rahat tempo, abartısız.',
    'fr': "Chaleureux, clair et assuré, comme un formateur sympathique qui explique une application mobile. "
          "Rythme naturel et posé, sans jeu d'acteur.",
}
PAUSE = ' <short pause> '
BATCH_CHARS = int(os.environ.get('BATCH_CHARS', '2600'))
SETTINGS = f'{MODEL}|{VOICE_NAME}|v1'

KEY = os.environ.get('GEMINI_API_KEY', '').strip()


class Quota(Exception):
    pass


def call(method, path, body=None, tries=6):
    data = json.dumps(body).encode() if body is not None else None
    for n in range(tries):
        req = urllib.request.Request(API + path, data=data, method=method, headers={
            'x-goog-api-key': KEY, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            msg = e.read().decode('utf-8', 'replace')[:800]
            if e.code == 429:
                if 'PerDay' in msg or 'per day' in msg.lower() or 'daily' in msg.lower():
                    raise Quota(msg)
                wait = 65
                print(f'  429 (دقيقة) انتظار {wait}s', flush=True)
                time.sleep(wait)
                continue
            if e.code >= 500 and n < tries - 1:
                time.sleep(10 * (n + 1))
                continue
            raise RuntimeError(f'HTTP {e.code}: {msg}')
        except (urllib.error.URLError, TimeoutError) as e:
            if n < tries - 1:
                time.sleep(10 * (n + 1))
                continue
            raise
    raise Quota('too many 429')


def resolve_voice():
    """يبحث عن الصوت بمكتبة الأصوات ويرجع معرّفه (أو الاسم نفسه إذا ما لقاه)."""
    try:
        r = call('GET', f'/voices?search={VOICE_NAME}&page_size=50', tries=2)
    except Exception as e:  # noqa: BLE001
        print('  تعذّر البحث بمكتبة الأصوات:', str(e)[:200])
        return VOICE_NAME
    for v in r.get('voices', []):
        names = [str(v.get(k, '')) for k in ('displayName', 'display_name', 'name', 'id', 'voice')]
        if any(n == VOICE_NAME or n.endswith('/' + VOICE_NAME) for n in names):
            print('  الصوت:', json.dumps({k: v.get(k) for k in v if k not in ('sample_audio', 'sampleAudio')},
                                         ensure_ascii=False)[:400])
            return v.get('id') or v.get('voice') or v.get('name') or VOICE_NAME
    print('  ما لقيت', VOICE_NAME, 'بالبحث؛ أول النتائج:',
          [v.get('displayName') or v.get('display_name') or v.get('name') for v in r.get('voices', [])[:10]])
    return VOICE_NAME


def tts(text, lang, voice):
    body = {
        'model': MODEL,
        'input': [{'type': 'user_input', 'content': [{'type': 'text', 'text': text, 'annotations': [
            {'type': 'speech_metadata', 'style': STYLE.get(lang, STYLE['en'])}]}]}],
        'response_format': {'type': 'audio', 'mime_type': 'audio/wav', 'sample_rate': 24000},
        'generation_config': {'speech_config': [{'voice': voice}]},
    }
    r = call('POST', '/interactions', body)
    audio = None
    for st in r.get('steps', []):
        for c in st.get('content', []) or []:
            if c.get('data'):
                audio = c['data']
    if not audio:
        raise RuntimeError('لا يوجد صوت بالرد: ' + json.dumps(r, ensure_ascii=False)[:600])
    return base64.b64decode(audio)


def topic_hash(t, lang):
    s = SETTINGS + '|' + lang + '|' + '\n'.join(x[1] for x in t['lines'])
    return hashlib.sha1(s.encode()).hexdigest()[:10]


def covered(od):
    """المواضيع المولّدة: {id: {hash,...}} من ملفات الدفعات والملفات القديمة (موضوع واحد)."""
    have = {}
    for f in os.listdir(od):
        if not f.endswith('.json'):
            continue
        try:
            m = json.load(open(os.path.join(od, f)))
        except ValueError:
            continue
        tops = m.get('topics') or ({m['id']: m['hash']} if 'id' in m else {})
        for tid, h in tops.items():
            have.setdefault(tid, set()).add(h)
    return have


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('lang')
    ap.add_argument('--topics', default='')
    ap.add_argument('--minutes', type=float, default=50)
    a = ap.parse_args()
    if not KEY:
        sys.exit('GEMINI_API_KEY ناقص')
    man = json.load(open(f'texts/{a.lang}.json'))
    only = [t for t in a.topics.split(',') if t]
    od = f'out/{a.lang}'
    os.makedirs(od, exist_ok=True)
    have = covered(od)
    todo = [(t, topic_hash(t, a.lang)) for t in man['topics'] if not only or t['id'] in only]
    todo = [(t, h) for t, h in todo if h not in have.get(t['id'], set())]
    # دفعات متتالية بحدود BATCH_CHARS (الموضوع لا يُقسم)
    batches, cur, n = [], [], 0
    for t, h in todo:
        c = sum(len(x[1]) for x in t['lines'])
        if cur and n + c > BATCH_CHARS:
            batches.append(cur); cur, n = [], 0
        cur.append((t, h)); n += c
    if cur:
        batches.append(cur)
    print(f'{a.lang}: {len(todo)} موضوع ناقص من {len(man["topics"])} بـ {len(batches)} طلب', flush=True)
    if not batches:
        return
    voice = resolve_voice()
    t0 = time.time()
    done = 0
    for b in batches:
        if time.time() - t0 > a.minutes * 60:
            print('انتهى الوقت؛ يكمل التشغيل التالي'); break
        lines = [x for t, _ in b for x in t['lines']]
        text = PAUSE.join(x[1] for x in lines)
        bh = hashlib.sha1(('|'.join(h for _, h in b)).encode()).hexdigest()[:10]
        try:
            wav = tts(text, a.lang, voice)
        except Quota as e:
            print('نفدت الحصة اليومية؛ يكمل لاحقاً:', str(e)[:300]); break
        with tempfile.NamedTemporaryFile(suffix='.wav') as f:
            f.write(wav); f.flush()
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', f.name, '-c:a', 'libopus', '-b:a', '96k',
                            f'{od}/b-{bh}.ogg'], check=True)
        json.dump({'batch': bh, 'settings': SETTINGS, 'voice': voice, 'topics': {t['id']: h for t, h in b},
                   'lines': lines}, open(f'{od}/b-{bh}.json', 'w'), ensure_ascii=False, indent=1)
        done += 1
        dur = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of',
                                             'csv=p=0', f'{od}/b-{bh}.ogg']))
        exp = sum(len(x[1]) for x in lines) / 12.5
        print(f"{done}/{len(batches)} {len(b)} مواضيع {dur:.0f}s (متوقع ~{exp:.0f}s): {','.join(t['id'] for t, _ in b)}",
              flush=True)
        if dur < exp * 0.6:
            print(f'::warning::الصوت أقصر من المتوقع ({dur:.0f}s < {exp:.0f}s) — ربما انقطع التوليد')
    print('تم:', done)


if __name__ == '__main__':
    main()
