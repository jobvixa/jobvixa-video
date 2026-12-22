#!/usr/bin/env python3
"""JobVixa video worker (runs on GitHub Actions).

  python render_video.py --diagnose   test the connection to the website step by step
  python render_video.py --check      is there a video waiting? (never fails on an empty queue; fails loudly on API errors)
  python render_video.py              render waiting videos (or JOB_ID) and upload them
  python render_video.py --job-json job.json --out out.mp4   local render test, no website

Environment: SITE_URL, WORKER_KEY (GitHub Secrets), optional JOB_ID, MUSIC=0
"""
import os, sys, re, json, base64, subprocess, time, uuid, urllib.request, urllib.parse, urllib.error, socket

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jv_aes import cbc_decrypt

HERE = os.path.dirname(os.path.abspath(__file__))
KEY = os.environ.get('WORKER_KEY', '').strip()
FPS = 30
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 JobVixaWorker/2.0'


def normalise_site(raw):
    s = (raw or '').strip().strip('"\'')
    if not s: return ''
    if not re.match(r'^https?://', s, re.I): s = 'https://' + s
    s = re.sub(r'/automation(/api\.php)?/?(\?.*)?$', '', s, flags=re.I)
    return s.rstrip('/')


STATE = {'base': normalise_site(os.environ.get('SITE_URL', '')), 'cookies': {}, 'solved': 0}


def redact(text):
    text = str(text)
    if KEY: text = text.replace(KEY, '***')
    return re.sub(r'([?&]key=)[^&\s]+', r'\1***', text)


class ApiError(Exception):
    """kind: network | challenge | blocked | not_found | redirect | php_error | html | empty | auth | server | http | invalid"""
    def __init__(self, kind, message, detail=''):
        Exception.__init__(self, message); self.kind = kind; self.detail = detail


class Resp(object):
    def __init__(self, status, headers, body, url, chain):
        self.status = status; self.headers = headers; self.body = body; self.url = url; self.chain = chain
    @property
    def text(self): return self.body.decode('utf-8', 'replace')
    @property
    def from_our_api(self): return 'x-jobvixa-api' in self.headers


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None


OPENER = urllib.request.build_opener(_NoRedirect())


def http_call(method, url, data=None, headers=None, timeout=30, max_redirects=4):
    """One HTTP call. Redirects are followed by hand so a POST upload is never silently turned into a GET."""
    chain = []
    for _ in range(max_redirects + 1):
        h = {'User-Agent': UA, 'Accept': 'application/json, */*;q=0.5'}; h.update(headers or {})
        if STATE['cookies']: h['Cookie'] = '; '.join('%s=%s' % kv for kv in STATE['cookies'].items())
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            r = OPENER.open(req, timeout=timeout); status = r.status; hdrs = {k.lower(): v for k, v in r.headers.items()}; body = r.read()
        except urllib.error.HTTPError as e:
            status = e.code; hdrs = {k.lower(): v for k, v in e.headers.items()}
            try: body = e.read()
            except Exception: body = b''
        except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
            raise ApiError('network', 'Could not connect to the website: %s' % redact(getattr(e, 'reason', e)))
        if status in (301, 302, 303, 307, 308) and hdrs.get('location'):
            new = urllib.parse.urljoin(url, hdrs['location']); chain.append('%s -> %s' % (status, redact(urllib.parse.urlsplit(new)._replace(query='').geturl())))
            if urllib.parse.urlsplit(url).scheme == 'http' and urllib.parse.urlsplit(new).scheme == 'https':
                STATE['base'] = re.sub(r'^http://', 'https://', STATE['base'])          # fix a http:// SITE_URL for later calls
            url = new; continue
        return Resp(status, hdrs, body, url, chain)
    raise ApiError('redirect', 'Too many redirects: ' + ' | '.join(chain))


def is_challenge(body):
    t = body[:6000]
    return (b'slowAES' in t) or (b'/aes.js' in t) or (b'__test' in t and b'toNumbers' in t)


def solve_challenge(body, url):
    """InfinityFree's 'browser check': a page whose JavaScript computes a cookie. We compute the same cookie."""
    nums = re.findall(rb'toNumbers\("([0-9a-fA-F]+)"\)', body)
    if len(nums) < 3: raise ApiError('challenge', "InfinityFree's browser-check page appeared but its format was not recognised.")
    a, b, c = [bytes.fromhex(n.decode()) for n in nums[:3]]
    STATE['cookies']['__test'] = cbc_decrypt(c, a, b).hex(); STATE['solved'] += 1


def diagnose(resp):
    """Say WHERE a non-JSON answer came from."""
    t = resp.text; low = t.lower(); snippet = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', t)).strip()[:240]
    server = resp.headers.get('server', '?')
    if not t.strip(): return 'empty', 'The website sent an EMPTY answer (HTTP %d). A PHP crash or a host timeout.' % resp.status, snippet
    if is_challenge(resp.body): return 'challenge', "InfinityFree browser-check (JavaScript cookie) page.", snippet
    if re.search(r'database connection failed|setup not finished', low): return 'php_error', 'The website could not reach its MySQL database.', snippet
    if re.search(r'(fatal error|parse error|warning:|notice:|deprecated:|stack trace)', low): return 'php_error', 'PHP printed an error instead of JSON.', snippet
    if resp.status == 403: return 'blocked', 'HTTP 403 from the host firewall/WAF (server: %s), not from JobVixa PHP.' % server, snippet
    if resp.status == 404: return 'not_found', 'HTTP 404: automation/api.php not found. Check SITE_URL (domain only) and that the file was uploaded.', snippet
    if resp.status in (301, 302, 303, 307, 308): return 'redirect', 'Redirect to %s that could not be followed.' % redact(resp.headers.get('location', '?')), snippet
    if resp.status >= 500: return 'server', 'HTTP %d server error (server: %s).' % (resp.status, server), snippet
    return 'html', 'The website answered with a normal web page (HTTP %d), not the API.' % resp.status, snippet


def multipart(fields):
    b = uuid.uuid4().hex; parts = []
    for name, (fname, blob) in fields.items():
        parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: video/mp4\r\n\r\n' % (b, name, fname)).encode() + blob + b'\r\n')
    return b''.join(parts) + ('--%s--\r\n' % b).encode(), 'multipart/form-data; boundary=' + b


def api(action, params=None, files=None, timeout=60, key=None, send_key=True, attempts=3):
    """Call automation/api.php. Always returns a dict with ok=True, or raises ApiError. An API failure is never an empty result."""
    if not STATE['base']: raise ApiError('invalid', 'SITE_URL secret is empty.')
    last = None
    for attempt in range(attempts):
        if attempt: time.sleep((0, 3, 8)[min(attempt, 2)])
        q = {'action': action, 'i': '1'}; q.update(params or {})
        k = KEY if key is None else key
        headers = {}
        if send_key and k: q['key'] = k; headers['X-Worker-Key'] = k
        url = STATE['base'] + '/automation/api.php?' + urllib.parse.urlencode(q)
        data = None
        if files: data, headers['Content-Type'] = multipart(files)
        try:
            resp = http_call('POST' if files else 'GET', url, data=data, headers=headers, timeout=timeout)
            for _ in range(2):                                   # answer InfinityFree's browser check, then repeat the same call
                if is_challenge(resp.body) and STATE['solved'] < 6:
                    solve_challenge(resp.body, resp.url); resp = http_call('POST' if files else 'GET', url, data=data, headers=headers, timeout=timeout)
                else: break
        except ApiError as e:
            last = e
            if e.kind == 'network' and attempt < attempts - 1: continue
            raise
        j = None
        try: j = json.loads(resp.text)
        except ValueError: pass
        if isinstance(j, dict):
            if resp.status == 401: raise ApiError('auth', 'API says: %s (%s)' % (j.get('message', 'unauthorised'), j.get('error', '')))
            if resp.status >= 500 and attempt < attempts - 1: last = ApiError('server', str(j.get('message'))); continue
            if resp.status >= 400 or j.get('ok') is False: raise ApiError('http', 'API error %d: %s' % (resp.status, j.get('message') or j.get('error')), json.dumps(j)[:300])
            return j
        kind, hint, snip = diagnose(resp)
        last = ApiError(kind, hint, 'HTTP %d | content-type: %s | server: %s | from JobVixa PHP: %s | redirects: %s | page text: %s' % (
            resp.status, resp.headers.get('content-type', '?'), resp.headers.get('server', '?'), 'yes' if resp.from_our_api else 'no',
            ' ; '.join(resp.chain) or 'none', redact(snip)))
        if kind in ('server', 'empty', 'network') and attempt < attempts - 1: continue
        raise last
    raise last or ApiError('network', 'No answer from the website.')


def explain(e):
    print('::error::' + redact(str(e)))
    print('  kind  :', e.kind)
    if e.detail: print('  detail:', redact(e.detail))
    tips = {
        'challenge': 'InfinityFree browser check could not be passed automatically. Open SITE_URL/automation/api.php?action=ping in a phone browser: if it shows JSON, the file is fine and the host is rate-limiting GitHub.',
        'blocked': 'The host firewall refused GitHub. Check InfinityFree Control Panel > Security / ModSecurity, or send me this log.',
        'not_found': 'SITE_URL must be only the domain, e.g. https://jobvixa.site.je (no /admin, no /automation). Re-upload automation/api.php.',
        'php_error': 'Upload the new automation/api.php; then open Admin > Automation to confirm the database works.',
        'auth': 'WORKER_KEY secret must equal the key in Admin > Automation > Values for the GitHub worker (no spaces).',
        'network': 'GitHub could not reach the site (timeout/DNS). Check SITE_URL spelling; the free host may be down.',
        'empty': 'PHP crashed or timed out on the host. Open Admin > Automation > Run connection test.',
    }
    if e.kind in tips: print('  fix   :', tips[e.kind])


def music_filter(seconds):
    # original synthesized pad (no licensing issues): soft chord with slow tremolo, fade in/out
    return ("[1:a][2:a][3:a][4:a]amix=inputs=4:normalize=0,volume=0.6,tremolo=f=0.25:d=0.35,lowpass=f=1600,"
            "afade=t=in:d=1.5,afade=t=out:st=%.2f:d=2,aformat=sample_rates=44100:channel_layouts=stereo[a]" % (seconds - 2))


def render(job, out_path):
    from playwright.sync_api import sync_playwright
    seconds = int(job.get('seconds') or 17); total = seconds * FPS
    reel_js = open(os.path.join(HERE, 'reel.js'), encoding='utf-8').read()
    mark = base64.b64encode(open(os.path.join(HERE, 'mark.png'), 'rb').read()).decode()
    html = ('<html><head><link href="https://fonts.googleapis.com/css2?family=Anton&family=Outfit:wght@500;700&display=swap" rel="stylesheet"></head>'
            '<body style="margin:0"><canvas id="c" width="1080" height="1920"></canvas></body></html>')
    cmd = ['ffmpeg', '-y', '-v', 'error', '-f', 'image2pipe', '-framerate', str(FPS), '-c:v', 'mjpeg', '-i', '-']
    music = os.environ.get('MUSIC', '1') != '0'
    if music:
        for f in (220.0, 277.18, 329.63, 440.0): cmd += ['-f', 'lavfi', '-t', str(seconds), '-i', 'sine=f=%s:sample_rate=44100' % f]
        cmd += ['-filter_complex', music_filter(seconds), '-map', '0:v', '-map', '[a]']
    cmd += ['-c:v', 'libx264', '-preset', 'medium', '-profile:v', 'high', '-level', '4.0', '-crf', '22', '-maxrate', '3500k', '-bufsize', '7000k',
            '-pix_fmt', 'yuv420p', '-r', str(FPS)]
    if music: cmd += ['-c:a', 'aac', '-b:a', '128k', '-shortest']
    cmd += ['-movflags', '+faststart', out_path]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={'width': 1080, 'height': 1920})
        pg.set_content(html); pg.add_script_tag(content=reel_js)
        pg.evaluate("m=>{window.mark=new Image();window.mark.src='data:image/png;base64,'+m;return new Promise(r=>{window.mark.onload=r})}", mark)
        pg.evaluate("Promise.all([document.fonts.load('400 80px Anton'),document.fonts.load('700 56px Outfit'),document.fonts.load('500 30px Outfit')]).catch(()=>{})")
        pg.wait_for_timeout(800)
        for i in range(total):
            d = pg.evaluate("([J,t,s])=>{var c=document.getElementById('c');jvReelFrame(c.getContext('2d'),t,s,J,window.mark,'We are hiring');return c.toDataURL('image/jpeg',0.92).split(',')[1]}",
                            [job, min(i / FPS, seconds), seconds])
            ff.stdin.write(base64.b64decode(d))
        b.close()
    ff.stdin.close()
    if ff.wait() != 0: raise RuntimeError('ffmpeg failed')


def pick_work():
    one = os.environ.get('JOB_ID', '').strip()
    if one:
        if not one.isdigit(): raise ApiError('invalid', 'JOB_ID must be a number, got: %r' % one)
        return [int(one)]
    return [int(x) for x in api('next').get('jobs', [])]


def cmd_diagnose():
    ok = True
    print('Site host :', urllib.parse.urlsplit(STATE['base']).netloc or '(SITE_URL missing)')
    print('Key length:', len(KEY), '(value hidden)')
    steps = [('1 ping (no key)        ', lambda: api('ping', send_key=False, attempts=2)),
             ('2 wrong key is refused  ', None),
             ('3 diag (real key)       ', lambda: api('diag')),
             ('4 next (waiting videos) ', lambda: api('next'))]
    for name, fn in steps:
        try:
            if fn is None:
                try: api('next', key='wrong-key-test', attempts=1); print('FAIL', name, 'the API accepted a wrong key'); ok = False
                except ApiError as e:
                    if e.kind == 'auth': print('PASS', name, 'API answered JSON 401 for a wrong key')
                    else: raise
                continue
            r = fn(); extra = ''
            if 'service' in r: extra = r['service']
            if 'jobs' in r: extra = 'waiting job ids: %s' % r['jobs']
            if 'php_version' in r: extra = 'PHP %s, upload_max_filesize=%s, post_max_size=%s, db=%s, videos_dir_writable=%s, pending_video_tasks=%s, fb=%s ig=%s wa=%s ai=%s' % (
                r['php_version'], r['upload_max_filesize'], r['post_max_size'], r['database'], r['videos_dir_writable'], r['pending_video_tasks'],
                r['facebook_configured'], r['instagram_configured'], r['whatsapp_configured'], r['ai_provider'] + ('+key' if r['ai_key_saved'] else ',NO KEY'))
            print('PASS', name, extra)
        except ApiError as e:
            ok = False; print('FAIL', name); explain(e)
            if e.kind in ('challenge', 'blocked', 'not_found', 'network', 'empty', 'php_error') and name.startswith('1'): break
    print('browser-check cookies answered:', STATE['solved'])
    sys.exit(0 if ok else 1)


def cmd_check():
    try: ids = pick_work()
    except ApiError as e: explain(e); sys.exit(1)
    work = 'true' if ids else 'false'
    print('Waiting videos:', ids or 'none'); print('work=' + work)
    gh = os.environ.get('GITHUB_OUTPUT')
    if gh: open(gh, 'a').write('work=' + work + '\n')


def cmd_run():
    failed = 0
    try: ids = pick_work()
    except ApiError as e: explain(e); sys.exit(1)
    print('Jobs to render:', ids or 'none')
    for jid in ids:
        try:
            r = api('job', {'id': jid}); job = r['job']
            out = os.path.join(HERE, 'job-%d.mp4' % jid); t0 = time.time(); render(job, out)
            size = os.path.getsize(out); print('job %d: rendered %.1f MB in %.0fs' % (jid, size / 1e6, time.time() - t0))
            if size < 20000: raise RuntimeError('rendered file is suspiciously small')
            up = api('upload_video', {'id': jid}, files={'video': ('job-%d.mp4' % jid, open(out, 'rb').read())}, timeout=300)
            print('job %d: uploaded -> posting status: %s' % (jid, json.dumps(up.get('posted', {}))[:200]))
            for wait in (45, 90, 120):          # Instagram needs a minute or two to process a Reel
                if not any(v in ('processing', 'retry') for v in (up.get('posted') or {}).values()): break
                time.sleep(wait); up = api('run', {'id': jid}); print('job %d: posting check: %s' % (jid, json.dumps(up.get('posted', {}))[:200]))
        except Exception as e:
            failed += 1; print('::error::Job %d failed: %s' % (jid, redact(e)))
            if isinstance(e, ApiError): explain(e)
            try: api('fail', {'id': jid, 'msg': redact(e)[:300]}, attempts=2)
            except Exception as e2: print('could not report the failure to the website:', redact(e2))
    sys.exit(1 if failed else 0)


def main():
    a = sys.argv[1:]
    print('JobVixa video worker v2.1 | Python', sys.version.split()[0])
    if '--job-json' in a:                       # local test, no website needed
        job = json.load(open(a[a.index('--job-json') + 1])); out = a[a.index('--out') + 1] if '--out' in a else 'out.mp4'
        t = time.time(); render(job, out); print('rendered', out, round(time.time() - t, 1), 's'); return
    if not STATE['base'] or not KEY:
        print('::error::GitHub Secrets SITE_URL and/or WORKER_KEY are empty. Add them in Settings > Secrets and variables > Actions.'); sys.exit(1)
    if '--diagnose' in a: cmd_diagnose()
    elif '--check' in a: cmd_check()
    else: cmd_run()


if __name__ == '__main__': main()
