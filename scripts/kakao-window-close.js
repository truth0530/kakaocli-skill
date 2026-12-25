// 채팅 창 하나를 닫는다. 입력칸에 글이 있거나 읽지 못하면, 같은 제목 창이 둘 이상이면 닫지 않는다.
// 사용: osascript -l JavaScript kakao-window-close.js <창 제목> [list] → {ok, step} (list면 창 제목 목록만)
ObjC.import('AppKit');
ObjC.import('ApplicationServices');
function axGet(el, attr) { const r = Ref(); return $.AXUIElementCopyAttributeValue(el, $(attr), r) === 0 ? r[0] : null; }
function axArr(el, attr) { const v = axGet(el, attr); if (!v) return []; const a = ObjC.castRefToObject(v), out = []; for (let i = 0; i < Number(a.count); i++) out.push(a.objectAtIndex(i)); return out; }
function axStr(el, attr) { const v = axGet(el, attr); if (!v) return ''; try { return String(ObjC.unwrap(ObjC.castRefToObject(v)) || ''); } catch (e) { return ''; } }
function run(argv) {
  const env = $.NSProcessInfo.processInfo.environment.objectForKey('KAKAO_BUNDLE_ID');
  const apps = $.NSRunningApplication.runningApplicationsWithBundleIdentifier(env.isNil() ? 'com.kakao.KakaoTalkMac' : ObjC.unwrap(env));
  if (Number(apps.count) !== 1) return JSON.stringify({ ok: false, step: 'APP_COUNT' });
  const app = $.AXUIElementCreateApplication(Number(apps.objectAtIndex(0).processIdentifier));
  const nfc = (s) => String(s).normalize('NFC');
  const wins = () => axArr(app, 'AXWindows');
  if (argv[1] === 'list') return JSON.stringify({ ok: true, step: 'LIST', titles: wins().map((w) => nfc(axStr(w, 'AXTitle'))) });
  const find = () => wins().filter((w) => nfc(axStr(w, 'AXTitle')) === nfc(argv[0]));
  const hit = find();
  if (hit.length !== 1) return JSON.stringify({ ok: hit.length === 0, step: hit.length ? 'AMBIGUOUS_WINDOWS' : 'NOT_OPEN' });
  const box = axArr(hit[0], 'AXChildren').filter((s) => axStr(s, 'AXRole') === 'AXScrollArea')
    .reduce((all, s) => all.concat(axArr(s, 'AXChildren')), []).filter((t) => axStr(t, 'AXRole') === 'AXTextArea');
  if (box.length !== 1 || axStr(box[0], 'AXValue').length) return JSON.stringify({ ok: false, step: 'DRAFT_OR_UNREADABLE' });
  const x = axGet(hit[0], 'AXCloseButton');
  if (!x) return JSON.stringify({ ok: false, step: 'NO_CLOSE_BUTTON' });
  $.AXUIElementPerformAction(ObjC.castRefToObject(x), $('AXPress'));
  for (let i = 0; i < 20; i++) { if (!find().length) return JSON.stringify({ ok: true, step: 'CLOSED' }); delay(0.1); }
  return JSON.stringify({ ok: false, step: 'STILL_OPEN' });
}
