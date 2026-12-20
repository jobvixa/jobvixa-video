#!/usr/bin/env python3
"""JobVixa video worker: renders the 9:16 job video (same code as the website) and uploads it to the site.
Usage on GitHub Actions: python render_video.py          (reads SITE_URL, WORKER_KEY, optional JOB_ID)
Local test:              python render_video.py --job-json job.json --out out.mp4
Check only:              python render_video.py --check  (prints work=true/false for the workflow)"""
import os, sys, json, base64, subprocess, time, uuid, urllib.request, urllib.parse, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.environ.get('SITE_URL', '').rstrip('/')
KEY = os.environ.get('WORKER_KEY', '')
FPS = 30


def api(action, params=None, files=None, timeout=120):
    q = {'action': action, 'key': KEY, 'i': '1'}; q.update(params or {})
    url = SITE + '/automation/api.php?' + urllib.parse.urlencode(q)
    data = None; headers = {'User-Agent': 'JobVixaWorker/1.0'}
    if files:
        b = uuid.uuid4().hex; parts = []
        for name, (fname, blob) in files.items():
            parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: video/mp4\r\n\r\n' % (b, name, fname)).encode() + blob + b'\r\n')
        data = b''.join(parts) + ('--%s--\r\n' % b).encode(); headers['Content-Type'] = 'multipart/form-data; boundary=' + b
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: body = r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e: body = e.read().decode('utf-8', 'replace')
    try: return json.loads(body)
    except ValueError: raise RuntimeError('Site did not return JSON (blocked by host?): ' + body[:200])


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


def main():
    a = sys.argv[1:]
    if '--job-json' in a:   # local test, no website
        job = json.load(open(a[a.index('--job-json') + 1])); out = a[a.index('--out') + 1] if '--out' in a else 'out.mp4'
        t = time.time(); render(job, out); print('rendered', out, round(time.time() - t, 1), 's'); return
    if not SITE or not KEY: print('SITE_URL and WORKER_KEY are required'); sys.exit(1)
    one = os.environ.get('JOB_ID', '').strip()
    if '--check' in a:
        work = bool(one) or bool(api('next').get('jobs'))
        print('work=' + ('true' if work else 'false'))
        gh = os.environ.get('GITHUB_OUTPUT')
        if gh: open(gh, 'a').write('work=' + ('true' if work else 'false') + '\n')
        return
    ids = [int(one)] if one else api('next').get('jobs', [])
    for jid in ids:
        try:
            r = api('job', {'id': jid})
            if not r.get('ok'): raise RuntimeError(r.get('error', 'cannot load job'))
            out = os.path.join(HERE, 'job-%d.mp4' % jid); render(r['job'], out)
            size = os.path.getsize(out); print('job', jid, 'video', size, 'bytes')
            up = api('upload_video', {'id': jid}, files={'video': ('job-%d.mp4' % jid, open(out, 'rb').read())}, timeout=300)
            print('upload:', json.dumps(up)[:300])
            if not up.get('ok'): raise RuntimeError('upload rejected: ' + str(up.get('error')))
            for wait in (45, 90, 120):   # Instagram needs a minute or two to process the Reel
                time.sleep(wait); rr = api('run', {'id': jid}); print('posting check:', json.dumps(rr)[:200])
                if not any(v in ('processing', 'retry') for v in (rr.get('posted') or {}).values()): break
        except Exception as e:
            print('FAILED job', jid, e)
            try: api('fail', {'id': jid, 'msg': str(e)[:300]})
            except Exception as e2: print('could not report failure:', e2)


if __name__ == '__main__': main()
