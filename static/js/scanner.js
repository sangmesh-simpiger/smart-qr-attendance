(function () {
  var root = document.getElementById("scanner");
  if (!root) return;

  var endpoint = root.dataset.endpoint;
  var sessionId = Number(root.dataset.session);
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var message = document.getElementById("scan-message");
  var startButton = document.getElementById("start-scan");
  var stopButton = document.getElementById("stop-scan");
  var manualForm = document.getElementById("manual-form");
  var manualInput = document.getElementById("manual-input");
  var countEl = document.getElementById("present-count");
  var roster = document.getElementById("roster");

  var scanner = null;
  var running = false;
  var starting = false;
  var busy = false;
  var lastText = "";
  var lastAt = 0;
  var closed = false;

  function show(kind, text) {
    message.className = "msg " + kind;
    message.textContent = text;
  }

  function cameraMessage(error) {
    var name = (error && error.name) || "";
    var text = String((error && error.message) || error || "");
    if (name === "NotAllowedError" || name === "SecurityError" || /permission|denied|not allowed/i.test(text)) {
      return "Camera access was blocked. Allow camera permission in your browser's site settings, then tap Start camera again.";
    }
    if (name === "NotFoundError" || /no camera|requested device not found|not found/i.test(text)) {
      return "No camera was found on this device. You can type the student ID below instead.";
    }
    if (name === "NotReadableError" || /could not start|in use|readable/i.test(text)) {
      return "The camera is busy. Close other apps or tabs that use it, then try again.";
    }
    return "The camera could not be started. You can type the student ID below instead.";
  }

  function markRoster(student, count) {
    if (countEl && typeof count === "number") countEl.textContent = String(count);
    if (!roster || !student) return;
    var row = roster.querySelector('li[data-id="' + student.id.replace(/"/g, "") + '"]');
    if (!row) return;
    row.classList.add("is-present");
    var badge = row.querySelector(".badge");
    if (badge) {
      badge.textContent = "Present";
      badge.className = "badge badge-ok";
    }
  }

  function send(code) {
    return fetch(endpoint, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ session_id: sessionId, student_id: code })
    }).then(function (response) {
      return response.json().then(
        function (data) { return { status: response.status, data: data }; },
        function () {
          return { status: response.status, data: { ok: false, code: "bad_response", message: "Unexpected response from the server." } };
        }
      );
    });
  }

  function submit(code) {
    code = String(code || "").trim();
    if (!code) {
      show("error", "Enter or scan a student ID first.");
      return Promise.resolve();
    }
    var now = Date.now();
    if (code === lastText && now - lastAt < 3000) return Promise.resolve();
    if (busy || closed) return Promise.resolve();
    lastText = code;
    lastAt = now;
    busy = true;
    return send(code).then(function (result) {
      var data = result.data;
      if (data.ok) {
        show("success", data.message);
        markRoster(data.student, data.present_count);
        if (navigator.vibrate) navigator.vibrate(60);
      } else if (data.code === "duplicate") {
        show("warn", data.message);
      } else if (data.code === "invalid_qr" || data.code === "wrong_class") {
        show("error", data.message);
      } else if (data.code === "session_closed") {
        closed = true;
        stop();
        show("error", data.message);
      } else if (data.code === "auth_required" || data.code === "csrf") {
        show("error", data.message + " Reload this page.");
      } else {
        show("error", data.message || "Could not save attendance.");
      }
    }).catch(function () {
      show("error", "Network problem. Check your connection and scan again.");
    }).then(function () {
      busy = false;
    });
  }

  function stop() {
    if (!scanner || !running) return Promise.resolve();
    running = false;
    return scanner.stop().catch(function () {}).then(function () {
      startButton.hidden = false;
      stopButton.hidden = true;
    });
  }

  function begin(facingMode) {
    var config = {
      fps: 10,
      aspectRatio: 1,
      qrbox: function (width, height) {
      var size = Math.max(150, Math.floor(Math.min(width, height) * 0.7));        return { width: size, height: size };
      }
    };
    return scanner.start({ facingMode: facingMode }, config, function (text) { submit(text); }, function () {});
  }

  function start() {
    if (!window.isSecureContext) {
      show("error", "The camera only works on a secure (HTTPS) connection. Open the HTTPS address of this site, or type the student ID below.");
      return;
    }
    if (typeof Html5Qrcode === "undefined") {
      show("error", "The scanner could not load. Reload the page, or type the student ID below.");
      return;
    }
    if (running || starting) return;
    starting = true;
    startButton.disabled = true;
    show("info", "Requesting camera access. If your browser asks, tap Allow.");
    scanner = scanner || new Html5Qrcode("reader", { verbose: false });
    var slow = setTimeout(function () {
      show("warn", "Still waiting for the camera. Check for a permission prompt, tap the lock icon in the address bar to allow the camera, and close other apps using it.");
    }, 8000);

    function finish() {
      clearTimeout(slow);
      starting = false;
      startButton.disabled = false;
    }

    begin("environment")
      .catch(function (error) {
        var name = (error && error.name) || "";
        if (name === "NotAllowedError" || name === "SecurityError") throw error;
        return begin("user");
      })
      .then(function () {
        finish();
        running = true;
        startButton.hidden = true;
        stopButton.hidden = false;
        show("info", "Camera is on. Hold a student QR code inside the square.");
      })
      .catch(function (error) {
        finish();
        show("error", cameraMessage(error));
      });
  }

  startButton.addEventListener("click", start);
  stopButton.addEventListener("click", function () {
    stop().then(function () { show("info", "Camera stopped."); });
  });
  manualForm.addEventListener("submit", function (event) {
    event.preventDefault();
    var value = manualInput.value;
    lastText = "";
    submit(value).then(function () { manualInput.value = ""; manualInput.focus(); });
  });
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) stop();
  });
})();
