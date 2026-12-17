// DiscloDesk — 最小限の画面補助（外部ライブラリなし）
(function () {
  "use strict";

  // 確認ダイアログ：data-confirm="メッセージ"
  document.addEventListener("submit", function (e) {
    var f = e.target;
    var msg = f.getAttribute("data-confirm");
    var btn = e.submitter;
    if (btn && btn.getAttribute("data-confirm")) msg = btn.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
    // 二重送信防止
    if (btn && !btn.hasAttribute("data-noblock")) {
      setTimeout(function () { btn.disabled = true; }, 0);
      setTimeout(function () { btn.disabled = false; }, 4000);
    }
  });

  // 印刷ボタン
  document.querySelectorAll("[data-print]").forEach(function (b) {
    b.addEventListener("click", function () { window.print(); });
  });

  // 受付フォーム：請求者区分に応じた必要書類の表示、外部照会欄の出し分け
  var form = document.getElementById("caseform");
  if (form) {
    var rcDocs = JSON.parse(form.getAttribute("data-rcdocs") || "{}");
    var rtInfo = JSON.parse(form.getAttribute("data-rtinfo") || "{}");
    var docNames = JSON.parse(form.getAttribute("data-docnames") || "{}");
    var rc = form.querySelector("[name=requester_category]");
    var rt = form.querySelector("[name=request_type]");
    var out = document.getElementById("reqdocs");
    var ext = document.getElementById("extfields");
    var basis = document.getElementById("rtbasis");
    function upd() {
      if (rc && out) {
        var codes = rcDocs[rc.value] || [];
        var info = rtInfo[rt.value] || {};
        if (info.consent && codes.indexOf("CONSENT") < 0) codes = codes.concat(["CONSENT"]);
        out.textContent = codes.length ? codes.map(function (c) { return docNames[c] || c; }).join("、") : "（なし）";
      }
      if (rt) {
        var inf = rtInfo[rt.value] || {};
        if (ext) ext.classList.toggle("hidden", inf.category !== "external");
        if (basis) basis.textContent = inf.basis || "";
      }
    }
    if (rc) rc.addEventListener("change", upd);
    if (rt) rt.addEventListener("change", upd);
    upd();
  }

  // 手数料：手修正チェック時のみ数量入力を有効化
  document.querySelectorAll("[data-manual]").forEach(function (cb) {
    var input = document.getElementById(cb.getAttribute("data-manual"));
    function u() { if (input) input.readOnly = !cb.checked; }
    cb.addEventListener("change", u); u();
  });

  // 全選択
  document.querySelectorAll("[data-checkall]").forEach(function (cb) {
    cb.addEventListener("change", function () {
      document.querySelectorAll(cb.getAttribute("data-checkall")).forEach(function (x) { x.checked = cb.checked; });
    });
  });

  // パスワード表示のコピー
  document.querySelectorAll("[data-copy]").forEach(function (b) {
    b.addEventListener("click", function () {
      var t = document.getElementById(b.getAttribute("data-copy"));
      if (!t) return;
      var text = t.textContent.trim();
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(function () { b.textContent = "コピーしました"; });
    });
  });

  // 自動ログアウト前の警告（サーバ側でも期限切れ判定する）
  var body = document.body;
  var timeout = parseInt(body.getAttribute("data-timeout") || "0", 10);
  if (timeout > 0) {
    setTimeout(function () {
      var bar = document.createElement("div");
      bar.className = "flash warn noprint";
      bar.style.position = "fixed"; bar.style.bottom = "10px"; bar.style.right = "10px"; bar.style.zIndex = 99;
      bar.textContent = "まもなく自動ログアウトします。入力中の内容は保存してください。";
      document.body.appendChild(bar);
    }, Math.max(1, timeout - 2) * 60 * 1000);
  }
})();
