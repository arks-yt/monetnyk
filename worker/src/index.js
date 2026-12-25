// Скринька Монетника: приймає фото монет від людей, які дали згоду, і тримає їх, доки їх не забере приватний репозиторій.
const MAX = 1_500_000, NOM = /^\d{1,2} (коп|грн)$/, JPG = /^data:image\/jpeg;base64,\/9j\/[A-Za-z0-9+/=]+$/;
const txt = (v, n) => String(v ?? '').slice(0, n);

export function clean(d) {
  if (!d || typeof d !== 'object' || d.ok !== true) return null;
  const cid = /^[a-z0-9]{6,20}$/.test(d.cid) ? d.cid : '', sure = d.sure !== false;
  if (!NOM.test(d.nom) && (sure || !cid)) return null;   // an unread coin may come without a nominal
  const im = (Array.isArray(d.im) ? d.im : []).slice(0, 3).map(s => typeof s === 'string' && s.length < 500_000 && JPG.test(s) ? s : null);
  if (!im[0] && !im[1] && !(cid && sure)) return null;   // the person's answer follows its photos by cid
  return {
    cid, sure, nom: NOM.test(d.nom) ? d.nom : '', yr: Number.isInteger(d.yr) && d.yr > 1990 && d.yr < 2100 ? d.yr : 0, mem: txt(d.mem, 80),
    guess: [txt(d.guess?.[0], 10), Number(d.guess?.[1]) || 0],
    seen: (Array.isArray(d.seen) ? d.seen : []).slice(0, 60).map(z => [txt(z?.[0], 160), !!z?.[1], txt(z?.[2], 2)]),
    who: /^[a-z0-9]{6,20}$/.test(d.who) ? d.who : '', im, at: Date.now()
  };
}

// GitHub signs a short-lived pass for each workflow run; we check the signature and which repository it is for.
const ISS = 'https://token.actions.githubusercontent.com', b64 = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
let KEYS = null, KAT = 0;
async function mine(req, env) {
  try {
    const t = (req.headers.get('Authorization') || '').replace(/^Bearer /, ''), [h, p, g] = t.split('.'); if (!g) return false;
    const J = x => JSON.parse(new TextDecoder().decode(b64(x))), H = J(h), P = J(p), now = Date.now() / 1000;
    if (H.alg !== 'RS256' || P.iss !== ISS || P.aud !== 'monetnyk-foto' || P.repository !== env.REPO || P.ref !== 'refs/heads/main' || !(P.exp > now) || P.nbf > now + 60) return false;
    if (!KEYS || Date.now() - KAT > 36e5 || !KEYS.some(k => k.kid === H.kid)) { KEYS = (await (await fetch(env.JWKS || ISS + '/.well-known/jwks')).json()).keys; KAT = Date.now(); }
    const k = KEYS.find(k => k.kid === H.kid); if (!k) return false;
    const key = await crypto.subtle.importKey('jwk', { kty: k.kty, n: k.n, e: k.e, alg: 'RS256', ext: true }, { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify']);
    return await crypto.subtle.verify('RSASSA-PKCS1-v1_5', key, b64(g), new TextEncoder().encode(h + '.' + p));
  } catch { return false; }
}

export default {
  async fetch(req, env) {
    const H = { 'Access-Control-Allow-Origin': env.ORIGIN, 'Access-Control-Allow-Methods': 'POST', 'Access-Control-Allow-Headers': 'Content-Type', 'Vary': 'Origin' };
    const say = (status, m) => Response.json({ m }, { status, headers: H }), path = new URL(req.url).pathname;
    if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: H });
    if (path === '/pull' || path === '/done' || path === '/put') {
      if (req.method !== 'POST' || !(await mine(req, env))) return say(403, 'ні');
      if (path === '/put') {   // answers written in the private repository go back to the phone that sent the photos
        const { who, list } = await req.json(); if (!/^[a-z0-9]{6,20}$/.test(who) || !Array.isArray(list)) return say(400, 'не те');
        await env.BOX.put('a/' + who, JSON.stringify(list.slice(-300)), { expirationTtl: 400 * 86400 }); return say(200, 'передано');
      }
      if (path === '/done') { const { keys } = await req.json(); for (const k of (Array.isArray(keys) ? keys : []).slice(0, 25)) if (/^c\/[a-z0-9-]+$/.test(k)) await env.BOX.delete(k); return say(200, 'стерто'); }
      const L = await env.BOX.list({ prefix: 'c/', limit: 15 }), out = [];
      for (const { name } of L.keys) { const v = await env.BOX.get(name, 'json'); if (v) out.push({ key: name, coin: v }); }
      return Response.json({ coins: out, more: !L.list_complete });
    }
    if (req.method === 'GET' && path === '/ans') {
      const who = new URL(req.url).searchParams.get('who') || ''; if (!/^[a-z0-9]{6,20}$/.test(who)) return say(400, 'не те');
      if (env.RL && !(await env.RL.limit({ key: 'g' + (req.headers.get('CF-Connecting-IP') || 'x') })).success) return say(429, 'зачекай');
      return Response.json((await env.BOX.get('a/' + who, 'json')) || [], { headers: { ...H, 'Cache-Control': 'no-store' } });
    }
    if (req.method === 'GET') return say(200, 'скринька працює');
    if (req.method !== 'POST' || req.headers.get('Origin') !== env.ORIGIN) return say(403, 'ні');
    if (+(req.headers.get('Content-Length') || 0) > MAX) return say(413, 'завелике');
    if (env.RL && !(await env.RL.limit({ key: req.headers.get('CF-Connecting-IP') || 'x' })).success) return say(429, 'зачекай');
    let d; try { const t = await req.text(); if (t.length > MAX) return say(413, 'завелике'); d = clean(JSON.parse(t)); } catch { d = null; }
    if (!d) return say(400, 'не те');
    await env.BOX.put(`c/${d.at}-${crypto.randomUUID().slice(0, 8)}`, JSON.stringify(d), { expirationTtl: 60 * 86400 });
    return say(200, 'прийнято');
  }
};
