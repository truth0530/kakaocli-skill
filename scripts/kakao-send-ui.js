// 카톡 채팅 창(이미 열린 창)에 글을 넣고 전송한다. 사용자의 마우스·키보드를 쓰지 않는다(System Events 접근성만).
// 창·입력칸·버튼 이름(KakaoTalk, 메시지 입력, 전송)은 한국어 UI에서 확인한 값이다.
// 사용: osascript -l JavaScript kakao-send-ui.js <창 제목> <글 파일> <set|send|clear|check> [최근 글 JSON]
//  check : 창이 하나이고 그 방이 맞는지만 본다(글 파일은 읽지 않는다)
//  최근 글 JSON : 그 방 DB의 최근 글 배열. 주면 set·send·check 전에 창에 보이는 글과 맞춰 보고, 다르면 ROOM_MISMATCH로 멈춘다
//  set   : 입력칸이 비어 있을 때만 글을 넣고 그대로 둔다(확인용)
//  send  : 입력칸이 비어 있을 때만 글을 넣고 전송 버튼을 누른다
//  clear : 입력칸에 이 글(또는 넣다 만 이 글의 일부)이 있을 때만 비운다(사용자가 치던 글은 건드리지 않음).
//          지운 뒤 다시 읽어 0자가 될 때까지 최대 4번 지운다.
// 시험용: 환경변수 KAKAO_FAULT=partial 이면 글을 넣은 뒤 일부러 앞 14자만 남겨 「넣는 도중 실패」를 만든다(뒷정리 시험용).
// 출력: 한 줄 JSON {ok, step, ...}
// 대상 앱: 환경변수 KAKAO_BUNDLE_ID(기본 com.kakao.KakaoTalkMac), KAKAO_PID(있으면 그 PID 하나만, 번들 ID가 다르면 멈춤).
ObjC.import('Foundation');

// 줄·말풍선 읽기는 AX C API로 한다. System Events는 줄마다 왕복이 있어 수천 줄 목록에서 초 단위로 걸린다(2,606줄 선택 확인 2초 → 0.01초 안).
ObjC.import('ApplicationServices');
function axGet(el, attr) { const r = Ref(); return $.AXUIElementCopyAttributeValue(el, $(attr), r) === 0 ? r[0] : null; }
function axArr(el, attr) {
  const v = axGet(el, attr);
  if (!v) return [];
  const a = ObjC.castRefToObject(v);
  const out = [];
  for (let i = 0; i < Number(a.count); i++) out.push(a.objectAtIndex(i));
  return out;
}
function axStr(el, attr) { const v = axGet(el, attr); if (!v) return null; try { const s = ObjC.unwrap(ObjC.castRefToObject(v)); return s === undefined || s === null ? null : String(s); } catch (e) { return null; } }

// 이름 없는 단체방은 DB와 창 제목의 멤버 순서가 다를 수 있다(kakao-open-ui.js와 같은 비교).
function memberKey(s) { return String(s).normalize('NFC').split(',').map((x) => x.trim()).filter(Boolean).sort().join('\u0000'); }
function sameTitle(a, b) {
  const x = String(a).normalize('NFC'), y = String(b).normalize('NFC');
  return x === y || (x.indexOf(',') >= 0 && y.indexOf(',') >= 0 && memberKey(x) === memberKey(y));
}

// 창에 보이는 최근 글이 그 방 DB의 최근 글과 맞는가. want: DB 글(최근 것부터), seen: 창 마지막 줄들의 글.
// 절반 넘게 맞아야 같은 방으로 본다 — 「네」 같은 흔한 글 하나로 다른 방을 통과시키지 않고, 지워진 글 한두 개로 막지도 않는다.
function roomMatches(want, seen) {
  const n = (s) => String(s).normalize('NFC').replace(/\s+/g, ' ').trim();
  const have = seen.map(n).filter(Boolean);
  const hit = want.map(n).filter((w) => have.some((h) => h === w || (w.length > 30 && h.length > 30 && h.slice(0, 30) === w.slice(0, 30)))).length;
  return { ok: hit > 0 && hit * 2 >= want.length, hit, of: want.length };
}
// 창의 말풍선 글을 최신 줄부터 한 줄씩 모으며 enough(모은 글)가 참이 되면 멈춘다. 최대 40줄.
// 줄 하나에 약 0.08초라 40줄을 다 읽으면 3초가 넘는다(2026-12-23). 맞는 방이면 몇 줄 만에 기준을 채운다.
function lastTexts(pid, title, enough) {
  const win = axArr($.AXUIElementCreateApplication(pid), 'AXWindows').filter((w) => sameTitle(axStr(w, 'AXTitle') || '', title));
  const out = [];
  const texts = (el, d) => { for (const k of axArr(el, 'AXChildren')) { if (axStr(k, 'AXRole') === 'AXTextArea') out.push(axStr(k, 'AXValue') || ''); else if (d) texts(k, d - 1); } };
  for (const w of win) for (const sa of axArr(w, 'AXChildren')) for (const t of axArr(sa, 'AXChildren')) if (axStr(t, 'AXRole') === 'AXTable') {
    for (const r of axArr(t, 'AXRows').slice(-40).reverse()) { const had = out.length; texts(r, 2); if (out.length > had && enough && enough(out)) return out; }
  }
  return out;
}

function kakaoProcess(se) {
  const env = $.NSProcessInfo.processInfo.environment;
  const get = (k) => { const v = env.objectForKey(k); return v.isNil() ? '' : ObjC.unwrap(v); };
  const bundle = get('KAKAO_BUNDLE_ID') || 'com.kakao.KakaoTalkMac';
  const pid = Number(get('KAKAO_PID') || 0);
  if (pid) {
    const ps = se.processes.whose({ unixId: pid })();
    if (!ps.length) return { err: 'NO_APP', pid };
    const b = ps[0].bundleIdentifier();
    if (b !== bundle) return { err: 'WRONG_APP', pid, bundle: b, want: bundle };
    return { p: ps[0] };
  }
  const ps = se.processes.whose({ bundleIdentifier: bundle })();
  if (!ps.length) return { err: 'NO_APP', bundle };
  if (ps.length > 1) return { err: 'APP_COUNT', bundle, n: ps.length };
  return { p: ps[0] };
}

function run(argv) {
  const [title, file, mode, recentFile] = argv;
  let phase = 'start';
  const t0 = Date.now(), ms = {};
  const lap = (k) => { ms[k] = Date.now() - t0; }; // 단계별 누적 시간(ms)
  try {
    const se = Application('System Events');
    const k = kakaoProcess(se);
    if (k.err) return JSON.stringify(Object.assign({ ok: false, step: k.err }, k));
    const p = k.p;
    const msg = mode === 'check' ? ' ' : ObjC.unwrap($.NSString.stringWithContentsOfFileEncodingError(file, $.NSUTF8StringEncoding, null));
    if (typeof msg !== 'string' || !msg.length) return JSON.stringify({ ok: false, step: 'FILE_READ', file });
    const norm = (s) => (s || '').replace(/\r\n?/g, '\n');
    // 지우기가 한 번에 안 먹을 때가 있다(긴 글 일부만 읽힌 뒤 글이 입력칸에 남음) — 지운 뒤 다시 읽어 0자가 될 때까지 최대 4번
    const wipe = (box) => {
      for (let i = 0; i < 4; i++) {
        let cur = '';
        try { cur = norm(box.value()); } catch (e) { return -1; }
        if (!cur.length) return 0;
        try { box.value = ''; } catch (e) {}
        delay(0.4);
      }
      try { return norm(box.value()).length; } catch (e) { return -1; }
    };
    // 우리가 넣은 글: 원고와 같거나, 넣는 도중 실패해 원고 앞부분만 남은 것 — 남이 친 글은 지우지 않는다
    const ours = (cur) => cur === norm(msg) || norm(msg).startsWith(cur) || (cur.length >= 20 && cur.indexOf(norm(msg).slice(0, 20)) === 0);
    const fault = (() => { try { const v = $.NSProcessInfo.processInfo.environment.objectForKey('KAKAO_FAULT'); return v.isNil() ? '' : ObjC.unwrap(v); } catch (e) { return ''; } })();
    // 같은 제목 창이 여러 개일 수 있고(같은 이름 창 2개를 실제로 겪었다), 카톡이 잠깐 접근성 응답을 안 줄 때가 있어(-1728) 최대 3번 다시 찾는다.
    // 창 제목 목록이 정상으로 읽혔는데 그 제목이 없으면 창이 닫힌 것이다 — 다시 찾지 않고 바로 돌려준다(예전엔 1초씩 쉬며 3번 찾아 약 3.5초를 썼다).
    let sameCount = 0;
    const find = () => {
      for (let t = 0; t < 3; t++) {
        try {
          if (!p.windows.name().some((n) => sameTitle(n || '', title))) return null;
          const hits = [];
          for (const w of p.windows()) {
            let name = '';
            try { name = w.name(); } catch (e) { continue; }
            if (!sameTitle(name || '', title)) continue;
            for (const sa of w.scrollAreas()) {
              for (const ta of sa.textAreas()) {
                try { if (ta.description() === '메시지 입력') hits.push({ w, box: ta, tries: t + 1 }); } catch (e) {}
              }
            }
          }
          sameCount = hits.length;
          if (hits.length) return hits[0];
        } catch (e) {}
        delay(1);
      }
      return null;
    };
    phase = 'find';
    let f = find();
    if (!f) return JSON.stringify({ ok: false, step: 'WINDOW_NOT_OPEN', title });
    // 같은 이름 창이 둘이면 어느 쪽인지 제목으로는 못 가린다 — 아무 데도 쓰지 않는다
    lap('window');
    if (sameCount > 1 && mode !== 'clear') return JSON.stringify({ ok: false, step: 'AMBIGUOUS_WINDOWS', count: sameCount });
    let room = null;
    if (recentFile && mode !== 'clear') {
      phase = 'room';
      const want = JSON.parse(ObjC.unwrap($.NSString.stringWithContentsOfFileEncodingError(recentFile, $.NSUTF8StringEncoding, null)));
      // 방금 연 창은 말풍선이 늦게 찬다 — 맞을 때까지 최대 2.5초 본다
      for (const t0 = Date.now(); want.length && (!room || Date.now() - t0 < 2500);) { room = roomMatches(want, lastTexts(p.unixId(), title, (seen) => roomMatches(want, seen).ok)); if (room.ok) break; delay(0.1); }
      if (room && !room.ok) return JSON.stringify({ ok: false, step: 'ROOM_MISMATCH', hit: room.hit, of: room.of });
    }
    lap('room');
    const verified = room ? `${room.hit}/${room.of}` : 'none';
    if (mode === 'check') return JSON.stringify({ ok: true, step: 'ROOM_OK', room: verified, ms });
    phase = 'read';
    const cur = norm(f.box.value());
    if (mode === 'clear') {
      // 사용자가 치던 글을 지우지 않는다: 우리가 넣은 글과 똑같을 때만 비운다(10/14 21:2x 사고).
      if (!cur.length) return JSON.stringify({ ok: true, step: 'ALREADY_EMPTY' });
      if (!ours(cur)) return JSON.stringify({ ok: false, step: 'NOT_OURS', head: cur.slice(0, 40) });
      phase = 'clear';
      const left = wipe(f.box);
      return JSON.stringify({ ok: left === 0, step: 'CLEARED', had: cur.length, boxLen: left });
    }
    if (cur.length) return JSON.stringify({ ok: false, step: 'BOX_NOT_EMPTY', head: cur.slice(0, 40) });
    phase = 'set';
    f.box.value = msg;
    if (fault === 'partial') { delay(0.3); f.box.value = msg.slice(0, 14); }
    phase = 'verify';
    // 긴 글은 값이 늦게 다 찬다 — 바로 한 번 읽고, 다르면 0.5초 간격으로 최대 4번 다시 읽는다
    let got;
    for (let i = 0; i < 5; i++) {
      delay(i ? 0.5 : 0.1);
      try { got = norm(f.box.value()); } catch (e) { f = find(); if (!f) return JSON.stringify({ ok: false, step: 'LOST_AFTER_SET', err: String(e) }); got = norm(f.box.value()); }
      if (got === norm(msg)) break;
    }
    if (got !== norm(msg)) {
      let i = 0;
      while (i < got.length && got[i] === msg[i]) i++;
      const left = wipe(f.box);
      return JSON.stringify({ ok: false, step: 'VALUE_MISMATCH', want: msg.length, got: got.length, at: i, wantCh: msg.charCodeAt(i), gotCh: got.charCodeAt(i), boxLen: left });
    }
    lap('typed');
    if (mode !== 'send') return JSON.stringify({ ok: true, step: 'SET_ONLY', room: verified, len: msg.length, tries: f.tries, ms });
    phase = 'press';
    const btns = f.w.buttons.whose({ name: '전송' })();
    if (!btns.length) return JSON.stringify({ ok: false, step: 'NO_SEND_BUTTON' });
    try { btns[0].actions.byName('AXPress').perform(); } catch (e) { /* 카톡은 AXPress에 오류를 내도 실제로 보낸다 — DB로 확인 */ }
    // 보내지면 입력칸이 빈다 — 비면 바로 끝내고, 아니면 0.5초까지만 본다(전송 여부는 DB로 판정)
    let after = -1;
    lap('pressed');
    for (let i = 0; i < 10 && after !== 0; i++) { delay(0.05); try { after = (f.box.value() || '').length; } catch (e) {} }
    return JSON.stringify({ ok: true, step: 'PRESSED', room: verified, boxAfter: after, ms });
  } catch (e) {
    return JSON.stringify({ ok: false, step: 'AX_ERROR', phase, err: String(e) });
  }
}
