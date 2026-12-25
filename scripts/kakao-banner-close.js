// 화면에 떠 있는 알림 배너 하나를 「닫기」로 닫는다. 「모두 지우기」 같은 다른 동작은 누르지 않는다.
// 사용: osascript -l JavaScript kakao-banner-close.js → {"closed": 0|1}
function run() {
  const p = Application('System Events').processes.byName('NotificationCenter');
  const walk = (e, d) => {
    let acts = [];
    try { acts = e.actions(); } catch (x) {}
    for (const a of acts) {
      let ds = '';
      try { ds = a.description(); } catch (x) {}
      if (ds === '닫기' || ds === 'Close') { try { a.perform(); return true; } catch (x) {} }
    }
    if (d <= 0) return false;
    let kids = [];
    try { kids = e.uiElements(); } catch (x) {}
    return kids.some((k) => walk(k, d - 1));
  };
  let closed = 0;
  try { for (const w of p.windows()) if (walk(w, 7)) { closed = 1; break; } } catch (x) {}
  return JSON.stringify({ closed });
}
