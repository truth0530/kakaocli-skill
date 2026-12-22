// 카카오톡의 열린 채팅 창으로 사진·파일을 보낸다. 마우스·키보드·클립보드를 쓰지 않고 카톡을 앞으로 띄우지 않는다(접근성만).
// 사용: osascript -l JavaScript kakao-attach-ui.js <창 제목> <check|send> <~/Downloads 바로 아래 파일 이름> [파일 이름 ...]
//  check : 확인 시트 「N개 전송」까지 가서 「취소」를 누른다(보내지 않는다)
//  send  : 확인 시트의 「N개 전송」을 누른다(「묶어보내기」 안내 시트가 뜨면 「확인」)
// 이름을 여러 개 주면 열기 시트에서 한 번에 함께 고른다 — 사진 여러 장은 「사진 N장」 묶음 하나(type 27)로 간다.
// 순서: 「파일전송 ⌘O」 AXPress → 열기 시트(채팅 창에 붙는 시트라 사용자가 보던 창을 가리지 않는다) → 사이드바 「다운로드」 선택
//   → 그 이름의 파일을 골라 「열기」(계층 보기는 그 열의 AXSelectedChildren, 목록 보기는 AXSelectedRows — 둘 다 AX C API) → 확인 시트 「N개 전송」.
// 열기 시트는 마지막에 쓴 폴더·보기 방식으로 열린다(2026-11-18: 다운로드가 아닌 폴더·계층 보기로 열려, 목록 보기만 찾던 옛 판이 NO_LIST_VIEW로 멈췄다).
// 경로 입력(⇧⌘G)은 카톡 PID로 키를 보내도 먹지 않는다 — 그래서 파일은 ~/Downloads 바로 아래에 있어야 한다(kakao-send.py가 복사하고 지운다).
// 창·버튼 이름(파일전송, 다운로드, 열기, 취소, N개 전송, 확인)은 한국어 UI에서 확인한 값이다.
// 대상 앱: 환경변수 KAKAO_BUNDLE_ID(기본 com.kakao.KakaoTalkMac), KAKAO_PID(있으면 그 PID 하나만, 번들 ID가 다르면 멈춤).
// 출력: 한 줄 JSON {ok, step, view, front0, front1, ...}. 실제 전송 성공 판정은 이 출력이 아니라 DB의 새 행 type.
ObjC.import('Foundation');
ObjC.import('CoreGraphics');
// 이름 없는 단체방 제목은 멤버 이름을 쉼표로 이은 것인데, 카톡 목록·창과 아카이브(DB)의 멤버 순서가 다를 수 있다
// (2026-12-04 실측: 아카이브 「가, 나, 다」, 목록 「다, 나, 가」). DB에는 그 순서 정보가 없어, 쉼표가 있는 이름끼리는
// 멤버 묶음을 정렬해 비교한다. 같은 사람들로 된 창이 둘 이상이면 창을 고르지 않고 멈춘다(AMBIGUOUS_WINDOWS).
function memberKey(s) { return String(s).normalize('NFC').split(',').map((x) => x.trim()).filter(Boolean).sort().join('\u0000'); }
function sameTitle(a, b) {
  const x = String(a).normalize('NFC'), y = String(b).normalize('NFC');
  return x === y || (x.indexOf(',') >= 0 && y.indexOf(',') >= 0 && memberKey(x) === memberKey(y));
}

// 열기 시트·확인 시트가 뜨면서 채팅 창이 사용자가 보던 창 위로 올라올 때가 있다(2026-11-18: Aside가 맨 앞일 때 올라왔고
// Ghostty가 맨 앞일 때는 아래에 머물렀다). 화면 맨 위 보통 창이 카톡 것이고 카톡이 맨 앞 앱이 아니면, 그 순간 맨 앞 앱의
// 초점 창을 다시 맨 위로 올린다(kakao-open-ui.js와 같은 함수). 시트는 뒤에 있어도 접근성으로 누를 수 있다.
function restoreFront(se, p) {
  try {
    const front = se.processes.whose({ frontmost: true })()[0];
    const pid = p.unixId();
    if (front.unixId() === pid) return null;
    const windows = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly | $.kCGWindowListExcludeDesktopElements, 0)));
    const top = windows.find((w) => w.kCGWindowLayer === 0);
    if (!top || top.kCGWindowOwnerPID !== pid) return false;
    front.attributes.byName('AXFocusedWindow').value().actions.byName('AXRaise').perform();
    return true;
  } catch (e) { return null; }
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

function frontName(se) {
  try { return se.processes.whose({ frontmost: true })()[0].name(); } catch (e) { return null; }
}

function findRole(el, role, desc, depth) {
  if (depth < 0) return null;
  let kids = [];
  try { kids = el.uiElements(); } catch (e) { return null; }
  for (const k of kids) {
    try { if (k.role() === role && (!desc || k.description() === desc)) return k; } catch (e) {}
  }
  for (const k of kids) {
    let r = '';
    try { r = k.role(); } catch (e) {}
    if (r === 'AXOutline' || r === 'AXTable' || r === 'AXBrowser') continue;
    const f = findRole(k, role, desc, depth - 1);
    if (f) return f;
  }
  return null;
}

function rowName(row) {
  try {
    return row.uiElements[0].uiElements().map((e) => { try { return String(e.value() || e.name() || ''); } catch (x) { return ''; } }).join('|');
  } catch (e) { return ''; }
}

// 계층 보기 항목은 System Events로 고를 수 없다(AXSelected 속성이 없고, 목록의 AXSelectedChildren은 「유형을 변경할 수 없습니다」).
// 그래서 AX C API로 그 열 목록의 AXSelectedChildren을 그 항목으로 바꾼다(2026-11-23 실측: 오류 값은 -25205로 돌아와도 실제로 골라지고 「열기」가 켜진다).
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
function axStr(el, attr) { const v = axGet(el, attr); if (!v) return null; try { return ObjC.unwrap(ObjC.castRefToObject(v)); } catch (e) { return null; } }
function axFindAll(el, role, depth, acc) {
  if (depth < 0) return acc;
  for (const k of axArr(el, 'AXChildren')) {
    if (axStr(k, 'AXRole') === role) acc.push(k);
    else axFindAll(k, role, depth - 1, acc);
  }
  return acc;
}
function axSheet(pid, title) {
  const app = $.AXUIElementCreateApplication(pid);
  const win = axArr(app, 'AXWindows').find((x) => sameTitle(axStr(x, 'AXTitle') || '', title));
  return win && axArr(win, 'AXChildren').find((x) => axStr(x, 'AXRole') === 'AXSheet');
}
function nsArray(items) {
  const a = $.NSMutableArray.array;
  for (const x of items) a.addObject(x);
  return a;
}
// 이름마다 맞는 것이 정확히 하나여야 한다. picks[i] = [부모, 항목] 또는 오류.
function pickEach(candidates, sames) {
  const picks = [];
  for (const same of sames) {
    const hits = candidates.filter(([, , name]) => same(name));
    if (hits.length !== 1) return { err: hits.length ? 'AMBIGUOUS_FILE' : 'FILE_NOT_IN_LIST', count: hits.length, index: picks.length };
    picks.push(hits[0]);
  }
  return { picks };
}
// 채팅 창(제목 title)의 열기 시트 계층 보기에서 이름이 맞는 항목들을 함께 골라 둔다. 고른 항목 수(그 열 목록의 AXSelectedChildren)를 돌려준다.
// 여러 개를 한 배열로 넣으면 한 번에 여러 개가 골라진다(2026-11-24 실측, 도리 카톡 나와의 채팅).
function axSelectInColumns(pid, title, sames) {
  const sheet = axSheet(pid, title);
  const browser = sheet && axFindAll(sheet, 'AXBrowser', 5, [])[0];
  if (!browser) return { err: 'AX_NO_BROWSER' };
  const cands = [];
  for (const list of axFindAll(browser, 'AXList', 4, [])) {
    for (const g of axArr(list, 'AXChildren')) {
      const tf = axArr(g, 'AXChildren').find((c) => axStr(c, 'AXRole') === 'AXTextField');
      if (tf) cands.push([list, g, axStr(tf, 'AXValue') || '']);
    }
  }
  const r = pickEach(cands, sames);
  if (r.err) return r;
  const list = r.picks[0][0];
  if (r.picks.some(([l]) => l !== list)) return { err: 'FILES_IN_DIFFERENT_COLUMNS' };
  $.AXUIElementSetAttributeValue(list, $('AXSelectedChildren'), nsArray(r.picks.map(([, g]) => g)));
  return { selected: axArr(list, 'AXSelectedChildren').length };
}
// 목록 보기 줄 이름은 AX C API로 읽는다 — System Events로 줄마다 읽으면 한 줄에 약 0.5초라 392줄 폴더를 한 번 훑는 데
// 3분이 넘었다(2026-11-24 실측: System Events 20줄 9.99초, AX C API 392줄 1.3초).
function axListRows(pid, title) {
  const sheet = axSheet(pid, title);
  const list = sheet && axFindAll(sheet, 'AXOutline', 6, []).find((o) => axStr(o, 'AXDescription') === '목록 보기');
  if (!list) return { err: 'AX_NO_LIST' };
  const cands = [];
  for (const row of axArr(list, 'AXRows')) {
    const cell = axArr(row, 'AXChildren')[0];
    // 이름 글칸은 아이콘 뒤에 있다 — 뒤에서부터 읽고 이름이 나오면 그만 읽는다(910줄에 약 3초 걸리던 것을 줄인다)
    const kids = cell ? axArr(cell, 'AXChildren') : [];
    for (let i = kids.length - 1; i >= 0; i--) {
      const nm = String(axStr(kids[i], 'AXValue') || axStr(kids[i], 'AXTitle') || '');
      if (nm) { cands.push([list, row, nm]); break; }
    }
  }
  return { list, cands };
}
// 목록 보기에서 줄을 고른다(여러 줄이면 함께). System Events의 AXSelectedRows 설정은 무시됐다(2026-10-18) — AX C API로 AXSelectedRows를 바꾼다.
// rows: 방금 읽은 axListRows 결과(있으면 다시 읽지 않는다)
function axSelectRows(pid, title, sames, rows) {
  const { list, cands, err } = rows || axListRows(pid, title);
  if (err) return { err };
  const r = pickEach(cands, sames);
  if (r.err) return r;
  const rc = $.AXUIElementSetAttributeValue(list, $('AXSelectedRows'), nsArray(r.picks.map(([, row]) => row)));
  return { selected: axArr(list, 'AXSelectedRows').length, rc };
}
// 열기 시트의 보기. System Events로 훑으면 약 8초(910개 폴더, 2026-12-22)라 AX C API로 찾는다.
function axView(pid, title) {
  const sheet = axSheet(pid, title);
  if (!sheet) return null;
  if (axFindAll(sheet, 'AXBrowser', 5, []).length) return 'column';
  return axFindAll(sheet, 'AXOutline', 6, []).some((o) => axStr(o, 'AXDescription') === '목록 보기') ? 'list' : null;
}

// 사용자 조작과 겹치지 않게(2026-12-22): 시스템 로그로 보니 사용자가 친 키가 열기 시트로 들어가 0.02초 뒤 시트가 닫혔다(NO_FILE_VIEW).
// 붙여넣기 길에서는 사용자가 치던 글쇠가 카톡으로 들어갔다. 그래서 손을 뗄 때까지 기다렸다 시작하고, 도중에 입력이 오면 멈춘다.
// KAKAO_QUIET_SEC(기본 3): 입력이 이만큼 없어야 시작한다. 카톡이 맨 앞이면 3배. KAKAO_MAX_WAIT(기본 60): 넘으면 USER_BUSY.
// 입력은 진짜 키보드·마우스(HID)만 센다 — 접근성 누르기는 세지 않는다. 키 내용은 읽지 않는다.
ObjC.import('CoreGraphics');
function envNum(k, d) { const v = $.NSProcessInfo.processInfo.environment.objectForKey(k); const n = v.isNil() ? NaN : Number(ObjC.unwrap(v)); return n >= 0 ? n : d; }
function sinceInput(types) { return Math.min(...types.map((t) => Number($.CGEventSourceSecondsSinceLastEventType(1, t)))); }
const PRESS_TYPES = [1, 3, 25, 10, 22]; // 왼쪽·오른쪽·다른 단추 누름, 키 누름, 스크롤
const ANY_TYPES = PRESS_TYPES.concat([5, 6, 7, 27, 11, 12]); // 움직임·끌기·키 뗌·보조 키까지
let waitedBefore = 0;
function waitQuiet(se, p) {
  const quiet = envNum('KAKAO_QUIET_SEC', 3), max = Math.max(0, envNum('KAKAO_MAX_WAIT', 60) - waitedBefore), t0 = Date.now();
  for (;;) {
    let front = false; try { front = p.frontmost(); } catch (e) {}
    const waited = (Date.now() - t0) / 1000;
    if (sinceInput(ANY_TYPES) >= (front ? quiet * 3 : quiet)) return { waited };
    if (waited >= max) return { err: 'USER_BUSY', waited, kakaoFront: front };
    delay(0.25);
  }
}
let watchFrom = 0; // 시트·창을 건드리기 시작한 때(ms). 0이면 지켜보지 않는다.
function userTouched() { return watchFrom > 0 && sinceInput(PRESS_TYPES) < (Date.now() - watchFrom) / 1000 - 0.05; }
function guard() { if (userTouched()) throw new Error('USER_INPUT'); }

function waitFor(fn, tries, step) {
  for (let i = 0; i < tries; i++) { guard(); const v = fn(); if (v) return v; delay(step || 0.25); }
  return null;
}

// 열기 시트에 한 번 떴던 이름의 파일을 지웠다가 같은 이름으로 다시 만들면, 다음에 연 시트에서 그 파일만 비활성으로 나온다
// (2026-12-22, 목록 보기. 계층 보기에서는 재현되지 않았다: PNG·JPG, 격리 속성, 카톡 앞·뒤와 상관없다. 30초를 기다려도, 연 채로 15초를 둬도 그대로이고, 닫고 다시 열면 풀린다.
// kakao-send.py가 ~/Downloads에 복사하고 지우므로 같은 이름으로 다시 시도할 때 걸린다.) 그래서 고르지 못했으면 한 번만 닫았다 다시 연다.
// 이 두 단계는 「열기」를 누르기 전이라 아무것도 보내지지 않은 상태다.
function run(argv) {
  const o = JSON.parse(runOnce(argv));
  if (o.step !== 'FILE_DISABLED' && o.step !== 'NOT_ALL_SELECTED') return JSON.stringify(o);
  watchFrom = 0;
  delay(0.7); // 닫히는 움직임이 끝날 때까지
  const again = JSON.parse(runOnce(argv));
  again.reopened = o.step;
  return JSON.stringify(again);
}

function runOnce(argv) {
  const [title, mode, ...names] = argv;
  const se = Application('System Events');
  const out = { ok: false, step: '', front0: frontName(se) };
  let app = null;
  const done = (o) => {
    Object.assign(out, o);
    if (app) { delay(0.3); const raised = restoreFront(se, app); if (raised !== null) out.frontRaised = raised; }
    out.front1 = frontName(se);
    return JSON.stringify(out);
  };
  if (mode !== 'check' && mode !== 'send') return done({ step: 'BAD_MODE' });
  if (!names.length || names.some((x) => !x)) return done({ step: 'NO_FILES' });
  const nfc = (s) => String(s).normalize('NFC');
  if (new Set(names.map(nfc)).size !== names.length) return done({ step: 'DUPLICATE_FILES' });
  out.n = names.length;
  let p;
  try {
    const k = kakaoProcess(se);
    if (k.err) return done(Object.assign({ step: k.err }, k));
    p = k.p;
  } catch (e) { return done({ step: 'AX_ERROR', err: String(e).slice(0, 200) }); }
  const hasBox = (x) => { try { return x.scrollAreas().some((sa) => sa.textAreas().some((ta) => { try { return ta.description() === '메시지 입력'; } catch (e) { return false; } })); } catch (e) { return false; } };
  const ws = (() => { try { return p.windows().filter((x) => { try { return sameTitle(x.name(), title) && hasBox(x); } catch (e) { return false; } }); } catch (e) { return []; } })();
  if (ws.length > 1) return done({ step: 'AMBIGUOUS_WINDOWS', count: ws.length });
  const w = ws[0];
  if (!w) return done({ step: 'WINDOW_NOT_OPEN', title });
  if (w.sheets.length) return done({ step: 'SHEET_ALREADY_OPEN' });
  const btn = w.buttons().find((b) => { try { return String(b.help() || '').indexOf('파일전송') === 0; } catch (e) { return false; } });
  if (!btn) return done({ step: 'NO_FILE_BUTTON' });

  const q = waitQuiet(se, p);
  waitedBefore += q.waited;
  out.waited = Math.round(q.waited * 10) / 10;
  if (q.err) return done({ step: q.err, kakaoFront: q.kakaoFront });
  // 기다리는 동안 창이 닫히거나 사용자가 시트를 열었을 수 있다
  try { if (w.sheets.length) return done({ step: 'SHEET_ALREADY_OPEN' }); } catch (e) { return done({ step: 'WINDOW_NOT_OPEN', title }); }
  let phase = 'panel', opened = false, pressed = false;
  // 떠 있는 우리 시트(열기 시트 또는 확인 시트)를 「취소」로 닫는다
  const closeSheet = () => {
    try {
      const s = w.sheets[0];
      let c = s.buttons().find((b) => b.name() === '취소');
      if (!c) c = s.uiElements[0].buttons().find((b) => b.name() === '취소');
      if (c) c.actions.byName('AXPress').perform();
    } catch (e) {}
    delay(0.5);
    try { return !w.sheets.length; } catch (e) { return null; }
  };
  try {
    watchFrom = Date.now();
    btn.actions.byName('AXPress').perform();
    const panel = waitFor(() => (w.sheets.length ? w.sheets[0] : null), 40, 0.1);
    if (!panel) return done({ step: 'NO_OPEN_PANEL' });
    app = p;
    restoreFront(se, p);
    const sg = panel.uiElements[0];
    const cancelPanel = () => { try { sg.buttons.byName('취소').actions.byName('AXPress').perform(); } catch (e) {} };

    phase = 'folder';
    const where = () => {
      try { return sg.popUpButtons().find((b) => String(b.name()).startsWith('위치')).value(); } catch (e) { return null; }
    };
    out.where0 = where();
    if (out.where0 !== '다운로드') {
      const side = findRole(sg, 'AXOutline', '사이드바', 3);
      const dl = side && side.rows().find((r) => rowName(r).split('|').indexOf('다운로드') >= 0);
      if (!dl) { cancelPanel(); return done({ step: 'NO_DOWNLOADS_IN_SIDEBAR' }); }
      dl.selected = true;
      if (!waitFor(() => where() === '다운로드', 12)) { cancelPanel(); return done({ step: 'CANNOT_GO_DOWNLOADS', where: where() }); }
    }

    phase = 'file';
    // 확장자를 숨기는 설정이면 이름이 확장자 없이 보인다 — 둘 다 맞춰 본다
    const sameAs = (name) => { const bare = name.replace(/\.[^.]+$/, ''); return (v) => nfc(v) === nfc(name) || nfc(v) === nfc(bare); };
    const sames = names.map(sameAs);
    // 시트가 막 떴을 때는 보기가 아직 안 잡힐 수 있어 잠깐 기다린다
    const view = waitFor(() => axView(p.unixId(), title), 12);
    const browser = view === 'column' ? findRole(sg, 'AXBrowser', null, 3) : null;
    const list = view === 'list';
    if (browser) {
      // 계층 보기: 열마다 항목(이름 글칸을 가진 묶음)이 있다 — 이름으로 찾은 뒤 골라서 「열기」를 누른다
      out.view = 'column';
      // 목록이 다 그려질 때까지 이름이 모두 보이기를 기다린다
      const shown = waitFor(() => {
        const vals = [];
        for (const col of browser.scrollAreas[0].scrollAreas()) {
          try { vals.push(...col.lists[0].groups.textFields[0].value()); } catch (e) { continue; }
        }
        return sames.every((s) => vals.some(s)) ? true : null;
      }, 12);
      if (!shown) { cancelPanel(); return done({ step: 'FILE_NOT_IN_LIST' }); }
      // 항목의 AXOpen(더블클릭)은 먹지 않을 때가 있다(2026-11-23 1:1 방에 mp4: 같은 AXOpen이 18번 중 14번 안 됨, 확인 시트가 안 떠 NO_CONFIRM_SHEET).
      // 사람처럼 항목을 고른 뒤 「열기」 단추를 누른다 — 고르기는 AX C API(위 axSelectInColumns).
      const pick = axSelectInColumns(p.unixId(), title, sames);
      out.selected = pick.selected;
      if (pick.err) { cancelPanel(); return done(Object.assign({ step: pick.err }, pick)); }
      if (pick.selected !== names.length) { cancelPanel(); return done({ step: 'NOT_ALL_SELECTED' }); }
      const openBtn = sg.buttons.byName('열기');
      if (!waitFor(() => { try { return openBtn.enabled(); } catch (e) { return false; } }, 12)) { cancelPanel(); return done({ step: 'NOT_SELECTED' }); }
      guard();
      openBtn.actions.byName('AXPress').perform();
    } else if (list) {
      out.view = 'list';
      const pid = p.unixId();
      // 목록이 다 그려질 때까지 이름이 모두 보이기를 기다린다(AX C API — 위 axListRows)
      const shown = waitFor(() => { const c = axListRows(pid, title); return c.cands && sames.every((s) => c.cands.some(([, , nm]) => s(nm))) ? c : null; }, 12);
      if (!shown) { cancelPanel(); return done({ step: 'FILE_NOT_IN_LIST' }); }
      // 줄 선택이 한 번에 안 먹을 때가 있다(2026-10-24 실측) — 3번까지 다시 고른다
      let rows = shown, last = null;
      const pick = waitFor(() => {
        const r = axSelectRows(pid, title, sames, rows);
        last = r;
        if (r.rc) rows = null; // 줄이 다시 그려져 없어진 요소다 — 새로 읽는다
        delay(0.3);
        return r.err || r.selected === names.length ? r : null;
      }, 3, 0.2);
      out.selected = pick ? pick.selected : 0;
      // 고르라는 명령은 받아들여졌는데(rc 0) 골라지지 않으면 그 파일이 비활성이다
      if (!pick) { cancelPanel(); return done({ step: last && last.rc === 0 ? 'FILE_DISABLED' : 'NOT_ALL_SELECTED' }); }
      if (pick.err) { cancelPanel(); return done(Object.assign({ step: pick.err }, pick)); }
      const openBtn = sg.buttons.byName('열기');
      if (!waitFor(() => { try { return openBtn.enabled(); } catch (e) { return false; } }, 12)) { cancelPanel(); return done({ step: 'NOT_SELECTED' }); }
      guard();
      openBtn.actions.byName('AXPress').perform();
    } else if (!w.sheets.length) {
      return done({ step: 'PANEL_CLOSED' }); // 우리가 닫지 않았는데 시트가 없어졌다
    } else {
      // 아이콘 보기·갤러리 보기는 아직 다루지 않는다 — 보기 방식을 바꾸지 않고 멈춘다
      cancelPanel();
      return done({ step: 'NO_FILE_VIEW' });
    }

    phase = 'confirm';
    opened = true;
    const want = names.length + '개 전송';
    const confirm = waitFor(() => {
      if (!w.sheets.length) return null;
      try { const b = w.sheets[0].buttons.name(); return b.indexOf(want) >= 0 || (b.indexOf('취소') >= 0 && b.indexOf('열기') < 0 && !w.sheets[0].uiElements[0].popUpButtons.length) ? b : null; } catch (e) { return null; }
    }, 40, 0.15);
    if (!confirm) { guard(); cancelPanel(); return done({ step: 'NO_CONFIRM_SHEET' }); }
    restoreFront(se, p);
    out.sheetButtons = confirm;
    guard();
    const sheet = w.sheets[0];
    if (mode === 'check' || confirm.indexOf(want) < 0) {
      sheet.buttons.byName('취소').actions.byName('AXPress').perform();
      delay(0.5);
      const closed = !w.sheets.length;
      return done({ ok: confirm.indexOf(want) >= 0 && closed, step: confirm.indexOf(want) >= 0 ? 'CHECK_OK' : 'COUNT_MISMATCH', sheetClosed: closed });
    }
    pressed = true;
    watchFrom = 0;
    try { sheet.buttons.byName(want).actions.byName('AXPress').perform(); } catch (e) { /* 카톡은 AXPress에 오류를 내도 실제로 보낸다 — DB로 확인 */ }
    if (names.length > 1) {
      // 사진 여러 장이면 「묶어보내기」 안내 시트(단추 「확인」 하나)가 뜰 때가 있다 — kakao-clip-ui.js와 같이 「확인」
      for (let i = 0; i < 8; i++) {
        delay(0.25);
        if (!w.sheets.length) continue;
        let b = []; try { b = w.sheets[0].buttons.name(); } catch (e) {}
        if (b.length === 1 && b[0] === '확인') {
          try { out.bundleSheet = w.sheets[0].staticTexts.value().slice(0, 2); } catch (e) {}
          w.sheets[0].buttons.byName('확인').actions.byName('AXPress').perform();
          out.bundleConfirmed = true;
          break;
        }
      }
    }
    delay(0.5);
    return done({ ok: true, step: 'PRESSED', sheetClosed: !w.sheets.length });
  } catch (e) {
    const touched = String(e).indexOf('USER_INPUT') >= 0 || (!pressed && userTouched());
    watchFrom = 0;
    if (!touched) return done({ step: 'AX_ERROR', phase, err: String(e).slice(0, 200) });
    let had = false; try { had = w.sheets.length > 0; } catch (x) {}
    // 확인 시트 단계에서 시트가 이미 없으면 사용자의 Return이 「N개 전송」을 눌렀을 수도 있다 — DB로 확인해야 한다
    return done({ step: 'USER_INPUT', phase, mayHaveSent: opened && !had, sheetClosed: closeSheet() });
  }
}
