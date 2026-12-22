"""Read and drive the Antigravity agent chat through the IDE's DevTools port."""
import asyncio, base64, json, os, time
import websockets
import cdp

READ_JS = r"""(()=>{
const vis = e => e && e.offsetParent !== null;

/* ---------- rich text: Antigravity renders markdown; turn it into safe blocks ---------- */
function inl(node, out, f) {
  for (const c of node.childNodes) {
    if (c.nodeType === 3) { if (c.data) out.push(Object.assign({s: c.data}, f)); continue; }
    if (c.nodeType !== 1) continue;
    const t = c.tagName;
    if (t === 'BR') { out.push({s: '\n'}); continue; }
    if (t === 'BUTTON' || t === 'IMG' || t === 'svg' || t === 'SVG' || c.classList.contains('sr-only')) continue;
    if (t === 'CODE') { out.push(Object.assign({s: c.textContent, code: 1}, f)); continue; }
    const g = Object.assign({}, f);
    if (t === 'STRONG' || t === 'B') g.b = 1;
    if (t === 'EM' || t === 'I') g.i = 1;
    if (t === 'A') g.href = c.getAttribute('href') || '';
    if ((t === 'UL' || t === 'OL') && out.length) out.push({s: '\n'});
    if (t === 'LI') out.push({s: '\n• '});
    inl(c, out, g);
  }
  return out;
}
function blocks(root, out) {
  for (const c of root.children) {
    const t = c.tagName;
    if (/^H[1-6]$/.test(t)) out.push({t: 'h', inl: inl(c, [], {})});
    else if (t === 'P') out.push({t: 'p', inl: inl(c, [], {})});
    else if (t === 'PRE') {
      const s = c.querySelector('.md-code-surface');
      let lang = '', code = c.innerText;
      if (s && s.children.length > 1) { lang = s.children[0].innerText.trim().split('\n')[0]; code = s.children[s.children.length - 1].innerText; }
      out.push({t: 'code', lang, text: code.replace(/\n+$/, '')});
    }
    else if (t === 'UL' || t === 'OL') out.push({t: t.toLowerCase(), items: [...c.children].filter(x => x.tagName === 'LI').map(li => inl(li, [], {}))});
    else if (t === 'TABLE') out.push({t: 'table', rows: [...c.querySelectorAll('tr')].map(tr => [...tr.children].map(td => ({h: td.tagName === 'TH' ? 1 : 0, s: td.innerText.trim()})))});
    else if (t === 'BLOCKQUOTE') out.push({t: 'quote', inl: inl(c, [], {})});
    else if (t === 'HR') out.push({t: 'hr'});
    else if (t === 'BUTTON' || t === 'IMG' || t === 'FIGURE' || c.classList.contains('sr-only')) {}
    else if (c.children.length) blocks(c, out);
    else if (c.textContent.trim()) out.push({t: 'p', inl: [{s: c.textContent}]});
  }
  return out;
}
const STEP = /^(Ran|Running|Edited|Editing|Read|Reading|Created|Creating|Searched|Searching|Viewed|Viewing|Analyzed|Analyzing|Wrote|Writing|Browsed|Browsing|Errored|Executed|Executing|Listed|Listing|Generated|Generating|Called|Calling|Fetched|Fetching|Updated|Updating|Deleted|Deleting|Opened|Opening|Checked|Checking|Thinking|Planning|Explored|Exploring|Found|Finding|Moved|Moving|Installed|Installing|Downloaded|Downloading)\b/;

/* ---------- conversation turns ---------- */
const turns = [];
document.querySelectorAll('h5.sr-only, h6.sr-only').forEach(h => {
  const who = h.textContent.trim();
  if (!/^(You said|Agent said)$/.test(who)) return;
  const box = h.parentElement;
  const lines = box.innerText.replace(who, '').trim().split('\n');
  let time = '';
  if (/(ago|now)$/.test(lines[lines.length-1] || '')) time = lines.pop();
  let meta = '';
  while (lines.length && /^(Worked|Thought) for /.test(lines[0].trim())) meta = lines.shift().trim();
  while (lines.length && !lines[0].trim()) lines.shift();
  const imgAlts = [...box.querySelectorAll('img')].map(i => i.alt).filter(Boolean);
  for (let k = lines.length - 1; k >= 0; k--) if (imgAlts.includes(lines[k].trim()) || /^[\w-]+\.(png|jpe?g|gif|webp)$/i.test(lines[k].trim())) lines.splice(k, 1);
  const imgs = [...box.querySelectorAll('img')].filter(i => i.naturalWidth > 60 && i.src.startsWith('http://127.0.0.1')).map(i => i.src);
  const role = who.startsWith('You') ? 'user' : 'agent';
  let rich = null, steps = [];
  if (role === 'agent') {
    const md = [...box.querySelectorAll('[data-testid=planner-response-text]')];
    if (md.length) { rich = []; md.forEach(m => blocks(m, rich)); }
    box.querySelectorAll('button,[role=button]').forEach(b => {
      const l = (b.getAttribute('aria-label') || b.innerText || '').trim().replace(/\s*\n\s*/g, ' · ').slice(0, 80);
      if (STEP.test(l) && steps[steps.length-1] !== l) steps.push(l);
    });
  }
  turns.push({role, text: lines.join('\n').trim().slice(0, 20000), time, imgs, meta, rich, steps: steps.slice(-8)});
});

/* ---------- windows that cover the chat (welcome screens, confirmations) ---------- */
window.__agDlg = [];
const dialogs = [], dlgEls = [];
const cand = [...document.querySelectorAll('[role=dialog],[role=alertdialog],[aria-modal=true],div.fixed')];
cand.forEach(d => {
  if (!d.getClientRects().length || dlgEls.some(x => x.contains(d))) return;
  const r = d.getBoundingClientRect();
  if (r.width < 120 || r.height < 60 || r.right <= 0 || r.left >= innerWidth || r.bottom <= 0) return;
  if (d.querySelector('a[href^="/c/"],[role=menu],[role=listbox]') || /^(New Conversation|Conversations)/.test(d.innerText.trim())) return;
  const btns = [...d.querySelectorAll('button')].filter(b => vis(b) && !b.disabled);
  if (!btns.length || d.innerText.trim().length < 30) return;
  if (d.tagName === 'DIV' && d.getAttribute('role') == null && r.width < innerWidth * 0.4) return;
  dlgEls.push(d);
  const buttons = btns.map(b => ({b, label: (b.getAttribute('aria-label') || b.innerText).trim().split('\n')[0].slice(0, 40)}))
    .filter(x => x.label && !/^(close|dismiss|×)$/i.test(x.label))
    .map(x => { window.__agDlg.push(x.b); return {i: window.__agDlg.length - 1, label: x.label}; });
  const checks = [...d.querySelectorAll('[role=checkbox],input[type=checkbox],[role=switch]')].map(c => {
    window.__agDlg.push(c);
    const lab = (c.closest('label') || c.parentElement.parentElement || c.parentElement).innerText.trim().slice(0, 160);
    return {i: window.__agDlg.length - 1, label: lab, checked: c.checked === true || c.getAttribute('aria-checked') === 'true' || c.dataset.state === 'checked'};
  });
  const head = d.querySelector('h1,h2,h3,h4,[id*=title]');
  dialogs.push({title: head ? head.innerText.trim().slice(0, 120) : '', text: d.innerText.trim().slice(0, 700), buttons, checks});
});

/* ---------- approval / action buttons ---------- */
const NOISE = /^(Cancel \(Ctrl|Copy|Undo to|Fork|Good response|Bad response|Archive|More|Turn \d|Toggle|Search|New Conversation|Scroll|Add Context|Select model|Select project|Select Environment|Record|Send message|Close Sidebar|Conversations|Conversation:|Create New|Customize|Settings|No more|Load older|Media|Worked for|Thought for|Running|Ran |Errored|Table|At mention|Expand|Collapse|Show|Hide|Open|View|Plugins|Edit|Retry|Thumbs|Good|Bad)/i;
const KEY = /^(accept|allow|approve|run|reject|deny|decline|submit|continue|confirm|proceed|yes|no\b|always|skip|cancel|trust|keep|review|ok\b|done|stop)/i;
const log = [...document.querySelectorAll('h1.sr-only')].find(h => h.textContent.trim() == 'Conversation Log');
const area = log ? log.parentElement : null;
const buttons = [];
window.__agBtns = [];
let question = null;
const qh = document.querySelector('[data-testid=ask-question-header-text]');
if (vis(qh)) {
  const options = [...document.querySelectorAll('[data-testid=ask-question-option]')].filter(vis).map(o => {
    window.__agBtns.push(o);
    const txt = o.querySelector('[data-testid=ask-question-option-text]');
    return {i: window.__agBtns.length - 1, label: (txt ? txt.innerText : o.innerText.replace(/^\s*\d+\s*/, '')).trim(),
            checked: !!o.querySelector('input:checked')};
  });
  question = {text: qh.innerText.trim(), options, writein: vis(document.querySelector('[data-testid=ask-question-writein]'))};
}
document.querySelectorAll('button,[role=button],[role=radio],[role=option],[role=menuitemradio],label:has(input[type=radio])').forEach(b => {
  if (!vis(b) || b.disabled || b.querySelector('img') || dlgEls.some(d => d.contains(b)) || b.closest('figure,nav,aside,[class*="sidebar" i],[data-testid=ask-question-option]') || b.querySelector('[data-testid=ask-question-writein]')) return;
  const radio = /radio|option/.test(b.getAttribute('role') || '') || b.tagName === 'LABEL';
  const label = (b.getAttribute('aria-label') || b.innerText || b.title || '').trim().split('\n')[0].slice(0, 60);
  if (!label || NOISE.test(label) || STEP.test(label) || /\.(png|jpe?g|gif|webp|mp4)$/i.test(label)) return;
  const inLog = area && area.contains(b);
  if (!(radio || KEY.test(label))) return;  // only real decisions, not message widgets
  if (/^stop/i.test(label) && !inLog) return;
  window.__agBtns.push(b);
  buttons.push({i: window.__agBtns.length - 1, label, radio,
                checked: b.getAttribute('aria-checked') === 'true' || !!b.querySelector('input:checked')});
});

const stop = [...document.querySelectorAll('button')].find(b => vis(b) && /stop|cancel/i.test(b.getAttribute('aria-label') || ''));
const model = [...document.querySelectorAll('button')].find(b => /^Select model/.test(b.getAttribute('aria-label') || ''));
const older = [...document.querySelectorAll('button')].find(b => /^Load older messages/i.test((b.getAttribute('aria-label') || b.innerText).trim()));
const title = document.querySelector('nav ol li:last-child')?.innerText || '';
window.__agConvs = [];
const cur = '';  // the panel's address does not follow conversation switches; the server tracks it
const convs = [...document.querySelectorAll('a[href^="/c/"]')].map(a => {
  const id = (a.getAttribute('href').match(/^\/c\/([\w-]+)/) || [])[1] || '';
  const row = a.closest('.select-none') || a.parentElement;
  const parts = (row ? row.innerText : '').split('\n').map(x => x.trim()).filter(Boolean);
  window.__agConvs.push(a);
  return {i: window.__agConvs.length - 1, id, title: (a.getAttribute('aria-label') || parts[0] || '').trim(),
          when: parts.length > 1 ? parts[parts.length-1] : '', current: !!cur && id === cur};
});
return {turns: turns.slice(-300), buttons: buttons.slice(-12), busy: !!stop, title, convs, question, dialogs,
        older: older ? (older.getAttribute('aria-label') || older.innerText).trim() : '',
        model: model ? model.getAttribute('aria-label').replace('Select model, current: ', '') : ''};
})()"""


def chat_target():
    for t in cdp.targets():
        if t["type"] == "iframe" and t["url"].startswith("http://127.0.0.1") and "/settings" not in t["url"]:
            return t
    return None


LAST = {"id": ""}  # conversation last opened from the phone

# Cheap "did anything change?" check. textContent and selector counts need no layout,
# unlike READ_JS (innerText, offsetParent), so the watcher can ask often without loading the IDE.
PROBE_JS = r"""(()=>{const b=document.body;if(!b)return '';const t=b.textContent;let h=0;
for(let i=0;i<t.length;i++)h=(h*31+t.charCodeAt(i))|0;
const l=[...document.querySelectorAll('button[aria-label],[role=button][aria-label]')].map(x=>x.getAttribute('aria-label')).join('|');
let g=0;for(let i=0;i<l.length;i++)g=(g*31+l.charCodeAt(i))|0;
return t.length+':'+h+':'+document.querySelectorAll('button').length+':'+g+':'+document.querySelectorAll('[aria-busy=true],[class*=animate-spin],[class*=animate-pulse]').length})()"""


def probe():
    """A short signature of the chat panel, or None when there is no panel."""
    t = chat_target()
    return cdp.evaluate(PROBE_JS, t) if t else None


def read():
    t = chat_target()
    if not t:
        return None
    r = cdp.evaluate(READ_JS, t)
    if r and LAST["id"]:
        for c in r.get("convs", []):
            c["current"] = c["id"] == LAST["id"] and c["title"] == r.get("title")
    return r


async def _session(ws_url, steps):
    """Run several DevTools commands over one connection; returns the last evaluate value."""
    async with websockets.connect(ws_url, max_size=50_000_000) as ws:
        i, val = 0, None
        for method, params, pause in steps:
            i += 1
            await ws.send(json.dumps({"id": i, "method": method, "params": params}))
            while True:
                r = json.loads(await ws.recv())
                if r.get("id") == i:
                    if method == "Runtime.evaluate":
                        val = r.get("result", {}).get("result", {}).get("value")
                        if val is False:
                            return False
                    break
            if pause:
                await asyncio.sleep(pause)
        return val


def _ev(expr):
    return ("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, 0)


FOCUS_JS = "(()=>{const e=document.querySelector('[aria-label=\"Message input\"]');if(!e)return false;e.focus();return true})()"
SEND_JS = ("(()=>{const b=document.querySelector('button[aria-label=\"Send message\"]');"
           "if(!b||b.disabled)return 'disabled';b.click();return 'sent'})()")
ATTACH_COUNT_JS = ("(()=>{const e=document.querySelector('[aria-label=\"Message input\"]');let p=e;"
                   "for(let k=0;k<6&&p;k++)p=p.parentElement;return p?p.querySelectorAll('img').length:0})()")


def _paste_js(b64, mime, name):
    return (f"(async()=>{{const bin=atob('{b64}');const a=new Uint8Array(bin.length);"
            f"for(let i=0;i<bin.length;i++)a[i]=bin.charCodeAt(i);"
            f"const f=new File([a],{json.dumps(name)},{{type:{json.dumps(mime)}}});const dt=new DataTransfer();dt.items.add(f);"
            f"const e=document.querySelector('[aria-label=\"Message input\"]');if(!e)return false;e.focus();"
            f"e.dispatchEvent(new ClipboardEvent('paste',{{clipboardData:dt,bubbles:true,cancelable:true}}));"
            f"await new Promise(r=>setTimeout(r,900));return true}})()")


UPLOADS = os.path.join(os.path.expanduser("~"), ".cache", "antigravity-remote", "uploads")


def send(text, image=None):
    """Type a message into the agent chat and send it. image = (bytes, mime, name) is attached."""
    t = chat_target()
    if not t:
        return "شات Antigravity مش ظاهر — افتح لوحة الـ Agent"
    ws = t["webSocketDebuggerUrl"]
    note = ""
    if image:
        data, mime, name = image
        before = cdp.evaluate(ATTACH_COUNT_JS, t) or 0
        asyncio.run(_session(ws, [_ev(_paste_js(base64.b64encode(data).decode(), mime, name))]))
        if (cdp.evaluate(ATTACH_COUNT_JS, t) or 0) <= before:
            # the chat did not take the pasted picture: save it and give the agent its path
            os.makedirs(UPLOADS, exist_ok=True)
            path = os.path.join(UPLOADS, time.strftime("%Y%m%d-%H%M%S-") + os.path.basename(name))
            with open(path, "wb") as f:
                f.write(data)
            text = f"(الصورة محفوظة هنا: {path})\n" + (text or "بص على الصورة دي")
            note = " (الصورة اتبعتت كملف)"
    if not text and not image:
        return "النص فاضي"
    steps = [_ev(FOCUS_JS)]
    if text:
        steps.append(("Input.insertText", {"text": text}, 0.4))
    steps.append(_ev(SEND_JS))
    res = asyncio.run(_session(ws, steps))
    if res is False:
        return "مش لاقي خانة الكتابة في الشات"
    return ("اتبعت" + note) if res == "sent" else "النص اتكتب بس زرار الإرسال مقفول (الوكيل يمكن لسه شغال)"


def press(i, label=None):
    """Click a button from the last read; if the list moved, find it again by its label."""
    t = chat_target()
    return cdp.evaluate(
        f"(()=>{{const L={json.dumps(label or '')};const all=window.__agBtns||[];let b=all[{int(i)}];"
        f"const lab=x=>((x.getAttribute('aria-label')||x.innerText||'').trim().split('\\n')[0]);"
        f"if(L&&(!b||!lab(b).startsWith(L.slice(0,20))))b=all.find(x=>lab(x).startsWith(L.slice(0,20)));"
        f"if(!b)return 'الزرار اختفى';b.click();return 'ضغطت: '+lab(b).slice(0,30)}})()", t)


def press_dialog(i):
    t = chat_target()
    return cdp.evaluate(
        f"(()=>{{const b=(window.__agDlg||[])[{int(i)}];if(!b)return 'الزرار اختفى';b.click();"
        f"return 'ضغطت: '+((b.getAttribute('aria-label')||b.innerText||'').trim().split('\\n')[0].slice(0,30)||'✓')}})()", t)


def new_conversation():
    t = chat_target()
    return cdp.evaluate(
        "(()=>{const b=document.querySelector('button[aria-label=\"New Conversation\"]');"
        "if(!b)return 'مش لاقي الزرار';b.click();return 'محادثة جديدة'})()", t)


def stop():
    t = chat_target()
    return cdp.evaluate(
        "(()=>{const b=[...document.querySelectorAll('button')].find(b=>b.offsetParent&&"
        "/stop|cancel/i.test(b.getAttribute('aria-label')||''));"
        "if(!b)return 'مفيش حاجة شغالة';b.click();return 'وقفت الوكيل'})()", t)


def load_older():
    t = chat_target()
    return cdp.evaluate(
        "(()=>{const b=[...document.querySelectorAll('button')].find(b=>/^Load older messages/i.test((b.getAttribute('aria-label')||b.innerText).trim()));"
        "if(!b)return 'مفيش رسايل أقدم';b.click();return 'بيحمّل الرسايل الأقدم'})()", t)


def open_conversation(i):
    """Each conversation row has a link (/c/<id>); clicking it opens the conversation."""
    t = chat_target()
    res = cdp.evaluate(
        f"(()=>{{const a=(window.__agConvs||[])[{int(i)}];if(!a)return null;"
        f"a.click();return [(a.getAttribute('href').match(/^\\/c\\/([\\w-]+)/)||[])[1]||'',"
        f"(a.getAttribute('aria-label')||'').slice(0,40)]}})()", t)
    if not res:
        return "المحادثة مش موجودة"
    LAST["id"] = res[0]
    return "فتحت: " + res[1]


# ---------------- model menu ----------------
MENU_OPEN = ("const b=document.querySelector('button[aria-label^=\"Select model\"]');if(!b)return null;"
             "b.click();await new Promise(r=>setTimeout(r,500));"
             "const m=[...document.querySelectorAll('[role=menu]')].find(m=>m.getClientRects().length);")
MENU_CLOSE = ("const close=()=>{const m2=[...document.querySelectorAll('[role=menu]')].find(m=>m.getClientRects().length);"
              "if(m2){m2.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));"
              "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));}};")


def models():
    t = chat_target()
    return cdp.evaluate(
        "(async()=>{" + MENU_CLOSE + MENU_OPEN +
        "if(!m)return [];const out=[...m.querySelectorAll('[role=menuitem]')]"
        ".map(i=>i.innerText.split('\\n').map(x=>x.trim()).filter(Boolean))"
        ".filter(p=>p.length&&!/^(View Usage|Google AI|Upgrade)/i.test(p[0]))"
        ".map(p=>({name:p[0],detail:p.slice(1).filter(x=>!/^New$/i.test(x)).join(' · ')}));"
        "close();await new Promise(r=>setTimeout(r,200));close();return out})()", t) or []


def set_model(name):
    t = chat_target()
    return cdp.evaluate(
        "(async()=>{" + MENU_CLOSE + MENU_OPEN +
        f"if(!m)return 'مش لاقي قايمة الموديلات';const want={json.dumps(name)};"
        "const it=[...m.querySelectorAll('[role=menuitem]')].find(i=>i.innerText.split('\\n')[0].trim()===want);"
        "if(!it){close();return 'الموديل مش موجود'}it.click();await new Promise(r=>setTimeout(r,300));close();"
        "return 'الموديل: '+want})()", t)


# ---------------- IDE window dialogs (outside the agent panel) ----------------
IDE_JS = r"""(()=>{
window.__agIde = [];
const out = [];
document.querySelectorAll('.monaco-dialog-box .monaco-button, .notifications-toasts .monaco-button, .notification-toast .monaco-button').forEach(b => {
  if (!b.offsetParent) return;
  const box = b.closest('.monaco-dialog-box, .notification-toast');
  const msg = box ? (box.querySelector('.dialog-message-text, .notification-list-item-message')?.innerText || '') : '';
  window.__agIde.push(b);
  out.push({i: window.__agIde.length - 1, label: b.innerText.trim().slice(0, 40), msg: msg.slice(0, 200)});
});
return out;
})()"""


def ide_prompts():
    page = cdp.main_page()
    return cdp.evaluate(IDE_JS, page) if page else []


def press_ide(i):
    return cdp.evaluate(
        f"(()=>{{const b=(window.__agIde||[])[{int(i)}];if(!b)return 'الزرار اختفى';"
        f"b.click();return 'ضغطت: '+b.innerText.slice(0,30)}})()", cdp.main_page())


# ---------------- agent questions ----------------
SUBMIT_JS = """(()=>{const b=[...document.querySelectorAll('button')].find(b=>b.offsetParent&&!b.disabled&&/^Submit/i.test((b.getAttribute('aria-label')||b.innerText).trim()));
if(!b)return false;b.click();return true})()"""


def answer(i):
    """Pick an option of the agent's question, then submit it."""
    t = chat_target()
    label = cdp.evaluate(
        f"(()=>{{const b=(window.__agBtns||[])[{int(i)}];if(!b)return '';"
        f"const t=b.querySelector('[data-testid=ask-question-option-text]');b.click();"
        f"return (t?t.innerText:b.innerText).trim().slice(0,40)}})()", t)
    if not label:
        return "الاختيار اختفى"
    time.sleep(0.6)
    return f"اخترت: {label}" + (" وبعتّها" if cdp.evaluate(SUBMIT_JS, t) else "")


def writein(text):
    t = chat_target()
    res = asyncio.run(_session(t["webSocketDebuggerUrl"], [
        _ev("(()=>{const w=document.querySelector('[data-testid=ask-question-writein]');if(!w)return false;"
            "w.click();const e=w.matches('input,textarea,[contenteditable]')?w:w.querySelector('input,textarea,[contenteditable]');"
            "if(e)e.focus();return true})()"),
        ("Input.insertText", {"text": text}, 0.4),
        _ev(SUBMIT_JS),
    ]))
    if res is False:
        return "مفيش خانة كتابة في السؤال"
    return "بعتّ إجابتك" if res else "اتكتبت بس زرار Submit مش ظاهر"


# ---------------- self check ----------------
HEALTH_JS = r"""(()=>({
input: !!document.querySelector('[aria-label="Message input"]'),
send: !!document.querySelector('button[aria-label="Send message"]'),
model: !!document.querySelector('button[aria-label^="Select model"]'),
log: !!([...document.querySelectorAll('h1.sr-only')].find(h=>h.textContent.trim()=='Conversation Log')) || !document.querySelector('a[href^="/c/"]') || /what's next|what should we build/i.test(document.body.innerText),
convs: document.querySelectorAll('a[href^="/c/"]').length > 0
}))()"""


def health():
    """What works and what does not, in words the person can act on."""
    out = []
    try:
        page = cdp.main_page()
    except Exception:
        page = None
    out.append({"key": "port", "ok": bool(page), "label": "Antigravity مفتوح وجاهز للربط"})
    t = chat_target() if page else None
    out.append({"key": "panel", "ok": bool(t), "label": "لوحة الـ Agent ظاهرة"})
    h = {}
    if t:
        try:
            h = cdp.evaluate(HEALTH_JS, t) or {}
        except Exception:
            h = {}
    out.append({"key": "input", "ok": bool(h.get("input")), "label": "خانة الكتابة"})
    out.append({"key": "send", "ok": bool(h.get("send")), "label": "زرار الإرسال"})
    out.append({"key": "model", "ok": bool(h.get("model")), "label": "قايمة الموديلات"})
    out.append({"key": "convs", "ok": bool(h.get("convs")), "label": "قايمة المحادثات"})
    return out
