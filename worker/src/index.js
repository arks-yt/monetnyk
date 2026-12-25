// Скринька Монетника: приймає фото монет від людей, які дали згоду, і складає їх у приватний репозиторій.
const MAX = 1_500_000, NOM = /^\d{1,2} (коп|грн)$/, JPG = /^data:image\/jpeg;base64,\/9j\/[A-Za-z0-9+/=]+$/;
const txt = (v, n) => String(v ?? '').slice(0, n);

export function clean(d) {
  if (!d || typeof d !== 'object' || d.ok !== true || !NOM.test(d.nom)) return null;
  const im = (Array.isArray(d.im) ? d.im : []).slice(0, 3).map(s => typeof s === 'string' && s.length < 500_000 && JPG.test(s) ? s : null);
  if (!im[0] && !im[1]) return null;
  return {
    nom: d.nom, yr: Number.isInteger(d.yr) && d.yr > 1990 && d.yr < 2100 ? d.yr : 0, mem: txt(d.mem, 80),
    guess: [txt(d.guess?.[0], 10), Number(d.guess?.[1]) || 0],
    seen: (Array.isArray(d.seen) ? d.seen : []).slice(0, 60).map(z => [txt(z?.[0], 160), !!z?.[1], txt(z?.[2], 2)]),
    who: /^[a-z0-9]{6,20}$/.test(d.who) ? d.who : '', im, at: Date.now()
  };
}

export default {
  async fetch(req, env) {
    const good = req.headers.get('Origin') === env.ORIGIN;
    const H = { 'Access-Control-Allow-Origin': env.ORIGIN, 'Access-Control-Allow-Methods': 'POST', 'Access-Control-Allow-Headers': 'Content-Type', 'Vary': 'Origin' };
    const say = (status, m) => Response.json({ m }, { status, headers: H });
    if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: H });
    if (req.method === 'GET') return say(200, env.GH_TOKEN ? 'скринька працює, ключ є' : 'скринька працює, ключа GH_TOKEN ще нема');
    if (req.method !== 'POST' || !good) return say(403, 'ні');
    if (!env.GH_TOKEN) return say(503, 'нема ключа');
    if (+(req.headers.get('Content-Length') || 0) > MAX) return say(413, 'завелике');
    if (env.RL && !(await env.RL.limit({ key: req.headers.get('CF-Connecting-IP') || 'x' })).success) return say(429, 'зачекай');
    let d; try { const t = await req.text(); if (t.length > MAX) return say(413, 'завелике'); d = clean(JSON.parse(t)); } catch { d = null; }
    if (!d) return say(400, 'не те');
    const day = new Date(d.at).toISOString().slice(0, 10), id = d.at.toString(36) + crypto.randomUUID().slice(0, 6);
    const bytes = new TextEncoder().encode(JSON.stringify(d)); let bin = ''; for (let i = 0; i < bytes.length; i += 32768) bin += String.fromCharCode(...bytes.subarray(i, i + 32768));
    const body = JSON.stringify({ message: `${d.nom} ${d.yr}`, content: btoa(bin) });
    for (let n = 0; n < 4; n++) {
      const r = await fetch(`${env.GH_API || 'https://api.github.com'}/repos/${env.REPO}/contents/coins/${day}/${id}.json`, { method: 'PUT', body, headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: 'application/vnd.github+json', 'User-Agent': 'monetnyk-foto', 'Content-Type': 'application/json' } });
      if (r.ok) return say(200, 'прийнято');
      if (r.status !== 409 && r.status < 500) { console.error('github', r.status); return say(502, 'GitHub відповів ' + r.status); }
      await new Promise(z => setTimeout(z, 300 * (n + 1) + Math.random() * 400));   // two photos at once: try again
    }
    return say(502, 'не вийшло');
  }
};
