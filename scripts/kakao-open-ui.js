// 카카오톡 본창 채팅 목록에서 닫힌 채팅 창을 연다. 마우스·클립보드를 쓰지 않고 카톡을 앞으로 띄우지 않는다
// (카톡 접근성 직접 접근(AX C API) + Return 키 하나를 카톡 PID에만).
// 사용: osascript -l JavaScript kakao-open-ui.js <창 제목> <find|open> [hint] [via] [side] [near] [scan] [members]
//  find : 목록에서 그 방 줄을 찾기까지만 한다(줄을 고르지 않고 읽음 처리도 없다)
//  open : 창을 연다. 그 제목의 창이 이미 있으면 아무것도 누르지 않고 ALREADY_OPEN
//  hint : 같은 이름의 방 줄이 여럿일 때, 줄의 미리보기 글이나 줄 배지 설명에 든 말로 하나를 고른다(나와의 채팅은 「badge me」).
//  via  : 오픈프로필로 온 1:1 대화. 본창 줄 이름은 내 오픈프로필 이름(via)이고, 그 줄은 대화 창이 아니라 제목 없는
//         「오픈프로필 대화 목록」 창을 연다. 진짜 대화 창 제목은 상대 이름(<창 제목>)이라 목록 창의 상대 줄을 한 번 더 연다.
//  side : 「오픈채팅 목록 분리」가 켜져 있을 때 그 방이 있는 쪽(open|chat). 주면 그쪽부터 찾는다.
//  near : 그 방이 그쪽 목록에서 몇 번째 줄쯤인지(0부터, 쉼표로 여럿). 그 근처 줄만 읽고, 없으면 NEAR_MISS로 멈춘다.
//  scan : 'full'이면 near 근처에 없을 때 목록을 다 읽는다(kakao-send.py --full-scan, 줄마다 약 0.07초).
//  members : DB의 그 방 인원. 주면 줄에 적힌 인원(「175명」)까지 같아야 그 방으로 본다.
// 대상 앱: 환경변수 KAKAO_BUNDLE_ID(기본 com.kakao.KakaoTalkMac), KAKAO_PID(있으면 그 PID 하나만, 번들 ID가 다르면 멈춤).
// 제한 시간: 카톡에 거는 요청 하나는 최대 3초(KAKAO_AX_TIMEOUT), 전체는 30초(scan full은 230초). 넘으면 멈춘 단계(phase)와 함께 TIMEOUT.
// 카톡이 맨 앞이면 사용자가 쓰는 중일 수 있어 3초 손을 뗄 때까지 기다린다(최대 KAKAO_MAX_WAIT 60초, 넘으면 USER_BUSY).
// System Events는 목록 분리 단추와 via 길에서만 쓴다 — 2026-12-23 2,610줄 목록에서 System Events가 4분 넘게 막혀 창을 못 연 뒤 옮겼다.
// 줄을 못 찾으면 이유를 가려 알린다: UNKNOWN_ROW_KIND(이름 앞에 모르는 종류 말), MEMBER_COUNT_DIFFERS(이름은 같고 인원이 다름),
// NEAR_MISS(짐작한 줄 근처에 없음). candidates에 비슷한 줄의 번호·이름·인원을 싣는다. 어느 경우든 아무것도 열지 않는다.
// 열면 그 방의 안 읽은 글이 읽음 처리된다(상대 화면의 숫자 1이 사라진다). 남의 1:1 방을 시험으로 열지 않는다.
// 창·메뉴 이름(카카오톡, 창, 채팅)은 한국어 UI에서 확인한 값이다. 출력: 한 줄 JSON {ok, step, ms, ...}
ObjC.import('Foundation');
ObjC.import('AppKit');
ObjC.import('CoreGraphics');
ObjC.import('ApplicationServices');
function axGet(el, attr) { const r = Ref(); return $.AXUIElementCopyAttributeValue(el, $(attr), r) === 0 ? r[0] : null; }
function axEl(el, attr) { const v = axGet(el, attr); return v ? ObjC.castRefToObject(v) : null; }
function axArr(el, attr) {
  const a = axEl(el, attr);
  const out = [];
  for (let i = 0; a && i < Number(a.count); i++) out.push(a.objectAtIndex(i));
  return out;
}
function axStr(el, attr) { const v = axGet(el, attr); if (!v) return null; try { const s = ObjC.unwrap(ObjC.castRefToObject(v)); return s === undefined || s === null ? null : String(s); } catch (e) { return null; } }
function axSet(el, attr, v) { return $.AXUIElementSetAttributeValue(el, $(attr), $(v)); }
function axPress(el) { return $.AXUIElementPerformAction(el, $('AXPress')) === 0; }
function axKids(el, role) { return axArr(el, 'AXChildren').filter((k) => axStr(k, 'AXRole') === role); }
function axMainWindow(app) { return axArr(app, 'AXWindows').find((w) => axStr(w, 'AXTitle') === '카카오톡') || null; }
function axList(main) {
  const sa = axKids(main, 'AXScrollArea')[0];
  return sa ? axArr(sa, 'AXChildren').find((k) => ['AXTable', 'AXOutline'].indexOf(axStr(k, 'AXRole')) >= 0) || null : null;
}
// 줄 첫 칸의 글자칸들(방 이름·인원·시각)
function axRowTexts(row) {
  const cell = axArr(row, 'AXChildren')[0];
  return cell ? axKids(cell, 'AXStaticText').map((k) => axStr(k, 'AXValue') || '') : [];
}
function envStr(k) { const v = $.NSProcessInfo.processInfo.environment.objectForKey(k); return v.isNil() ? '' : ObjC.unwrap(v); }
function envNum(k, d) { const s = envStr(k), n = s === '' ? NaN : Number(s); return n >= 0 ? n : d; }

function kakaoApp() {
  const bundle = envStr('KAKAO_BUNDLE_ID') || 'com.kakao.KakaoTalkMac';
  const pid = Number(envStr('KAKAO_PID') || 0);
  if (pid) {
    const a = $.NSRunningApplication.runningApplicationWithProcessIdentifier(pid);
    if (a.isNil()) return { err: 'NO_APP', pid };
    const b = ObjC.unwrap(a.bundleIdentifier);
    return b === bundle ? { pid } : { err: 'WRONG_APP', pid, bundle: b, want: bundle };
  }
  const as = $.NSRunningApplication.runningApplicationsWithBundleIdentifier(bundle);
  const n = Number(as.count);
  if (n !== 1) return { err: n ? 'APP_COUNT' : 'NO_APP', bundle, n };
  return { pid: Number(as.objectAtIndex(0).processIdentifier) };
}

// 본창 목록 줄 이름이 창 제목인지. 카톡 26.10.0부터 줄 첫 글자칸에 방 종류가 붙는다(「오픈채팅, <방 이름>」·「나와의 채팅, <내 이름>」,
// 2026-11-25 복제본 카톡 26.8.0 → 26.10.0 뒤 실측. 「팀채팅, <방 이름>」은 2026-12-23 실측). 26.8.0까지는 방 이름만 있었다. 확인한 종류 말만 떼고 비교한다.
const ROW_KIND = ['오픈채팅', '나와의 채팅', '팀채팅'];
// 이름 없는 단체방 제목은 멤버 이름을 쉼표로 이은 것인데, 카톡 목록·창과 아카이브(DB)의 멤버 순서가 다를 수 있다
// (2026-12-04 실측: 아카이브 「가, 나, 다」, 목록 「다, 나, 가」). DB에는 그 순서 정보가 없어, 쉼표가 있는 이름끼리는
// 멤버 묶음을 정렬해 비교한다. 같은 사람들로 된 창이 둘 이상이면 창을 고르지 않고 멈춘다(AMBIGUOUS_WINDOWS).
function memberKey(s) { return String(s).normalize('NFC').split(',').map((x) => x.trim()).filter(Boolean).sort().join('\u0000'); }
function sameTitle(a, b) {
  const x = String(a).normalize('NFC'), y = String(b).normalize('NFC');
  return x === y || (x.indexOf(',') >= 0 && y.indexOf(',') >= 0 && memberKey(x) === memberKey(y));
}
function sameRowName(t, title) {
  const a = String(t).normalize('NFC'), b = String(title).normalize('NFC');
  if (a === b) return true;
  const kind = ROW_KIND.find((k) => a.indexOf(k + ', ') === 0);
  // 종류 말이 붙은 줄은 그 말을 뗀 나머지만 비교한다(종류 말이 멤버 이름처럼 섞여 들어가지 않게).
  return kind ? sameTitle(a.slice(kind.length + 2), b) : sameTitle(a, b);
}

// 줄에 적힌 인원(「175명」·「1,204명」). 이름 다음 칸에만 있고, 1:1처럼 없으면 null.
function rowMembers(texts) { const m = /^([\d,]+)명$/.exec(String(texts[1] || '').normalize('NFC')); return m ? Number(m[1].replace(/,/g, '')) : null; }
// 줄이 그 방인지: 'match' | 'members'(이름은 같고 인원이 다름) | 'kind'(「모르는 말, 방 이름」 꼴) | ''.
// want는 DB 인원(모르면 null). 줄에 인원이 없으면 3명 이상인 방일 때만 다르다고 본다(1:1 줄에는 인원이 안 나온다).
// 「모르는 말, 이름」은 멤버 이름을 이은 단체방(「가람, 나래」)일 수도 있어 그 방으로 치지 않는다.
function judgeRow(texts, title, want) {
  if (!texts.length) return '';
  const name = String(texts[0]).normalize('NFC'), t = String(title).normalize('NFC');
  const n = rowMembers(texts);
  const sameCount = want === null || (n === null ? want <= 2 : n === want);
  if (sameRowName(name, t)) return sameCount ? 'match' : 'members';
  const at = name.indexOf(', ');
  return at > 0 && sameCount && sameTitle(name.slice(at + 2), t) ? 'kind' : '';
}

function waitFor(fn, tries, step) {
  for (let i = 0; i < tries; i++) { const v = fn(); if (v) return v; delay(step || 0.25); }
  return null;
}

function frontApp() {
  // 이 프로세스에는 이벤트 고리가 없어, 잠깐 돌려야 맨 앞 앱 정보가 새로 온다
  $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.02));
  const a = $.NSWorkspace.sharedWorkspace.frontmostApplication;
  return a.isNil() ? { pid: 0, name: null } : { pid: Number(a.processIdentifier), name: ObjC.unwrap(a.localizedName) };
}

// 창을 여는 동안 카톡 창이 사용자가 보던 창 위로 올라올 때가 있다. 화면 맨 위 보통 창이 카톡 것이고 카톡이 맨 앞 앱이 아니면,
// 그 순간 맨 앞 앱의 초점 창을 다시 맨 위로 올린다. 시작할 때 창을 잡아 두지 않는다 — 그사이 앱을 바꾸면 낡은 창을 올리게 된다.
// 돌려주는 값: true = 올려 놓음, false = 보던 창이 그대로 맨 위, null = 카톡이 맨 앞 앱이거나 확인하지 못함.
function restoreFront(pid) {
  try {
    const front = frontApp();
    if (!front.pid || front.pid === pid) return null;
    const windows = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly | $.kCGWindowListExcludeDesktopElements, 0)));
    const top = windows.find((w) => w.kCGWindowLayer === 0);
    if (!top || top.kCGWindowOwnerPID !== pid) return false;
    const w = axEl($.AXUIElementCreateApplication(front.pid), 'AXFocusedWindow');
    return w ? $.AXUIElementPerformAction(w, $('AXRaise')) === 0 : null;
  } catch (e) { return null; }
}

// 카톡이 맨 앞이고 방금까지 키보드·마우스를 썼으면 손을 뗄 때까지 기다린다. 다른 앱을 쓰는 중이면 기다리지 않는다.
function waitQuiet(pid) {
  const quiet = envNum('KAKAO_QUIET_SEC', 3), max = envNum('KAKAO_MAX_WAIT', 60), t0 = Date.now();
  const since = () => Math.min(...[1, 3, 25, 10, 22].map((t) => Number($.CGEventSourceSecondsSinceLastEventType(1, t))));
  for (;;) {
    const waited = (Date.now() - t0) / 1000;
    if (frontApp().pid !== pid || since() >= quiet) return { waited };
    if (waited >= max) return { err: 'USER_BUSY', waited };
    delay(0.25);
  }
}

function rowMenuOpen(cell) {
  cell.actions.byName('AXShowMenu').perform();
  const menu = waitFor(() => { try { return cell.menus.length ? cell.menus[0] : null; } catch (e) { return null; } }, 12);
  if (!menu) return { step: 'NO_ROW_MENU' };
  const items = menu.menuItems();
  const openItem = items.find((m) => { try { return m.name() === '채팅방 열기'; } catch (e) { return false; } });
  if (!openItem) {
    const menuItems = items.map((m) => { try { return String(m.name()); } catch (e) { return ''; } });
    try { menu.actions.byName('AXCancel').perform(); } catch (e) {}
    return { step: 'NO_OPEN_ITEM', menuItems };
  }
  openItem.actions.byName('AXPress').perform();
  return { step: 'PRESSED' };
}

function profileRows(p, title) {
  // 제목 없는 창 가운데 표 줄 첫 글자칸이 title인 줄을 모두 찾는다(오픈프로필 대화 목록 창).
  const hits = [];
  let wins = [];
  try { wins = p.windows(); } catch (e) { return hits; }
  for (const w of wins) {
    let n = null;
    try { n = w.name(); } catch (e) { continue; }
    if (n !== '') continue;
    let rows = [];
    try { rows = w.scrollAreas[0].tables[0].rows(); } catch (e) { continue; }
    for (const r of rows) {
      try {
        const c = r.uiElements[0];
        const t = c.staticTexts.value();
        if (t.length && sameTitle(t[0], title)) hits.push({ c, texts: t.slice(0, 3).map((s) => String(s).slice(0, 30)) });
      } catch (e) {}
    }
  }
  return hits;
}

function run(argv) {
  const [title, mode, hint, via, side, nearArg, scanArg, membersArg] = argv;
  const fullScan = scanArg === 'full';
  const nearRows = /^\d+(,\d+)*$/.test(nearArg || '') ? nearArg.split(',').map(Number) : [];
  const want = /^\d+$/.test(membersArg || '') && Number(membersArg) > 0 ? Number(membersArg) : null;
  let t0 = Date.now();
  // 줄 번호 짐작이 없으면(--chat-id 없이 열기) 목록을 다 읽을 수밖에 없다
  const budget = fullScan || !nearRows.length ? 230000 : 30000;
  let phase = 'start';
  const out = { ok: false, step: '', title, ms: {} };
  const lap = (k) => { out.ms[k] = Date.now() - t0; }; // 단계별 누적 시간(ms)
  const inTime = () => { if (Date.now() - t0 > budget) throw new Error('TIMEOUT'); };
  let restoreList = null; // 목록 쪽을 바꿨으면 처음 쪽으로 되돌리는 함수
  let restoreSearch = null; // 검색칸을 비웠으면 그 글자를 되돌리는 함수
  let touched = 0; // 본창을 건드리기 시작한 뒤의 카톡 PID — 끝날 때 창 순서를 되돌릴지 본다
  const done = (o) => {
    Object.assign(out, o);
    if (restoreList) { const r = restoreList; restoreList = null; try { out.listRestored = r(); } catch (e) { out.listRestored = false; } }
    if (restoreSearch) { const r = restoreSearch; restoreSearch = null; try { out.searchRestored = r(); } catch (e) { out.searchRestored = false; } }
    if (touched) { const raised = restoreFront(touched); touched = 0; if (raised !== null) out.frontRaised = raised; }
    out.front1 = frontApp().name;
    lap('end');
    return JSON.stringify(out);
  };
  // openlist: via 길 안에서만 쓴다 — 본창 줄에서 Return까지만 누르고 그 제목의 창을 기다리지 않는다.
  if (mode !== 'find' && mode !== 'open' && mode !== 'openlist') return done({ step: 'BAD_MODE' });
  if (!title) return done({ step: 'NO_TITLE' });
  try {
    // 카톡이 답하지 않아도 요청 하나가 오래 막히지 않게 한다(이 프로세스의 모든 접근성 요청에 적용)
    $.AXUIElementSetMessagingTimeout($.AXUIElementCreateSystemWide(), envNum('KAKAO_AX_TIMEOUT', 3));
    const k = kakaoApp();
    if (k.err) return done(Object.assign({ step: k.err }, k));
    const pid = k.pid;
    const app = $.AXUIElementCreateApplication(pid);
    out.front0 = frontApp().name;
    const nfc = (s) => String(s).normalize('NFC');
    const names = () => axArr(app, 'AXWindows').map((w) => nfc(axStr(w, 'AXTitle') || ''));
    const count = (t) => names().filter((n) => sameTitle(n, t)).length;
    if (!axGet(app, 'AXWindows')) return done({ step: 'APP_NOT_RESPONDING' });
    const same = count(title);
    if (same > 1) return done({ step: 'AMBIGUOUS_WINDOWS', count: same });
    if (same === 1) return done({ ok: true, step: 'ALREADY_OPEN' });
    if (via) {
      phase = 'via';
      out.via = via;
      const ps = Application('System Events').processes.whose({ unixId: pid })();
      if (!ps.length) return done({ step: 'NO_APP' });
      const p = ps[0];
      let ph = profileRows(p, title);
      if (!ph.length) {
        const sub = JSON.parse(run([via, mode === 'find' ? 'find' : 'openlist', hint || '']));
        out.viaStep = sub.step;
        if (mode === 'find') return done({ ok: !!sub.ok, step: sub.ok ? 'FOUND_VIA' : sub.step });
        if (!sub.ok) return done({ step: 'VIA_' + sub.step });
        ph = waitFor(() => { const h = profileRows(p, title); return h.length ? h : null; }, 16) || [];
      }
      if (ph.length !== 1) return done({ step: ph.length ? 'AMBIGUOUS_PROFILE_ROW' : 'NOT_IN_PROFILE_LIST', count: ph.length });
      out.profileRow = ph[0].texts;
      if (mode === 'find') return done({ ok: true, step: 'FOUND_IN_PROFILE_LIST' });
      const r = rowMenuOpen(ph[0].c);
      if (r.step !== 'PRESSED') return done(r);
      const opened = waitFor(() => count(title) === 1, 24);
      return done({ ok: !!opened, step: opened ? 'OPENED' : 'NOT_OPENED_AFTER_PRESS' });
    }

    phase = 'quiet';
    const q = waitQuiet(pid);
    if (q.waited >= 0.5) out.waited = q.waited;
    if (q.err) return done({ step: q.err });
    t0 = Date.now(); // 손을 뗄 때까지 기다린 시간은 제한 시간에 넣지 않는다

    phase = 'tab';
    touched = pid;
    // 채팅 탭에만 있는 것: 머리글 「채팅」 글자칸이나 「채팅방 추가」 단추
    const chatTab = () => {
      const w = axMainWindow(app);
      if (!w) return null;
      const has = axArr(w, 'AXChildren').some((e) => { const r = axStr(e, 'AXRole'); return (r === 'AXStaticText' && axStr(e, 'AXValue') === '채팅') || (r === 'AXButton' && axStr(e, 'AXDescription') === '채팅방 추가'); });
      return has ? w : null;
    };
    let main = chatTab();
    if (!main) {
      const bar = axEl(app, 'AXMenuBar');
      const menu = bar && axArr(bar, 'AXChildren').find((m) => axStr(m, 'AXTitle') === '창');
      const sub = menu && axArr(menu, 'AXChildren')[0];
      const item = sub && axArr(sub, 'AXChildren').find((m) => axStr(m, 'AXTitle') === '채팅');
      if (!item) return done({ step: 'NO_CHAT_MENU_ITEM' });
      axPress(item);
      main = waitFor(chatTab, 20);
      if (!main) return done({ step: 'NO_CHAT_TAB' });
    }
    lap('tab');

    // 본창 검색칸에 글자가 남아 있으면 목록이 걸러져 방을 못 찾는다(줄 수 0~수십). 「취소」 단추로 비우고, 끝날 때 그 글자를 되돌린다.
    // 카톡이 맨 앞이면 사용자가 지금 찾는 중일 수 있어 건드리지 않는다.
    phase = 'search';
    const rowsNow = () => { const l = axList(main), v = l && axEl(l, 'AXRows'); return v ? Number(v.count) : 0; };
    const searchField = () => axKids(main, 'AXTextField')[0];
    const searchButton = () => axKids(main, 'AXButton').find((b) => axStr(b, 'AXDescription') === '검색');
    const field = searchField();
    const typed = field ? axStr(field, 'AXValue') || '' : '';
    if (typed) {
      if (frontApp().pid === pid) return done({ step: 'SEARCH_FILTERED' });
      out.searchCleared = true;
      restoreSearch = () => {
        if (!searchField()) { axPress(searchButton()); waitFor(searchField, 20, 0.05); }
        axSet(searchField(), 'AXValue', typed);
        return axStr(searchField(), 'AXValue') === typed;
      };
      // 글자만 비우면 목록이 걸러진 채 남을 때가 있다(2026-12-22 실측 4번 중 3번) — 비우고 검색칸을 아예 닫는다
      const cancel = axArr(field, 'AXChildren').find((b) => axStr(b, 'AXDescription') === '취소');
      if (cancel) axPress(cancel);
      if (!waitFor(() => !(axStr(field, 'AXValue') || ''), 20, 0.05)) return done({ step: 'SEARCH_FILTERED' });
      delay(0.2);
      axPress(searchButton());
      if (!waitFor(() => !searchField(), 20, 0.05)) return done({ step: 'SEARCH_FILTERED' });
      delay(0.8); // 닫힌 뒤 약 0.6초 동안은 걸러진 목록이 그대로다
      let prev = -1;
      waitFor(() => { const c = rowsNow(); const ok = c > 0 && c === prev; prev = c; return ok; }, 10, 0.2);
      lap('search');
    }

    phase = 'rows';
    let rows = [];
    let seen = {}; // 줄 번호 → 읽은 글자칸들. 한 줄은 한 번만 읽는다(줄마다 약 0.07초).
    const load = () => {
      seen = {};
      rows = waitFor(() => { const l = axList(main); const r = l ? axArr(l, 'AXRows') : []; return r.length ? r : null; }, 12) || [];
      out.rowCount = rows.length;
    };
    // 미리보기 글은 정적 글자가 아니라 줄 안 글칸에 있다. hint는 줄의 나머지 글자칸·미리보기·배지 설명에 맞춰 본다.
    const hinted = (i, t) => {
      const cell = axArr(rows[i], 'AXChildren')[0];
      const previews = axKids(cell, 'AXScrollArea').map((a) => axKids(a, 'AXTextArea').map((x) => axStr(x, 'AXValue') || '').join(' '));
      const badges = axKids(cell, 'AXImage').map((x) => axStr(x, 'AXDescription') || '');
      // 카톡 26.10은 배지 그림을 내주지 않는다(2026-12-23) — 줄 이름 앞의 방 종류를 예전 배지 말로도 맞춰 본다
      const name = nfc(t[0] || '');
      if (name.indexOf('나와의 채팅, ') === 0) badges.push('badge me');
      if (name.indexOf('오픈채팅, ') === 0) badges.push('badge openchat room');
      return t.slice(1).concat(previews, badges).some((x) => nfc(x).indexOf(nfc(hint)) >= 0);
    };
    const verdict = {}; // 줄 번호 → judgeRow 결과
    const look = (i) => {
      if (i < 0 || i >= rows.length || seen[i]) return verdict[i] === 'match';
      inTime();
      seen[i] = axRowTexts(rows[i]);
      verdict[i] = judgeRow(seen[i], title, want);
      if (verdict[i] === 'match' && hint && !hinted(i, seen[i])) verdict[i] = '';
      return verdict[i] === 'match';
    };
    // 짐작한 줄에서 위아래로 넓혀 가며 찾는다. DB 순서와 앱 순서는 대개 한 줄 안에서 맞는다(2026-12-23 위쪽 218줄: 126줄 같고 92줄은 1 차이).
    // 짐작은 여럿일 수 있다(「안 읽은 방 먼저」 정렬인지 DB로 알 수 없다). 찾은 줄 위아래 NEAR_MORE줄에 같은 방으로 보이는 줄이 또 있으면 고르지 않는다.
    const NEAR = 20, NEAR_MORE = 2;
    const findNear = () => {
      const gs = nearRows.map((g) => Math.min(rows.length - 1, Math.max(0, g)));
      let hit = -1;
      for (let d = 0; d <= NEAR && hit < 0; d++) for (const g of gs) for (const i of d ? [g - d, g + d] : [g]) if (hit < 0 && look(i)) hit = i;
      const hits = hit < 0 ? [] : [hit];
      for (let d = 1; hit >= 0 && d <= NEAR_MORE; d++) for (const i of [hit - d, hit + d]) if (look(i)) hits.push(i);
      out.near = { guess: gs, read: Object.keys(seen).length };
      return hits;
    };
    const findAll = () => { const hits = []; for (let i = 0; i < rows.length; i++) if (look(i)) hits.push(i); return hits; };
    // 못 찾았을 때 왜인지: 읽은 줄 가운데 이름이나 인원이 비슷한 줄을 최대 5개 보여 준다.
    const why = (step) => {
      const idx = Object.keys(seen).map(Number);
      const line = (i) => ({ row: i, name: seen[i][0], members: rowMembers(seen[i]) });
      const kind = idx.filter((i) => verdict[i] === 'kind'), members = idx.filter((i) => verdict[i] === 'members');
      const like = idx.filter((i) => { const n = nfc(seen[i][0] || ''), t = nfc(title); return n && (n.indexOf(t) >= 0 || t.indexOf(n) >= 0); });
      const show = kind.length ? kind : members.length ? members : like;
      return { step: kind.length ? 'UNKNOWN_ROW_KIND' : members.length ? 'MEMBER_COUNT_DIFFERS' : step, wantMembers: want, candidates: show.slice(0, 5).map(line) };
    };

    // 「오픈채팅 목록 분리」가 켜져 있을 때만 「오픈채팅」 단추가 있다. 그때만 System Events로 쪽을 바꾼다(2026-11-18 실측한 길 그대로).
    let was = '', listSide = () => '', showSide = null;
    if (axKids(main, 'AXButton').some((b) => axStr(b, 'AXDescription') === '오픈채팅')) {
      const w = Application('System Events').processes.whose({ unixId: pid })()[0].windows.byName('카카오톡');
      const sideBtn = (s) => w.buttons.whose({ description: s === 'open' ? '오픈채팅' : '채팅' })[0];
      listSide = () => {
        try {
          const tri = w.images().find((i) => { try { return String(i.description()).indexOf('common icon triangledown') === 0; } catch (e) { return false; } });
          return tri ? (tri.position()[0] > sideBtn('open').position()[0] ? 'open' : 'chat') : '';
        } catch (e) { return ''; }
      };
      showSide = (s) => { sideBtn(s).actions.byName('AXPress').perform(); return !!waitFor(() => listSide() === s, 20); };
      was = listSide();
    }
    out.listSide = was || 'none';
    const order = !was ? [''] : (side === 'open' || side === 'chat') && side !== was ? [side, was] : [was, was === 'open' ? 'chat' : 'open'];
    let found = [];
    let miss = null;
    for (const s of order) {
      if (s && s !== listSide()) {
        phase = 'list-side';
        if (!showSide(s)) return done({ step: 'LIST_NOT_SWITCHED' });
        out.listSwitched = s;
        restoreList = s === was ? null : () => showSide(was);
        phase = 'rows';
      }
      load();
      if (!rows.length) return done({ step: 'NO_LIST' });
      // 짐작한 줄 번호는 그 방이 있는 쪽 목록 기준이다(분리가 꺼져 있으면 한 목록 기준)
      const guessed = nearRows.length && (!s || s === side);
      if (guessed) found = findNear();
      if (!found.length && guessed && !fullScan) { lap('find'); return done(why('NEAR_MISS')); }
      if (!found.length) found = findAll();
      if (found.length) break;
      miss = why('NOT_IN_LIST');
    }
    lap('find');
    if (!found.length) return done(miss);
    if (found.length > 1) return done({ step: 'AMBIGUOUS', candidates: found.map((i) => ({ row: i, name: seen[i][0], members: rowMembers(seen[i]) })) });
    out.row = found[0];
    out.members = rowMembers(seen[found[0]]);
    if (mode === 'find') return done({ ok: true, step: 'FOUND' });

    // 줄을 선택하고 Return을 카톡 PID에만 보낸다(목록에서 한 번 클릭 → Return과 같은 길). 화면 밖 줄도 선택되어 스크롤이 필요 없다.
    // PID로 보낸 키는 그 앱의 주 창·초점 요소로 간다. 채팅 창 입력칸에 들어가면 치던 글이 보내질 수 있어, 선택된 줄이 그 방 하나이고
    // 본창이 주 창이며 초점이 본창 목록에 있는 것을 확인한 뒤에만 보낸다. 하나라도 아니면 키를 보내지 않고 멈춘다.
    phase = 'select';
    const before = names();
    const list = axList(main);
    axSet(rows[found[0]], 'AXSelected', true);
    const only = () => { const s = axArr(list, 'AXSelectedRows'); return s.length === 1 && judgeRow(axRowTexts(s[0]), title, want) === 'match'; };
    if (!waitFor(only, 10, 0.1)) return done({ step: 'SELECT_NOT_CONFIRMED' });
    phase = 'focus';
    axSet(main, 'AXMain', true);
    axSet(list, 'AXFocused', true);
    const focused = () => {
      const w = axEl(app, 'AXFocusedWindow'), e = axEl(app, 'AXFocusedUIElement');
      return !!w && !!e && axStr(w, 'AXTitle') === '카카오톡' && ['AXTable', 'AXOutline', 'AXRow', 'AXCell'].indexOf(axStr(e, 'AXRole')) >= 0;
    };
    if (!waitFor(focused, 10, 0.1)) return done({ step: 'FOCUS_NOT_CONFIRMED' });
    restoreFront(pid);
    if (!only() || !focused()) return done({ step: 'SELECT_CHANGED' });
    inTime();
    phase = 'return';
    for (const down of [true, false]) $.CGEventPostToPid(pid, $.CGEventCreateKeyboardEvent($(), 36, down)); // 36 = Return
    lap('pressed');
    if (mode === 'openlist') return done({ ok: true, step: 'PRESSED_LIST' });
    if (waitFor(() => count(title) >= 1, 60, 0.1)) { lap('opened'); return done({ ok: true, step: 'OPENED' }); }
    // 다른 방 창이 열렸으면 이름을 알린다
    const extra = names().filter((n) => n && before.indexOf(n) < 0);
    return done({ step: extra.length ? 'OPENED_OTHER_WINDOW' : 'NOT_OPENED_AFTER_PRESS', other: extra });
  } catch (e) {
    const late = String(e).indexOf('TIMEOUT') >= 0;
    return done({ step: late ? 'TIMEOUT' : 'AX_ERROR', phase, err: late ? undefined : String(e).slice(0, 200) });
  }
}
