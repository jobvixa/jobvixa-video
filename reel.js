/* JobVixa reel renderer - shared by the admin page (browser) and the automatic video worker. */
(function (g) {
  var F = 'Outfit, Arial, sans-serif', FC = 'Anton, Impact, "Arial Narrow", sans-serif';
  function rr(c, x, y, w, h, r) { c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r); c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath(); }
  function sw(c, text, sp) { var w = 0; Array.from(text).forEach(function (ch) { w += c.measureText(ch).width + sp; }); return w - sp; }
  function sp_(c, text, cx, y, sp, mode) {
    var x = cx - sw(c, text, sp) / 2;
    Array.from(text).forEach(function (ch) { if (mode !== 'stroke') c.fillText(ch, x, y); if (mode !== 'fill') c.strokeText(ch, x, y); x += c.measureText(ch).width + sp; });
  }
  function wrap(c, text, maxW, sp) {
    var words = text.split(/\s+/), lines = [], cur = '';
    words.forEach(function (w) { var t = cur ? cur + ' ' + w : w; if (!cur || sw(c, t, sp) <= maxW) cur = t; else { lines.push(cur); cur = w; } });
    if (cur) lines.push(cur); return lines;
  }
  function eo(v) { v = Math.max(0, Math.min(1, v)); return 1 - Math.pow(1 - v, 3); }
  function eb(v) { v = Math.max(0, Math.min(1, v)); var s = 1.55; v = v - 1; return v * v * ((s + 1) * v + s) + 1; }
  function clean(v) { v = String(v == null ? '' : v).trim(); return /^(not specified|not mentioned|n\/a|none|null)$/i.test(v) ? '' : v; }
  function dateTxt(s) { return String(s || '').trim().replace(/\s+/g, '-').toUpperCase(); }

  /* Choose which details go into the video: at most 5 rows, most useful first, only what the job really has. */
  function rows(J) {
    var q = [];
    function add(key, type, text, pri, size) { text = String(text || '').trim(); if (text) q.push({ key: key, type: type, text: text.toUpperCase(), pri: pri, size: size }); }
    add('date', 'date', clean(J.lastDate) ? 'LAST DATE: ' + dateTxt(J.lastDate) : '', 1, 68);
    add('location', 'pin', clean(J.location), 2, 76);
    add('salary', 'orange', clean(J.salary), 3, 72);
    add('company', 'white', clean(J.company), 4, 68);
    add('qual', 'white', clean(J.qualification), 5, 54);
    add('contact', 'orange', clean(J.contact) ? 'CALL: ' + clean(J.contact) : '', 6, 62);
    add('type', 'white', clean(J.type), 7, 56);
    add('timing', 'white', clean(J.timings) ? 'TIMINGS: ' + clean(J.timings) : '', 8, 54);
    q.sort(function (a, b) { return a.pri - b.pri; }); q = q.slice(0, 5);
    var order = ['company', 'location', 'type', 'timing', 'salary', 'qual', 'contact', 'date'];
    q.sort(function (a, b) { return order.indexOf(a.key) - order.indexOf(b.key); });
    return q;
  }

  function fit(c, text, size, maxW, spc, min) {
    c.font = '400 ' + size + 'px ' + FC;
    while (sw(c, text, spc) > maxW && size > min) { size -= 2; c.font = '400 ' + size + 'px ' + FC; }
    if (sw(c, text, spc) > maxW) { while (text.length > 4 && sw(c, text + '...', spc) > maxW) text = text.slice(0, -1); text = text.trim() + '...'; }
    return { text: text, size: size };
  }

  /* Draws one frame at time t (seconds). The timeline is 17 s long, stretched to `seconds`. */
  function frame(c, t, seconds, J, mark, label) {
    var W = 1080, H = 1920, k = seconds / 17, R = rows(J), n = R.length;
    c.clearRect(0, 0, W, H); c.textAlign = 'left'; c.textBaseline = 'alphabetic';
    c.fillStyle = '#0D1F4E'; c.fillRect(0, 0, W, H);
    var sh = 520, g1 = c.createLinearGradient(0, 0, 0, sh); g1.addColorStop(0, 'rgba(255,140,0,1)'); g1.addColorStop(1, 'rgba(255,77,0,0)');
    c.fillStyle = g1; c.beginPath(); c.moveTo(W - 300, 0); c.lineTo(W, 0); c.lineTo(W - 120, sh); c.lineTo(W - 420, sh); c.closePath(); c.fill();
    var g2 = c.createLinearGradient(0, 0, 0, sh); g2.addColorStop(0, 'rgba(60,90,170,.9)'); g2.addColorStop(1, 'rgba(60,90,170,0)');
    c.fillStyle = g2; c.beginPath(); c.moveTo(W - 400, 0); c.lineTo(W - 335, 0); c.lineTo(W - 455, sh); c.lineTo(W - 520, sh); c.closePath(); c.fill();

    var lp = eb((t - 0.2 * k) / (0.9 * k));
    if (lp > 0) {
      c.save(); c.translate(315, 220); c.scale(lp, lp); c.translate(-315, -220);
      rr(c, 60, 150, 510, 140, 70); c.fillStyle = '#fff'; c.fill();
      if (mark && mark.complete && mark.naturalWidth) c.drawImage(mark, 88, 170, 100, 100);
      c.font = '700 72px ' + F; var jw = c.measureText('Job').width;
      c.fillStyle = '#0D1F4E'; c.fillText('Job', 208, 244); c.fillStyle = '#FF6B00'; c.fillText('Vixa', 208 + jw, 244); c.restore();
    }
    var tp = eo((t - 2.8 * k) / (0.7 * k)), lab = (label || 'We are hiring');
    if (tp > 0) {
      c.save(); c.globalAlpha = tp; c.font = '700 48px ' + F;
      var tw = c.measureText(lab).width + 80, tx = 40 - (1 - tp) * (tw + 80);
      rr(c, tx, 400, tw, 96, 48); c.fillStyle = '#FF6B00'; c.fill(); c.fillStyle = '#fff'; c.fillText(lab, tx + 40, 466); c.restore();
    }

    var title = String(J.title || 'Job Opportunity').toUpperCase(), size = 104, sp = 8, lines;
    c.font = '400 ' + size + 'px ' + FC; lines = wrap(c, title, 900, sp);
    while ((lines.length > (n >= 4 ? 2 : 3) || lines.some(function (l) { return sw(c, l, sp) > 940; })) && size > 52) { size -= 4; sp = Math.max(3, sp - 0.5); c.font = '400 ' + size + 'px ' + FC; lines = wrap(c, title, 900, sp); }
    var lh = Math.round(size * 1.2), top = n >= 4 ? 600 : 700, blockH = lines.length * lh, pt = eo((t - 5.5 * k) / (1.0 * k));
    if (pt > 0) {
      c.save(); c.globalAlpha = pt; c.translate(0, (1 - pt) * 40);
      c.strokeStyle = 'rgba(255,255,255,.7)'; c.lineWidth = 2;
      var lw = 0; lines.forEach(function (l) { lw = Math.max(lw, sw(c, l, sp)); });
      c.beginPath(); c.moveTo(540 - lw / 2, top - 30); c.lineTo(540 + lw / 2, top - 30); c.moveTo(540 - lw / 2, top + blockH + 10); c.lineTo(540 + lw / 2, top + blockH + 10); c.stroke();
      c.font = '400 ' + size + 'px ' + FC; c.lineJoin = 'round';
      lines.forEach(function (l, i) {
        var by = top + i * lh + size * 0.95; c.save(); c.transform(1, 0, -0.2, 1, by * 0.2, 0);
        c.lineWidth = 7; c.strokeStyle = '#FF6B00'; c.fillStyle = '#0D1F4E'; sp_(c, l, 540, by, sp, 'stroke'); sp_(c, l, 540, by, sp, 'fill');
        c.lineWidth = 2; c.strokeStyle = '#FFD2A8'; sp_(c, l, 540, by, sp, 'stroke'); c.restore();
      });
      c.restore();
    }

    /* detail rows: shown one by one, spaced to fit however many there are */
    var y0 = top + blockH + (n >= 4 ? 120 : 150), gap = n >= 4 ? Math.min(180, (1560 - y0) / n) : 190;
    var step = Math.min(2.0, 5.6 / Math.max(n, 1));
    R.forEach(function (r, i) {
      var y = y0 + i * gap, start = 7.6 * k + i * step * k, dur = (r.type === 'date' ? 1.1 : 0.8) * k, p = eo((t - start) / dur);
      if (p <= 0) return;
      var spc = 7, f = fit(c, r.text, r.size, r.type === 'pin' ? 800 : 940, spc, 36);
      c.save(); c.font = '400 ' + f.size + 'px ' + FC;
      if (r.type === 'date') {
        c.globalAlpha = Math.min(1, p * 2); c.translate(540, y - 30 + (1 - p) * 420); c.rotate((1 - p) * -1.5708);
        c.transform(1, 0, -0.2, 1, 0, 0); c.fillStyle = '#fff'; sp_(c, f.text, 0, 30, spc, 'fill');
      } else if (r.type === 'pin') {
        c.globalAlpha = p; c.translate((1 - p) * 60, 0);
        var tw2 = sw(c, f.text, spc), x0 = 540 - (tw2 + 70) / 2;
        c.fillStyle = '#E8383D'; c.beginPath(); c.arc(x0 + 22, y - f.size * 0.52, 20, Math.PI, 0); c.lineTo(x0 + 22, y - f.size * 0.52 + 48); c.closePath(); c.fill();
        c.fillStyle = '#fff'; c.beginPath(); c.arc(x0 + 22, y - f.size * 0.52, 7, 0, 6.3); c.fill();
        sp_(c, f.text, x0 + 70 + tw2 / 2, y, spc, 'fill');
      } else {
        c.globalAlpha = p; c.translate(0, (1 - p) * 50);
        if (r.type === 'orange') { c.transform(1, 0, -0.2, 1, y * 0.2, 0); c.fillStyle = '#FF6B00'; } else c.fillStyle = '#fff';
        sp_(c, f.text, 540, y, spc, 'fill');
      }
      c.restore();
    });

    var pf = eo((t - 15.3 * k) / (0.7 * k));
    if (pf > 0) {
      c.save(); c.globalAlpha = pf; c.translate(0, (1 - pf) * 40);
      rr(c, 60, 1605, 960, 100, 24); c.fillStyle = '#FF6B00'; c.fill();
      c.fillStyle = '#fff'; c.font = '700 40px ' + F; c.textAlign = 'center'; c.fillText('Apply now at ' + J.site, 540, 1670);
      c.textAlign = 'left'; c.font = '500 30px ' + F; c.fillStyle = '#C9D3EE'; c.fillText('Find Jobs. Build Future.', 60, 1765);
      c.textAlign = 'right'; c.fillText('@JobVixa', 1020, 1765); c.textAlign = 'left'; c.restore();
    }
  }
  g.jvReelFrame = frame; g.jvReelRows = rows;
})(typeof window !== 'undefined' ? window : this);
