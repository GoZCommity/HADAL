'use strict';
const KEY = new URLSearchParams(location.search).get('k'), A = {jobs: new Map(), s: {}, state: {}, native: false};
const h = (t, p, ...c) => {
  const [tag, ...cl] = t.split('.'), e = document.createElement(tag || 'div'); if (cl.length) e.className = cl.join(' ');
  if (p && (typeof p !== 'object' || p instanceof Node || Array.isArray(p))) { c.unshift(p); p = null }
  for (const k in p || {}) { const v = p[k]; if (v == null || v === false) continue; if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (k === 'style') e.style.cssText = v; else if (k in e && k !== 'list') e[k] = v; else e.setAttribute(k, v) }
  e.append(...c.flat(9).filter(x => x != null && x !== false)); return e;
};
const icon = n => { const g = GLYPH[ICON[n] || n] || GLYPH['dots-three'], NS = 'http://www.w3.org/2000/svg', s = document.createElementNS(NS, 'svg'); s.setAttribute('viewBox', '0 0 256 256'); s.setAttribute('class', 'ic'); s.setAttribute('aria-hidden', 'true'); g.forEach((d, i) => { if (!d) return; const p = document.createElementNS(NS, 'path'); p.setAttribute('d', d); if (!i) p.setAttribute('class', 'a'); s.append(p) }); return s };
const $ = (s, r = document) => r.querySelector(s), put = (e, ...c) => (e.replaceChildren(...c.flat(9).filter(x => x != null && x !== false)), e);
const sleep = ms => new Promise(r => setTimeout(r, ms)), clamp = (x, a, b) => Math.max(a, Math.min(b, x)), pad2 = n => String(n).padStart(2, '0');
const size = b => { if (!b) return '0 B'; const i = Math.min(4, Math.floor(Math.log10(b) / 3)); return (b / 10 ** (3 * i)).toFixed(i && b / 10 ** (3 * i) < 100 ? 1 : 0) + ' ' + ['B', 'KB', 'MB', 'GB', 'TB'][i] };
const dur = s => { s = Math.max(0, s); const H = Math.floor(s / 3600), M = Math.floor(s / 60) % 60, S = s % 60; return (H ? H + ':' + pad2(M) : M) + ':' + pad2(Math.floor(S)) };
const tsec = v => String(v).split(':').reduce((a, x) => a * 60 + (parseFloat(x) || 0), 0);
const fileURL = p => `/file?k=${encodeURIComponent(KEY)}&path=${encodeURIComponent(p)}`;
async function raw(path, body, hd = {}) { return fetch(path, {method: 'POST', headers: {'X-Key': KEY, ...hd}, body}) }
async function api(name, args = {}) {
  let r; try { r = await (await raw('/api/' + name, JSON.stringify(args))).json() } catch { throw Error('Tanto lost its connection. Restart the app.') }
  if (!r.ok) throw Error(r.error); return r.data;
}
/* events */
const bus = {}; const on = (k, f) => { (bus[k] ||= new Set).add(f); return () => bus[k].delete(f) }, fire = (k, d) => (bus[k] || []).forEach(f => f(d));
(async () => { let since = -1, bad = 0; for (; ;) { try { const j = await (await raw('/api/events', JSON.stringify({since}))).json(); since = j.seq; bad = 0; for (const e of j.events) { if (e.kind === 'job') A.jobs.set(e.job.id, e.job); if (e.kind === 'rec') A.state = e.state; fire(e.kind, e) } } catch { bad++; await sleep(Math.min(5000, 400 * bad)) } } })();
let tbox; const toast = (t, bad) => { tbox ||= document.body.appendChild(h('div.toasts', {role: 'status'})); const e = h('div' + (bad ? '.bad' : ''), String(t)); tbox.append(e); while (tbox.children.length > 4) tbox.firstChild.remove(); setTimeout(() => e.remove(), bad ? 6500 : 2600) };
const fail = e => toast(e.message || e, true), guard = f => async (...a) => { try { return await f(...a) } catch (e) { fail(e) } };
const busy = (b, f) => guard(async () => { if (b.disabled) return; b.disabled = true; try { return await f() } finally { b.disabled = false } });
const btn = (label, f, cls = '') => { const b = h('button.btn' + cls, {type: 'button'}, label); b.onclick = busy(b, () => f(b)); return b };
async function copy(t) { try { await navigator.clipboard.writeText(t) } catch { await api('clip_set', {t}) } toast('Copied') }
const copyBtn = (f, l = 'Copy', c = '.g.s') => btn(l, () => copy(typeof f === 'function' ? f() : f), c);
const store = (k, d) => A.s.store?.[k] ?? d, keep = (k, v) => { (A.s.store ||= {})[k] = v; clearTimeout(keep[k]); keep[k] = setTimeout(() => api('store', {key: k, value: v}).catch(() => 0), 400) };
const setting = p => { Object.assign(A.s, p); return api('settings', {patch: p}) };
function ask(title, text, yes = 'Continue') { return new Promise(r => { const done = v => { o.remove(); r(v) }, y = h('button.btn', {onclick: () => done(true)}, yes), o = h('div.ov', {onkeydown: e => e.key === 'Escape' && done(false), onclick: e => e.target === o && done(false)}, h('div.pal', {role: 'alertdialog'}, h('h3', title), h('p', text), h('div.bar', h('button.btn.g', {onclick: () => done(false)}, 'Cancel'), y))); document.body.append(o); y.focus() }) }

/* ---------- form fields: [type, key, label, default, extra, when] ---------- */
const rng = (k, l, d, min, max, step = 1, unit = '', when) => ({t: 'rng', k, l, d, min, max, step, unit, when}), sel = (k, l, d, o, when) => ({t: 'sel', k, l, d, o, when}), txt = (k, l, d = '', ph = '', when) => ({t: 'txt', k, l, d, ph, when}), area = (k, l, d = '', ph = '', when) => ({t: 'area', k, l, d, ph, when}),
  chk = (k, l, d = false, when) => ({t: 'chk', k, l, d, when}), colr = (k, l, d, when) => ({t: 'col', k, l, d, when}), num = (k, l, d, ph = '', when) => ({t: 'num', k, l, d, ph, when}), fil = (k, l, kind, when) => ({t: 'fil', k, l, d: '', kind, when}), tim = (k, l, d = '', ph = 'm:ss') => ({t: 'txt', k, l, d, ph, time: 1});
function form(defs, change = () => 0, init = {}) {
  const v = {}, el = h('div', {style: 'display:contents'}), rows = [], set = {};
  const upd = () => { rows.forEach(([d, r]) => d.when && (r.hidden = !d.when(v), r.style.display = r.hidden ? 'none' : '')); change(v) };
  for (const d of defs) {
    v[d.k] = init[d.k] ?? d.d; let r; const id = 'f' + Math.random().toString(36).slice(2), S = x => { v[d.k] = x; upd() };
    if (d.t === 'rng') { const o = h('output'), i = h('input', {type: 'range', id, min: d.min, max: d.max, step: d.step, value: v[d.k]}), p = () => { o.textContent = +i.value + (d.unit && ' ' + d.unit); i.style.setProperty('--v', (i.value - d.min) / (d.max - d.min) * 100 + '%') }; i.oninput = () => { p(); S(+i.value) }; p(); set[d.k] = x => { i.value = x; p(); S(+i.value) }; r = h('div.f', h('label', {htmlFor: id}, d.l, o), i) }
    else if (d.t === 'sel') {
      const seg = d.o.length <= 5 && d.o.reduce((a, x) => a + (x[1] ?? x).length, 0) < 44;
      if (seg) { const bs = d.o.map(x => { const [val, lab] = Array.isArray(x) ? x : [x, x]; return h('button', {type: 'button', className: val === v[d.k] ? 'on' : '', ariaPressed: String(val === v[d.k]), onclick: () => set[d.k](val), _v: val}, lab) }); bs.forEach((b, i) => b._v = Array.isArray(d.o[i]) ? d.o[i][0] : d.o[i]); set[d.k] = x => { bs.forEach(b => (b.classList.toggle('on', b._v === x), b.ariaPressed = String(b._v === x))); S(x) }; r = h('div.f', h('div.lb', d.l), h('div.seg', {role: 'group', ariaLabel: d.l}, bs)) }
      else { const s = h('select.in', {id, onchange: () => S(d.o[s.selectedIndex][0] ?? d.o[s.selectedIndex])}, d.o.map(x => h('option', {value: Array.isArray(x) ? x[0] : x}, Array.isArray(x) ? x[1] : x))); s.value = v[d.k]; set[d.k] = x => { s.value = x; S(x) }; r = h('div.f', h('label', {htmlFor: id}, d.l), s) }
    } else if (d.t === 'chk') { const i = h('input', {type: 'checkbox', checked: v[d.k], onchange: () => S(i.checked)}); set[d.k] = x => { i.checked = x; S(x) }; r = h('label.chk', i, d.l) }
    else if (d.t === 'col') { const c = h('input', {type: 'color', value: v[d.k], ariaLabel: d.l}), t = h('input.in.mono', {id, value: v[d.k], spellcheck: false}); c.oninput = () => { t.value = c.value; S(c.value) }; t.oninput = () => { if (/^#[0-9a-f]{6}$/i.test(t.value)) { c.value = t.value; S(t.value) } }; set[d.k] = x => { c.value = t.value = x; S(x) }; r = h('div.f', h('label', {htmlFor: id}, d.l), h('div.colr', c, t)) }
    else if (d.t === 'fil') { const b = h('button.btn.g', {type: 'button'}, 'Choose…'), n = h('span.note'); const s = f => { v[d.k] = f?.path || ''; n.textContent = f?.name || 'None'; upd() }; b.onclick = guard(async () => { const f = await choose(d.kind, false); if (f[0]) s(f[0]) }); n.textContent = 'None'; set[d.k] = s; r = h('div.f', h('div.lb', d.l), h('div.bar', b, n)) }
    else { const i = h((d.t === 'area' ? 'textarea' : 'input') + '.in', {id, value: v[d.k] ?? '', placeholder: d.ph || '', type: d.t === 'num' ? 'number' : d.t === 'area' ? undefined : 'text', step: 'any', oninput: () => S(d.t === 'num' ? (i.value === '' ? '' : +i.value) : i.value)}); set[d.k] = x => { i.value = x; S(d.t === 'num' ? +x : x) }; r = h('div.f', h('label', {htmlFor: id}, d.l), i) }
    rows.push([d, r]); el.append(r);
  }
  rows.forEach(([d, r]) => d.when && (r.hidden = !d.when(v), r.style.display = r.hidden ? 'none' : '')); return {el, v, set, row: k => rows.find(x => x[0].k === k)?.[1]};
}

/* ---------- files ---------- */
const KIND = {video: 'mp4 mkv mov avi webm wmv flv m4v ts mpg mpeg 3gp gif', audio: 'mp3 wav flac m4a ogg opus aac wma m4r aiff', image: 'png jpg jpeg webp bmp gif tif tiff ico avif', pdf: 'pdf', subs: 'srt ass vtt', zip: 'zip rar 7z tar gz bz2 xz'}; KIND.visual = KIND.video + ' ' + KIND.image;
const extOf = n => (n.split('.').pop() || '').toLowerCase(), kindOf = n => { const e = extOf(n); return e === 'gif' ? 'image' : Object.keys(KIND).find(k => KIND[k].split(' ').includes(e)) || 'other' };
const accepts = (kind, n) => !kind || kind === 'any' || (kind === 'media' ? KIND.video + ' ' + KIND.audio : kind === 'hasaudio' ? KIND.video + ' ' + KIND.audio : KIND[kind]).split(' ').includes(extOf(n));
async function upload(list) { const r = []; for (const f of list) { const j = await (await raw('/upload?n=' + encodeURIComponent(f.name), f)).json(); if (!j.ok) throw Error(j.error); r.push(...j.data) } return r }
async function choose(kind = 'any', multi = true) {
  const ex = kind === 'any' ? null : (kind === 'media' || kind === 'hasaudio' ? KIND.video + ' ' + KIND.audio : KIND[kind]).split(' ');
  if (A.native) { const p = await api('pick', {multi, types: ex ? [`${['media', 'hasaudio', 'visual'].includes(kind) ? 'Media' : kind[0].toUpperCase() + kind.slice(1)} files (${ex.map(x => '*.' + x).join(';')})`, 'All files (*.*)'] : null}); return p.length ? api('fileinfo', {paths: p}) : [] }
  return new Promise((r, j) => { const i = h('input', {type: 'file', multiple: multi, accept: ex ? ex.map(x => '.' + x).join(',') : ''}); i.onchange = () => upload(i.files).then(r, j); i.oncancel = () => r([]); i.click() });
}
async function chooseFolder() { if (A.native) return (await api('pick', {folder: true}))[0]; const p = prompt('Folder path'); return p || undefined }
function folderField(label, k, cb) { const i = h('input.in', {value: store(k, ''), placeholder: 'C:\\Users\\You\\Downloads', ariaLabel: label, oninput: () => keep(k, i.value.trim()), onchange: () => cb?.(i.value.trim())}); const el = h('div.f', h('div.lb', label), h('div', {style: 'display:flex;gap:8px'}, i, btn('Browse', async () => { const p = await chooseFolder(); if (p) { i.value = p; keep(k, p); cb?.(p) } }, '.g'))); return {el, get v() { return i.value.trim() }, set v(x) { i.value = x }} }
/* where dropped or pasted files should go: the open tool registers itself here */
let taker = null; const take = f => { taker = f };
async function incoming(files) { if (!files.length) return; if (taker && await taker(files)) return; fire('orphan', files) }
on('drop', guard(async e => { document.body.classList.remove('dropall'); incoming(await api('fileinfo', {paths: e.paths})) }));
let dragN = 0; addEventListener('dragenter', e => { if (e.dataTransfer?.types.includes('Files')) { dragN++; document.body.classList.add('dropall') } }); addEventListener('dragleave', () => { if (--dragN <= 0) { dragN = 0; document.body.classList.remove('dropall') } }); addEventListener('dragover', e => e.preventDefault()); addEventListener('drop', () => { dragN = 0; document.body.classList.remove('dropall') }, true);
addEventListener('drop', guard(async e => { e.preventDefault(); dragN = 0; document.body.classList.remove('dropall'); const F = e.dataTransfer.files; if (!F.length) return; if (!A.native) return incoming(await upload(F)); const names = [...F].map(f => f.name); chrome.webview.postMessageWithAdditionalObjects('FilesDropped', F); incoming(await api('dropped', {names})) }));
addEventListener('paste', guard(async e => { const f = [...e.clipboardData?.files || []]; if (!f.length) return; e.preventDefault(); incoming(await upload(f.map(x => x.name && x.name !== 'image.png' ? x : new File([x], 'pasted.png', {type: x.type})))) }));

/* ---------- output rendering ---------- */
function preview(o, max) { const k = kindOf(o.name); if (o.dir) return null; if (k === 'image' && extOf(o.name) !== 'tif') return h('img.pv', {src: fileURL(o.path), alt: o.name, loading: 'lazy'}); if (k === 'video') return h('video.pv', {src: fileURL(o.path), controls: true, preload: 'metadata'}); if (k === 'audio') return h('audio', {src: fileURL(o.path), controls: true, preload: 'metadata'}); return null }
function outCard(o, small) {
  const k = kindOf(o.name); return h('div.out', !small && preview(o), h('div.nm', h('b', o.name), h('small', o.dir ? 'Folder' : size(o.size))),
    h('div.bar', btn(o.dir ? 'Open folder' : 'Open', () => api('open', {path: o.path}), '.s'), !o.dir && btn('Show in folder', () => api('reveal', {path: o.path}), '.g.s'), !o.dir && btn('Copy file', async () => { await api('copyfile', {paths: [o.path]}); toast('Copied. Paste it into Discord or a folder.') }, '.g.s'), k === 'image' && btn('Copy picture', async () => { await api('copyimage', {path: o.path}); toast('Picture copied') }, '.g.s'), k === 'image' && btn('Mark up', () => fire('markup', [o]), '.g.s'), !o.dir && btn('Use in…', () => fire('usein', [o]), '.g.s')))
}
function jobView(j, extra) {
  if (j.status === 'running') return h('div', {style: 'margin:auto 0;display:grid;gap:18px'}, h('div.pct', Math.floor(j.progress * 100) + '%'), h('div.trk', h('i', {style: `width:${j.progress * 100}%`})), h('div.bar', h('span.note.grow', j.note || 'Working'), btn('Cancel', () => api('cancel', {id: j.id}), '.g.s')));
  if (j.status === 'error') return h('div', {style: 'display:grid;gap:12px'}, h('div.err', {role: 'alert'}, j.error.replace(' Click Get FFmpeg on the Home page.', '')), /needs FFmpeg/.test(j.error) && h('div.pan', ffCard())); if (j.status === 'cancelled') return empty('Cancelled', 'Nothing was saved.');
  return h('div', {style: 'display:grid;gap:16px'}, extra?.(j), j.outputs.slice(0, 30).map((o, i) => outCard(o, i > 5)), j.outputs.length > 30 && h('p.note', `and ${j.outputs.length - 30} more in the same folder`));
}
/* what to do with a result, chosen in Settings */
const finished = j => { const o = j.outputs?.[0]; if (!o) return; if (A.s.after === 'folder') api('reveal', {path: o.path}).catch(() => 0); if (A.s.after === 'copy' && !o.dir) api('copyfile', {paths: j.outputs.filter(x => !x.dir).map(x => x.path)}).then(() => toast('Copied. Paste it anywhere.')).catch(() => 0) };
/* start a job and draw it into el until it ends */
async function runJob(el, tool, files, opts, title, extra) {
  const j0 = await api('run', {tool, files, opts, title}); el._job = j0.id; let last = ''; const draw = j => { if (el._job !== j.id) return; const s = j.status + Math.floor(j.progress * 100) + j.note; if (s !== last) { last = s; put(el, jobView(j, extra)) } };
  draw(j0); return new Promise((ok, no) => { const end = j => { draw(j); if (j.status !== 'running') { off(); clearInterval(t); j.status === 'done' ? (finished(j), ok(j)) : no(j.status === 'error' ? Object.assign(Error(j.error), {shown: 1}) : Object.assign(Error('Cancelled'), {shown: 1})) } }, off = on('job', e => e.job.id === j0.id && end(e.job)), t = setInterval(async () => { const j = await api('job', {id: j0.id}).catch(() => 0); if (j) end(j) }, 2500) });
}
const quiet = f => async (...a) => { try { return await f(...a) } catch (e) { if (!e.shown) throw e } };
const empty = (b, t, i) => h('div.empty', i && icon(i), h('b', b), h('span', t)), pairs = o => h('table.kv', h('tbody', Object.entries(o).map(([k, v]) => h('tr', h('td', k), h('td', v == null ? '–' : typeof v === 'object' ? (v instanceof Node ? v : JSON.stringify(v)) : String(v))))));
/* layout pieces used by custom tools */
const split = (root, ctl = [], out = [], cls = '') => { const c = h('div.ctl', ctl), s = h('div.sheet' + cls, out); root.append(h('div.bd', c, s)); return [c, s] }, wide = (root, ...c) => { const s = h('div.sheet', c); root.append(h('div.bd.wide', s)); return s };

/* ---------- draggable selection on a picture or video ---------- */
function selector(src, isVideo, onchange, init, file) {
  const m = isVideo ? h('video', {src, controls: false, muted: true, preload: 'auto'}) : h('img', {src, alt: '', draggable: false}), r = {x: .15, y: .15, w: .7, h: .7, ...init}, hs = ['nw', 'ne', 'sw', 'se'].map(p => { const i = h('i', {style: `cursor:${p}-resize;${p[0] === 'n' ? 'top' : 'bottom'}:-8px;${p[1] === 'w' ? 'left' : 'right'}:-8px`}); i.dataset.p = p; return i }), b = h('div.rect', hs), w = h('div.wrap.clip', m, b), info = h('span.note'); let ratio = 0;
  const show = () => { b.style.cssText = `left:${r.x * 100}%;top:${r.y * 100}%;width:${r.w * 100}%;height:${r.h * 100}%`; const W = m.videoWidth || m.naturalWidth, H = m.videoHeight || m.naturalHeight; if (W) info.textContent = `${Math.round(r.w * W)} × ${Math.round(r.h * H)}` }; let t; const ch = () => { show(); clearTimeout(t); t = setTimeout(() => onchange({...r}), 120) };
  w.onpointerdown = e => { e.preventDefault(); const q = w.getBoundingClientRect(), X = (e.clientX - q.left) / q.width, Y = (e.clientY - q.top) / q.height, p = e.target.dataset.p, o = {...r}; let ax, ay, mode = p ? 'size' : e.target === b ? 'move' : 'size'; if (p) { ax = p[1] === 'w' ? o.x + o.w : o.x; ay = p[0] === 'n' ? o.y + o.h : o.y } else { ax = X; ay = Y } w.setPointerCapture(e.pointerId);
    w.onpointermove = e => { const x = clamp((e.clientX - q.left) / q.width, 0, 1), y = clamp((e.clientY - q.top) / q.height, 0, 1); if (mode === 'move') { r.x = clamp(o.x + x - X, 0, 1 - o.w); r.y = clamp(o.y + y - Y, 0, 1 - o.h) } else { let ww = Math.abs(x - ax), hh = Math.abs(y - ay); if (ratio) { hh = ww * q.width / q.height / ratio; const mh = y < ay ? ay : 1 - ay; if (hh > mh) { hh = mh; ww = hh * q.height / q.width * ratio } } r.x = x < ax ? ax - ww : ax; r.y = y < ay ? ay - hh : ay; r.w = Math.max(.01, ww); r.h = Math.max(.01, hh) } ch() }; w.onpointerup = () => { w.onpointermove = null } };
  m.addEventListener(isVideo ? 'loadeddata' : 'load', () => { show(); onchange({...r}) }); m.onerror = async () => { if (isVideo && file && !m._2) { m._2 = 1; try { m.src = fileURL(await api('playable', {path: file.path})); return } catch { } } put(w, h('p.note', {style: 'padding:20px;line-height:1.5'}, 'No preview for this format. The tool still works on the middle 70%.')) };
  const lock = x => { ratio = x; if (!x) return; const q = w.getBoundingClientRect(); let W = .9, H = W * q.width / q.height / x; if (H > .9) { H = .9; W = H * q.height / q.width * x } Object.assign(r, {w: W, h: H, x: (1 - W) / 2, y: (1 - H) / 2}); ch() };
  return {el: h('div', {style: 'display:grid;gap:8px'}, h('div.stage', w), h('div.bar', info, isVideo && h('input', {type: 'range', ariaLabel: 'Scrub', min: 0, max: 1000, value: 0, style: 'flex:1;--v:0%', oninput: e => { m.currentTime = e.target.value / 1000 * (m.duration || 0); e.target.style.setProperty('--v', e.target.value / 10 + '%') }}))), rect: r, lock};
}
/* registry */
const T = [], BY = {}; const CATS = [['cap', 'Capture'], ['vid', 'Video'], ['aud', 'Audio'], ['img', 'Pictures'], ['web', 'Web and phone'], ['pc', 'Files and PC'], ['txt', 'Text and code'], ['col', 'Colour'], ['day', 'Everyday'], ['play', 'Games and tests']];
const tool = (cat, sym, id, name, desc, kw, spec) => { if (BY[id]) throw Error('duplicate id ' + id); const t = {cat, sym, id, name, desc, kw, ...spec}; T.push(t); BY[id] = t };
