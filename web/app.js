/* ============================================================
   Chess Cobot — FR5 Vision Console
   Single source of truth: /api/v1
   ============================================================ */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

/* ---------------------------------------------------------------- data */
const API = "/api/v1";
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
/* Chỉ dùng cho preview tĩnh (#play, #robot, …) khi mở file:// không có API. */
const SAMPLE_FEN = "r1bqkb1r/1ppp1ppp/p1p2n2/4p3/4P3/3P1N2/PPP2PPP/RNBQK2R w KQkq - 0 6";
const SAMPLE_MOVES = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6", "Bxc6", "dxc6", "d3"];
const SAMPLE_LAST = { from: "d2", to: "d3" };
const POLL_MS = 250;

const PIECE_FILE = {
  P: "white-pawn.png", N: "white-knight.png", B: "white-bishop.png",
  R: "white-rook.png", Q: "white-queen.png", K: "white-king.png",
  p: "black-pawn.png", n: "black-knight.png", b: "black-bishop.png",
  r: "black-rook.png", q: "black-queen.png", k: "black-king.png",
};
const PIECE_VI = {
  P: "tốt trắng", N: "mã trắng", B: "tượng trắng", R: "xe trắng", Q: "hậu trắng", K: "vua trắng",
  p: "tốt đen", n: "mã đen", b: "tượng đen", r: "xe đen", q: "hậu đen", k: "vua đen",
};
const DIFFICULTY = { hard: "Khó" };

/* --------------------------------------------------------------- state */
const DEFAULTS = {
  difficulty: "hard",
  gameDifficulty: "hard",
  theme: "dark",
  hints: false,
  bestMove: false,
  moveList: true,
  confirmResign: true,
  cameraId: "",
  cameraSource: "mjpeg",
  cameraView: "raw",
};

const STORAGE_KEY = "chesscobot.ui.v2";

function loadSettings() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULTS };
    return { ...DEFAULTS, ...JSON.parse(raw) };
  } catch {
    return { ...DEFAULTS };
  }
}

const settings = loadSettings();
const DEBUG = new URLSearchParams(location.search).get("debug") === "1";

const state = {
  screen: "home",
  drawerOpen: false,
  drawerTab: "settings",
  phase: "MENU",
  resumePhase: "HUMAN_TURN",
  fen: START_FEN,
  last: null,
  legal: [],
  uiLegal: [],
  uiLegalFen: "",
  selectedSq: null,
  moveBusy: false,
  optimisticMove: null,
  promoPending: null, // { from, to }
  moves: [],
  capturedHuman: [],
  capturedRobot: [],
  ply: 0,
  gameId: null,
  turn: null,
  pending: null,
  result: null,
  error: null,
  overlay: null,
  previousOverlay: null,
  estop: false,
  dryRun: false,
  savedSession: null,
  pipMode: "compact", // "compact" | "expanded"
  robotInfo: null,
  configInfo: null,
  recording: {
    available: true,
    active: false,
    output: "",
    busy: false,
    loaded: false,
  },
  scan: {
    mode: "new",
    rows: null,
    turn: "human",
    tool: "erase",
    busy: false,
    frames: 0,
    valid: false,
    statusText: "",
  },
  opState: "SẴN SÀNG",
  calibTimer: null,
  calibStep: 0,
  device: { camera: false, robot: false, engine: true },
  cameraState: "off",
  cameraInfo: null,
  cameraPaused: false,
  offline: false,
  resultSummary: "—",
  bestMove: null,
  bestMoveFen: "",
  bestMoveBusy: false,
};

const app = $("#app");
let confirmCallback = null;
let toastTimer = null;

/* ------------------------------------------------------------------ api */
class ApiError extends Error {
  constructor(problem, status) {
    super((problem && problem.title) || `HTTP ${status}`);
    this.problem = problem || {};
    this.status = status;
  }
}

async function apiRequest(method, path, body) {
  const options = { method, headers: { Accept: "application/json" } };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(API + path, options);
  } catch {
    throw new ApiError(
      {
        title: "KHÔNG KẾT NỐI ĐƯỢC SERVER",
        code: "NETWORK",
        hints: [
          "Chạy ChessRobot/chessrobotAI.py",
          "Mở http://127.0.0.1:8000/ thay vì file://",
        ],
      },
      0
    );
  }
  if (response.status === 204) return null;
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!response.ok) throw new ApiError(data, response.status);
  return data;
}

function extractErrorMsg(err, fallback = "Thao tác không hợp lệ") {
  if (!err) return fallback;
  const p = err.problem || {};
  return p.detail || p.title || (p.hints && p.hints[0]) || err.message || fallback;
}

function handleApiError(err) {
  const problem = (err && err.problem) || {};
  const hint = problem.detail || (problem.hints && problem.hints[0]) || "";
  if (err && err.status >= 500) {
    state.error = {
      title: problem.title || "LỖI HỆ THỐNG",
      hints: problem.hints || [],
      debug: problem.type || "",
    };
    state.phase = "ERROR";
    state.overlay = "error";
    render();
    return;
  }
  showToast([problem.title, hint].filter(Boolean).join(" · ") || "Thao tác không hợp lệ");
}

function screenForSnapshot(snap) {
  if (snap.phase === "GAME_OVER" || snap.phase === "ERROR") return "play";
  return snap.screen || "home";
}

let lastSnapshotSignature = "";
let pollBusy = false;
let statusTick = 0;

function applySnapshot(snap) {
  const prevFen = state.fen;
  state.gameId = snap.id;
  state.phase = snap.phase;
  if (snap.phase && snap.phase !== "PAUSED") {
    state.resumePhase = snap.phase;
  }
  state.screen = screenForSnapshot(snap);
  state.fen = snap.fen || START_FEN;
  state.last = snap.last_move || null;
  state.legal = snap.legal || [];
  state.moves = snap.moves || [];
  state.ply = state.moves.length;
  state.pending = snap.pending || null;
  state.result = snap.result || null;
  state.error = snap.error || null;
  state.estop = Boolean(snap.estop);
  state.turn = snap.turn || null;
  state.capturedHuman = (snap.captured && snap.captured.human) || [];
  state.capturedRobot = (snap.captured && snap.captured.robot) || [];
  state.savedSession = snap.saved_session || null;
  if (snap.last_result) state.resultSummary = snap.last_result;
  settings.gameDifficulty = snap.difficulty || "hard";

  // Clear optimistic UI move once backend reflects ROBOT_MOVING or new FEN
  if (
    state.optimisticMove &&
    (state.phase === "ROBOT_MOVING" || state.fen !== prevFen || state.phase !== "HUMAN_TURN")
  ) {
    state.optimisticMove = null;
  }

  if (state.overlay !== "scan" && state.overlay !== "promo") {
    if (snap.error) state.overlay = "error";
    else if (snap.phase === "PAUSED") state.overlay = "pause";
    else if (snap.phase === "GAME_OVER") state.overlay = "gameover";
    else if (["pause", "error", "gameover"].includes(state.overlay)) state.overlay = null;
  }

  ensureCalibrationAnimation();
}

function renderTopStatusPills() {
  const off = state.offline;
  const camDot = $("#pillCameraDot");
  const camText = $("#pillCameraText");
  const robDot = $("#pillRobotDot");
  const robText = $("#pillRobotText");
  const engDot = $("#pillEngineDot");
  const engText = $("#pillEngineText");

  if (camDot && camText) {
    if (off) {
      camDot.className = "dot bad";
      camText.textContent = "Offline";
    } else if (state.cameraPaused) {
      camDot.className = "dot";
      camText.textContent = "Tạm dừng";
    } else if (state.cameraState === "ok") {
      camDot.className = "dot ok";
      camText.textContent = settings.cameraView === "ai" ? "AI" : "Live";
    } else if (state.cameraState === "error") {
      camDot.className = "dot bad";
      camText.textContent = "Lỗi";
    } else if (state.cameraState === "starting") {
      camDot.className = "dot warn";
      camText.textContent = "Đang nối";
    } else {
      camDot.className = "dot";
      camText.textContent = "Tắt";
    }
  }

  if (robDot && robText) {
    if (off) {
      robDot.className = "dot bad";
      robText.textContent = "Offline";
    } else if (state.estop) {
      robDot.className = "dot bad";
      robText.textContent = "E-Stop";
    } else if (!state.device.robot) {
      robDot.className = "dot bad";
      robText.textContent = "Chưa nối";
    } else if (state.phase === "ROBOT_MOVING") {
      robDot.className = "dot warn";
      robText.textContent = "Đang đi";
    } else if (state.phase === "ROBOT_THINKING") {
      robDot.className = "dot warn";
      robText.textContent = "Đang tính";
    } else {
      robDot.className = "dot ok";
      robText.textContent = state.dryRun ? "Dry-run" : "Sẵn sàng";
    }
  }

  if (engDot && engText) {
    if (off) {
      engDot.className = "dot bad";
      engText.textContent = "Offline";
    } else if (state.device.engine) {
      engDot.className = "dot ok";
      engText.textContent = "OK";
    } else {
      engDot.className = "dot bad";
      engText.textContent = "Lỗi";
    }
  }
}

function renderDeviceCards() {
  const off = state.offline;
  const robotEl = $("#homeRobotText");
  const robotDot = $("#homeRobotDot");
  const engineEl = $("#homeEngineText");
  const engineDot = $("#homeEngineDot");

  if (robotEl) {
    robotEl.textContent = off
      ? "Chưa kết nối server"
      : state.device.robot
        ? (state.dryRun ? "FR5 · Dry-run" : "FR5 sẵn sàng")
        : "Chưa kết nối middleware";
  }
  if (robotDot) robotDot.className = "dot " + (off ? "bad" : state.device.robot ? "ok" : "bad");

  const thinkMs = state.configInfo && state.configInfo.think_time_ms;
  const thinkSec = thinkMs ? `${(thinkMs / 1000).toFixed(thinkMs % 1000 ? 1 : 0)} s` : "2 s";

  if (engineEl) {
    engineEl.textContent = off
      ? "Chưa kết nối server"
      : state.device.engine
        ? `Stockfish · ${thinkSec}`
        : "Stockfish lỗi";
  }
  if (engineDot) engineDot.className = "dot " + (off ? "bad" : state.device.engine ? "ok" : "bad");

  renderTopStatusPills();
  renderTelemetryViews();
}

function renderTelemetryViews() {
  const off = state.offline;
  const r = state.robotInfo || {};
  const c = state.configInfo || {};
  const mw = r.middleware || {};

  // Settings -> Device tab rows
  const devRobotText = $("#devRobotText");
  const devRobotDot = $("#devRobotDot");
  const devMwText = $("#devMwText");
  const devMwDot = $("#devMwDot");
  const devEngineText = $("#devEngineText");
  const devEngineDot = $("#devEngineDot");

  const robotConnected = !off && (r.connected !== undefined ? Boolean(r.connected) : Boolean(state.device.robot));
  const mwConnected = !off && (mw.connected !== undefined ? Boolean(mw.connected) : robotConnected);
  const ipStr = r.ip || "192.168.58.2";
  const speedStr = r.speed !== undefined ? `${r.speed}%` : "40%";
  const mwAddr = mw.address || "127.0.0.1:8080";
  const thinkMs = c.think_time_ms || 2000;
  const thinkStr = `${(thinkMs / 1000).toFixed(thinkMs % 1000 ? 1 : 0)} s`;

  if (devRobotText) {
    devRobotText.textContent = off
      ? "Offline"
      : `${ipStr} · speed ${speedStr}${r.dry_run ? " · dry-run" : ""}`;
  }
  if (devRobotDot) devRobotDot.className = "dot " + (robotConnected ? "ok" : "bad");

  if (devMwText) devMwText.textContent = off ? "Offline" : mwAddr;
  if (devMwDot) devMwDot.className = "dot " + (mwConnected ? "ok" : "bad");

  if (devEngineText) devEngineText.textContent = off ? "Offline" : `Stockfish · ${thinkStr} · Lv.20`;
  if (devEngineDot) devEngineDot.className = "dot " + (!off && state.device.engine ? "ok" : "bad");

  // Operator Console rows
  const camCfg = c.camera || {};
  const setTxt = (id, val) => { const el = $(id); if (el) el.textContent = val; };
  setTxt("#opCamIdx", camCfg.backend ? `${camCfg.backend} · #${state.cameraInfo?.selected ?? camCfg.index_windows ?? 0}` : "—");
  if (camCfg.native && camCfg.ai) {
    setTxt("#opCamRes", `${camCfg.native.width}×${camCfg.native.height} / ${camCfg.ai.width}×${camCfg.ai.height}`);
  } else {
    setTxt("#opCamRes", "—");
  }
  setTxt("#opCamFps", state.cameraInfo?.fps ? `${state.cameraInfo.fps} FPS` : camCfg.fps ? `${camCfg.fps} FPS (cfg)` : "—");
  setTxt("#opRobotMw", mwAddr);
  setTxt("#opRobotIp", ipStr);
  setTxt("#opRobotSpeed", speedStr);
  setTxt("#opRobotState", off ? "OFFLINE" : robotConnected ? (r.state || "SẴN SÀNG").toUpperCase() : "CHƯA KẾT NỐI");
  setTxt("#opEngTime", thinkStr);
  setTxt("#opEngDryRun", state.dryRun ? "BẬT" : "TẮT");
  setTxt("#opStreamW", camCfg.stream_width ? `${camCfg.stream_width} px` : "—");
  setTxt("#opFourcc", camCfg.fourcc || "—");
}

async function refreshTelemetry() {
  if (state.offline) return;
  try {
    const [robotRes, cfgRes] = await Promise.allSettled([
      apiRequest("GET", "/robot"),
      apiRequest("GET", "/config"),
    ]);
    if (robotRes.status === "fulfilled" && robotRes.value) {
      state.robotInfo = robotRes.value;
      if (typeof robotRes.value.dry_run === "boolean") {
        state.dryRun = robotRes.value.dry_run;
      }
    }
    if (cfgRes.status === "fulfilled" && cfgRes.value) {
      state.configInfo = cfgRes.value;
      if (typeof cfgRes.value.dry_run === "boolean") {
        state.dryRun = cfgRes.value.dry_run;
      }
    }
    renderDeviceCards();
    renderToggles();
  } catch {
    // ignore optional telemetry failures
  }
}

async function refreshRecordingStatus() {
  if (state.offline) {
    state.recording.available = false;
    state.recording.active = false;
    renderRecordingUI();
    return;
  }
  try {
    const res = await apiRequest("GET", "/recordings/current");
    state.recording.available = true;
    state.recording.loaded = true;
    state.recording.active = Boolean(res && res.recording);
    state.recording.output = (res && (res.video || res.output_dir || res.path)) || "";
  } catch (err) {
    const code = err && err.problem && err.problem.code;
    if (code === "RECORDER_UNAVAILABLE" || (err && err.status === 503)) {
      state.recording.available = false;
      state.recording.active = false;
      state.recording.loaded = true;
    }
  }
  renderRecordingUI();
}

function renderRecordingUI() {
  const dot = $("#recStatusDot");
  const text = $("#recStatusText");
  const pathEl = $("#recPathText");
  const btnStart = $("#btnRecStart");
  const btnStop = $("#btnRecStop");
  if (!dot || !text || !btnStart || !btnStop) return;

  if (state.offline) {
    dot.className = "dot bad";
    text.textContent = "Server offline";
    btnStart.disabled = true;
    btnStop.disabled = true;
    if (pathEl) pathEl.hidden = true;
    return;
  }

  if (!state.recording.available) {
    dot.className = "dot";
    text.textContent = "Chưa cấu hình ghi hình";
    btnStart.disabled = true;
    btnStop.disabled = true;
    if (pathEl) pathEl.hidden = true;
    return;
  }

  if (state.recording.active) {
    dot.className = "dot bad";
    text.textContent = "Đang ghi hình…";
  } else {
    dot.className = "dot ok";
    text.textContent = "Sẵn sàng ghi hình";
  }

  if (pathEl) {
    pathEl.hidden = !state.recording.output;
    pathEl.textContent = state.recording.output || "";
  }

  btnStart.disabled = state.recording.busy || state.recording.active;
  btnStop.disabled = state.recording.busy || !state.recording.active;
}

async function startRecording() {
  if (state.recording.busy || state.recording.active) return;
  state.recording.busy = true;
  renderRecordingUI();
  try {
    const res = await apiRequest("POST", "/recordings", {});
    state.recording.available = true;
    state.recording.active = Boolean(res && res.recording !== false);
    state.recording.output = (res && (res.output_dir || res.video)) || "";
    showToast("Đã bắt đầu ghi hình");
  } catch (err) {
    showToast(extractErrorMsg(err, "Không thể bắt đầu ghi hình"));
  } finally {
    state.recording.busy = false;
    renderRecordingUI();
  }
}

async function stopRecording() {
  if (state.recording.busy || !state.recording.active) return;
  state.recording.busy = true;
  renderRecordingUI();
  try {
    const res = await apiRequest("DELETE", "/recordings/current");
    state.recording.active = false;
    state.recording.output = (res && res.video) || state.recording.output;
    showToast("Đã dừng và lưu video ghi hình");
  } catch (err) {
    showToast(extractErrorMsg(err, "Không thể dừng ghi hình"));
  } finally {
    state.recording.busy = false;
    renderRecordingUI();
  }
}

async function refreshStatus() {
  try {
    const status = await apiRequest("GET", "/status");
    state.device = status.devices || state.device;
    state.cameraInfo = status.camera || null;
    renderDeviceCards();
    if (status.camera) {
      state.cameraPaused = status.camera.state === "paused";
      if (state.cameraPaused) {
        setCameraEmpty(true);
        setCameraState("", "Đã tạm dừng", "Camera đã tạm dừng");
      }
    }
    if (status.camera && status.camera.state === "live") {
      const rawLabel = status.camera.height ? `Gốc ${status.camera.height}p` : "Gốc";
      setCameraState(
        "ok",
        settings.cameraView === "ai" ? "AI 640×480" : rawLabel,
        cameraLabel(status.camera)
      );
      if (status.camera.fps > 0) {
        $$("[data-camera-fps]").forEach((el) => { el.textContent = `${status.camera.fps} FPS`; });
      }
    }
  } catch {
    /* /status is optional; the game poll already reports connectivity */
  }
}

async function pollState() {
  if (pollBusy) return;
  pollBusy = true;
  try {
    const query = settings.hints ? "?hints=1" : "";
    const snap = await apiRequest("GET", `/games/current${query}`);
    const wasOffline = state.offline;
    state.offline = false;
    applySnapshot(snap);
    if (++statusTick % 4 === 0 || wasOffline) {
      await refreshStatus();
      if (state.drawerOpen || state.overlay === "operator" || wasOffline) {
        refreshTelemetry();
      }
    }
    // Auto-reconnect MJPEG if server came back or stream dropped (max 1 attempt / 3s).
    if (
      settings.cameraSource === "mjpeg" &&
      !state.cameraPaused &&
      !camera.mjpegOk &&
      Date.now() - camera.mjpegAttempt > 3000
    ) {
      cameraStartMjpeg();
    }
    const signature = JSON.stringify([
      snap.phase,
      snap.fen,
      snap.moves,
      snap.pending,
      snap.result,
      snap.error,
      snap.estop,
      snap.last_result,
      snap.screen,
      snap.legal,
      snap.saved_session,
      snap.captured,
      snap.last_move,
      snap.turn,
      snap.difficulty,
      state.offline,
    ]);
    if (signature !== lastSnapshotSignature || wasOffline) {
      lastSnapshotSignature = signature;
      render();
    }
  } catch {
    const wasOffline = state.offline;
    state.offline = true;
    state.device = { camera: false, robot: false, engine: false };
    renderDeviceCards();
    if (!wasOffline) {
      setCameraState("bad", "Không kết nối được server", "Không kết nối được server");
      render();
    }
  } finally {
    pollBusy = false;
  }
}

function startPolling() {
  pollState();
  setInterval(pollState, POLL_MS);
}

/* ---------------------------------------------------------------- utils */
function applyTheme() {
  document.documentElement.dataset.theme = settings.theme === "light" ? "light" : "dark";
}

function saveSettings() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
  } catch { /* file:// */ }
}

function basePhase() {
  return state.phase === "PAUSED" ? state.resumePhase : state.phase;
}

function isRobotTurn() {
  return ["ROBOT_THINKING", "ROBOT_MOVING"].includes(basePhase());
}

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, 2800);
}

/* --------------------------------------------------------------- camera */
const camera = {
  stream: null,
  deviceId: settings.cameraId || "",
  devices: [],
  starting: false,
  switching: false,
  fpsTimer: null,
  mjpegOk: false,
  mjpegAttempt: 0,
  mjpegScreen: null,
  listTimer: null,
};

function cameraSupported() {
  return Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
}

function setCameraState(kind, text, name) {
  state.cameraState = kind === "ok" ? "ok" : kind === "bad" ? "error" : kind === "starting" ? "starting" : "off";
  const dotClass = kind === "ok" ? "dot ok" : kind === "bad" ? "dot bad" : kind === "starting" ? "dot warn" : "dot";
  $$("[data-camera-dot]").forEach((el) => { el.className = dotClass; });
  $$("[data-camera-state]").forEach((el) => { el.textContent = text; });
  if (name !== undefined) $$("[data-camera-name]").forEach((el) => { el.textContent = name; });
  if (kind !== "ok") $$("[data-camera-fps]").forEach((el) => { el.textContent = ""; });
  renderTopStatusPills();
}

function setCameraEmpty(show) {
  $$("[data-camera-empty]").forEach((el) => { el.hidden = !show; });
}

async function cameraRefreshDevices(force = false) {
  clearTimeout(camera.listTimer);
  camera.listTimer = null;
  if (settings.cameraSource === "mjpeg") {
    $$("[data-camera-select]").forEach((sel) => {
      if (!sel.options.length) sel.replaceChildren(new Option("Đang tìm camera…", ""));
    });
    try {
      const data = await apiRequest("GET", force ? "/cameras?refresh=1" : "/cameras");
      camera.devices = (data.cameras || []).map((cam) => ({
        id: cam.id,
        label: cam.name || `Camera ${cam.id}`,
        available: cam.available !== false,
        width: cam.width || 0,
        height: cam.height || 0,
        fps: cam.fps || 0,
        blank: Boolean(cam.blank),
      }));
      const selected = data.selected;
      const stillProbing = Boolean(data.probing);
      $$("[data-camera-select]").forEach((sel) => {
        sel.replaceChildren();
        if (!camera.devices.length) {
          sel.appendChild(new Option(stillProbing ? "Đang tìm camera…" : "Không tìm thấy camera", ""));
          sel.disabled = true;
          return;
        }
        camera.devices.forEach((cam) => {
          const size = cam.width && cam.height ? ` · ${cam.width}×${cam.height}` : "";
          const note = cam.blank ? " · không có hình" : "";
          const label = cam.available
            ? `${cam.label}${size}${note}`
            : `${cam.label}${size} (không dùng được)`;
          sel.appendChild(new Option(label, String(cam.id), false, cam.id === selected));
        });
        sel.disabled = false;
      });
      if (selected !== undefined) {
        state.cameraInfo = { ...(state.cameraInfo || {}), selected };
      }
      if (stillProbing) {
        camera.listTimer = setTimeout(() => cameraRefreshDevices(false), 1000);
      }
    } catch {
      $$("[data-camera-select]").forEach((sel) => {
        sel.replaceChildren(new Option("Không kết nối được server", ""));
        sel.disabled = true;
      });
    }
    return;
  }

  if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) {
    $$("[data-camera-select]").forEach((sel) => {
      sel.replaceChildren(new Option("Không hỗ trợ camera", ""));
      sel.disabled = true;
    });
    return;
  }

  try {
    const all = await navigator.mediaDevices.enumerateDevices();
    camera.devices = all.filter((d) => d.kind === "videoinput");
  } catch {
    camera.devices = [];
  }

  $$("[data-camera-select]").forEach((sel) => {
    const current = camera.deviceId || sel.value;
    sel.replaceChildren();

    if (!camera.devices.length) {
      sel.appendChild(new Option("Bấm BẬT CAMERA", ""));
      sel.disabled = false;
      return;
    }

    sel.disabled = false;
    camera.devices.forEach((d, i) => {
      sel.appendChild(new Option(d.label || `Camera ${i + 1}`, d.deviceId));
    });
    if (current) sel.value = current;
    if (!sel.value && camera.devices[0]) sel.value = camera.devices[0].deviceId;
  });
}

function stopCameraFps() {
  clearInterval(camera.fpsTimer);
  camera.fpsTimer = null;
}

function startCameraFps() {
  stopCameraFps();
  const video = document.querySelector("video.camera-video");
  if (!video) return;
  let lastTime = video.currentTime;
  let lastAt = performance.now();

  camera.fpsTimer = setInterval(() => {
    if (!camera.stream) return;
    const now = performance.now();
    const dt = (now - lastAt) / 1000;
    const frames = video.currentTime - lastTime;
    const fps = dt > 0 ? Math.round(frames / dt) : 0;
    if (fps > 0) $$("[data-camera-fps]").forEach((el) => { el.textContent = `${fps} FPS`; });
    lastTime = video.currentTime;
    lastAt = now;
  }, 1000);
}

function cameraStop(clearState = true) {
  stopCameraFps();
  if (camera.stream) {
    camera.stream.getTracks().forEach((track) => track.stop());
    camera.stream = null;
  }
  $$("video.camera-video").forEach((v) => {
    v.srcObject = null;
    v.hidden = false;
  });
  $$("img.camera-img").forEach((img) => {
    img.hidden = true;
    img.onload = null;
    img.onerror = null;
    img.removeAttribute("src");
  });
  camera.mjpegOk = false;
  camera.mjpegScreen = null;
  if (clearState) {
    setCameraEmpty(true);
    setCameraState("", "Chưa bật", "Chưa bật camera");
  }
}

function cameraStreamUrl() {
  const view = settings.cameraView === "ai" ? "ai" : "raw";
  return `${API}/cameras/current/stream?view=${view}&t=${Date.now()}`;
}

function cameraLabel(info) {
  const data = info || state.cameraInfo || {};
  const name = data.name || (data.selected !== undefined && data.selected !== null ? `Camera ${data.selected}` : "Camera");
  const size = data.width && data.height ? ` · ${data.width}×${data.height}` : "";
  return name + size;
}

function activeCameraImg() {
  return $(`#screen-${state.screen} img.camera-img`) || $("img.camera-img");
}

function cameraStartMjpeg() {
  if (state.cameraPaused) {
    cameraStop(false);
    setCameraEmpty(true);
    setCameraState("", "Đã tạm dừng", "Camera đã tạm dừng");
    return;
  }
  cameraStop(false);
  const url = cameraStreamUrl();
  const img = activeCameraImg();
  if (!img) return;
  camera.mjpegAttempt = Date.now();
  camera.mjpegOk = false;
  camera.mjpegScreen = state.screen;
  $$("video.camera-video").forEach((v) => { v.hidden = true; });
  setCameraEmpty(false);
  setCameraState("starting", "Đang kết nối…", cameraLabel());

  img.hidden = false;
  img.onload = () => {
    camera.mjpegOk = true;
    setCameraEmpty(false);
    const rawLabel = state.cameraInfo && state.cameraInfo.height ? `Gốc ${state.cameraInfo.height}p` : "Gốc";
    const viewLabel = settings.cameraView === "ai" ? "AI 640×480" : rawLabel;
    setCameraState("ok", viewLabel, cameraLabel());
    const fps = state.cameraInfo && state.cameraInfo.fps > 0 ? `${state.cameraInfo.fps} FPS` : "MJPEG";
    $$("[data-camera-fps]").forEach((el) => { el.textContent = fps; });
  };
  img.onerror = () => {
    // Allow automatic reconnect via pollState() even if a mid-session stream drops.
    const hadFrame = camera.mjpegOk || img.naturalWidth > 0;
    camera.mjpegOk = false;
    camera.mjpegAttempt = Date.now();
    if (hadFrame) {
      setCameraState("starting", "Đang nối lại luồng…", cameraLabel());
      return;
    }
    img.hidden = true;
    setCameraEmpty(true);
    setCameraState("bad", "Không kết nối được luồng hình", "Camera");
  };
  img.src = url;
}

async function cameraStartWebcam(deviceId = "") {
  if (!cameraSupported()) {
    setCameraState("bad", "Cần mở qua localhost/https", "Không hỗ trợ camera");
    setCameraEmpty(true);
    return;
  }
  if (camera.starting) return;
  camera.starting = true;
  setCameraState("starting", "Đang bật…", "Đang bật camera");

  try {
    cameraStop(false);
    const constraints = {
      audio: false,
      video: deviceId ? { deviceId: { exact: deviceId } } : true,
    };
    const stream = await navigator.mediaDevices.getUserMedia(constraints);
    camera.stream = stream;
    const track = stream.getVideoTracks()[0];
    camera.deviceId = (track && track.getSettings().deviceId) || deviceId || "";
    settings.cameraId = camera.deviceId;
    saveSettings();

    $$("img.camera-img").forEach((img) => { img.hidden = true; });
    $$("video.camera-video").forEach((v) => {
      v.hidden = false;
      v.srcObject = stream;
      const playing = v.play();
      if (playing && playing.catch) playing.catch(() => {});
    });

    setCameraEmpty(false);
    await cameraRefreshDevices();
    const label = (camera.devices.find((d) => d.deviceId === camera.deviceId) || {}).label || "Camera";
    setCameraState("ok", "Đang nhận hình", label);
    startCameraFps();
  } catch (err) {
    const message =
      err && err.name === "NotAllowedError" ? "Chưa cấp quyền camera"
      : err && err.name === "NotFoundError" ? "Không tìm thấy camera"
      : "Không bật được camera";
    setCameraState("bad", message, "Camera lỗi");
    setCameraEmpty(true);
  } finally {
    camera.starting = false;
  }
}

async function cameraStart(deviceId = "") {
  if (settings.cameraSource === "mjpeg") {
    if (state.cameraPaused) return cameraPower();
    cameraStartMjpeg();
    return;
  }
  return cameraStartWebcam(deviceId);
}

async function cameraPower() {
  if (settings.cameraSource !== "mjpeg") {
    if (camera.stream) cameraStop(true);
    else await cameraStart();
    render();
    return;
  }
  const action = state.cameraPaused ? "open" : "close";
  try {
    setCameraState(
      "starting",
      state.cameraPaused ? "Đang bật…" : "Đang tạm dừng…",
      cameraLabel()
    );
    const info = await apiRequest("POST", "/cameras/current/actions", { action });
    state.cameraPaused = Boolean(info && info.paused);
    state.cameraInfo = { ...(state.cameraInfo || {}), ...(info || {}) };
    if (state.cameraPaused) {
      cameraStop(false);
      setCameraEmpty(true);
      setCameraState("", "Đã tạm dừng", "Camera đã tạm dừng");
    } else {
      cameraStartMjpeg();
      await cameraRefreshDevices();
    }
    render();
  } catch (err) {
    handleApiError(err);
  }
}

async function cameraSelect(value) {
  if (settings.cameraSource === "mjpeg") {
    const id = Number(value);
    if (!Number.isFinite(id) || camera.switching) return;
    camera.switching = true;
    $$("[data-camera-select]").forEach((sel) => { sel.disabled = true; });
    try {
      setCameraState("starting", "Đang chuyển camera…", `Camera ${id}`);
      const info = await apiRequest("PUT", "/cameras/current", { id });
      state.cameraPaused = false;
      state.cameraInfo = {
        ...(state.cameraInfo || {}),
        ...((info && info.camera) || info || {}),
        selected: id,
      };
      $$("[data-camera-select]").forEach((sel) => { sel.value = String(id); });
      cameraStartMjpeg();
      render();
    } catch (err) {
      handleApiError(err);
      await cameraRefreshDevices();
    } finally {
      camera.switching = false;
      $$("[data-camera-select]").forEach((sel) => {
        sel.disabled = state.screen === "play" || camera.devices.length === 0;
      });
    }
    return;
  }
  await cameraStart(value);
}

function cameraSetView(view) {
  settings.cameraView = view === "ai" ? "ai" : "raw";
  saveSettings();
  if (settings.cameraSource === "mjpeg") cameraStartMjpeg();
  render();
}

async function cameraBoot() {
  if (settings.cameraSource === "mjpeg") {
    const statusTask = refreshStatus();
    const devicesTask = cameraRefreshDevices();
    const teleTask = refreshTelemetry();
    await statusTask;
    cameraStartMjpeg();
    await Promise.allSettled([devicesTask, teleTask]);
    return;
  }
  await cameraRefreshDevices();
  const auto = new URLSearchParams(location.search).get("camera") === "1";
  if (auto) {
    await cameraStart(settings.cameraId || "");
    return;
  }
  if (!settings.cameraId || !cameraSupported()) return;
  try {
    if (!navigator.permissions || !navigator.permissions.query) return;
    const status = await navigator.permissions.query({ name: "camera" });
    if (status.state === "granted") await cameraStart(settings.cameraId);
  } catch { /* browser does not support camera permission query */ }
}

/* --------------------------------------------------------------- render */
function render() {
  applyTheme();
  app.dataset.screen = state.screen;

  const playing = state.screen === "play";
  $("#btnPause").hidden = !playing;
  $("#btnEstop").hidden = !playing;
  const estopSep = $("#estopSep");
  if (estopSep) estopSep.hidden = !playing;
  $("#btnResign").hidden = !playing;

  const moving = state.phase === "ROBOT_MOVING";
  $("#btnPause").disabled = moving;
  $("#btnResign").disabled = moving;

  const offlineBanner = $("#homeOfflineBanner");
  if (offlineBanner) offlineBanner.hidden = !state.offline;

  // Honest match context without hardcoded "Ván 1"
  const moveNum = Math.floor(state.ply / 2) + 1;
  if (state.offline) {
    $("#matchContext").textContent = "Mất kết nối";
  } else if (state.screen === "calibrating") {
    $("#matchContext").textContent = "Đang hiệu chuẩn";
  } else if (playing) {
    const turnTag = state.phase === "PAUSED"
      ? (state.estop ? "Dừng khẩn" : "Tạm dừng")
      : isRobotTurn()
        ? "Lượt FR5"
        : "Lượt bạn";
    $("#matchContext").textContent = `Nước ${moveNum} · ${turnTag}`;
  } else {
    $("#matchContext").textContent = "Sẵn sàng";
  }

  $$(".screen").forEach((el) => el.classList.remove("active"));
  const target = $("#screen-" + state.screen);
  if (target) target.classList.add("active");

  if (
    settings.cameraSource === "mjpeg" &&
    !state.cameraPaused &&
    camera.mjpegScreen !== null &&
    camera.mjpegScreen !== state.screen
  ) {
    cameraStartMjpeg();
  }

  if (camera.stream) {
    $$("video.camera-video").forEach((v) => {
      if (v.paused) {
        const p = v.play();
        if (p && p.catch) p.catch(() => {});
      }
    });
  }

  renderTopStatusPills();
  renderDeviceCards();
  renderDrawer();
  renderSettings();
  renderToggles();
  renderRecordingUI();
  $("#lastResult").textContent = state.resultSummary;

  const viewBtn = $("#btnCameraView");
  if (viewBtn) {
    viewBtn.textContent = settings.cameraView === "ai" ? "Xem gốc" : "Xem AI";
    viewBtn.setAttribute("aria-pressed", String(settings.cameraView === "ai"));
  }
  const powerBtn = $("#btnCameraPower");
  if (powerBtn) {
    // Avoid duplicating "Bật" chip next to "BẬT CAMERA" CTA when camera is paused/off.
    const camOffOrPaused = state.cameraPaused || state.cameraState === "off" || state.cameraState === "error";
    powerBtn.hidden = camOffOrPaused;
    powerBtn.textContent = "Tạm dừng";
    powerBtn.disabled = playing;
    powerBtn.title = playing ? "Không thể tắt camera khi đang chơi" : "Tạm dừng camera";
  }
  $$("[data-camera-select]").forEach((sel) => {
    sel.disabled = playing || camera.switching || camera.devices.length === 0;
  });

  if (playing) {
    refreshBestMove();
    renderBoard();
    renderPanel();
  }
  renderOverlays();
}

function renderDrawer() {
  const open = state.drawerOpen;
  $("#settingsDrawer").classList.toggle("open", open);
  $("#drawerScrim").classList.toggle("open", open);
  $("#settingsDrawer").setAttribute("aria-hidden", String(!open));

  $$("[data-drawer]").forEach((btn) => {
    const active = btn.dataset.drawer === state.drawerTab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  $$("[data-drawer-pane]").forEach((pane) => {
    pane.classList.toggle("active", pane.dataset.drawerPane === state.drawerTab);
  });
}

function renderSettings() {
  $$("[data-setting]").forEach((group) => {
    const key = group.dataset.setting;
    const value = settings[key];
    $$("button", group).forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.value === value);
    });
  });
}

function renderToggles() {
  $$("[data-toggle]").forEach((btn) => {
    const key = btn.dataset.toggle;
    const on = key === "dryRun" ? state.dryRun : Boolean(settings[key]);
    btn.setAttribute("aria-checked", String(on));
  });
}

function sqCenter(sqName) {
  const file = "abcdefgh".indexOf(sqName[0]);
  const r = 8 - Number(sqName[1]);
  if (file < 0 || r < 0 || r > 7) return null;
  return { x: file * 100 + 50, y: r * 100 + 50 };
}

function renderTrajectoryArrow(fromSq, toSq) {
  const svg = $("#boardArrowLayer");
  if (!svg) return;
  svg.replaceChildren();
  if (!fromSq || !toSq) return;
  const a = sqCenter(fromSq);
  const b = sqCenter(toSq);
  if (!a || !b) return;

  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len = Math.hypot(dx, dy);
  if (len < 1) return;

  const ux = dx / len;
  const uy = dy / len;
  const startX = a.x + ux * 24;
  const startY = a.y + uy * 24;
  const endX = b.x - ux * 30;
  const endY = b.y - uy * 30;

  const ns = "http://www.w3.org/2000/svg";
  const defs = document.createElementNS(ns, "defs");
  const marker = document.createElementNS(ns, "marker");
  marker.setAttribute("id", "cobotArrowHead");
  marker.setAttribute("markerWidth", "6");
  marker.setAttribute("markerHeight", "6");
  marker.setAttribute("refX", "3.5");
  marker.setAttribute("refY", "3");
  marker.setAttribute("orient", "auto");

  const poly = document.createElementNS(ns, "polygon");
  poly.setAttribute("points", "0 0, 6 3, 0 6");
  poly.setAttribute("fill", "#F97316");
  marker.appendChild(poly);
  defs.appendChild(marker);
  svg.appendChild(defs);

  const line = document.createElementNS(ns, "line");
  line.setAttribute("x1", String(startX));
  line.setAttribute("y1", String(startY));
  line.setAttribute("x2", String(endX));
  line.setAttribute("y2", String(endY));
  line.setAttribute("stroke", "#F97316");
  line.setAttribute("stroke-width", "12");
  line.setAttribute("stroke-linecap", "round");
  line.setAttribute("stroke-opacity", "0.88");
  line.setAttribute("marker-end", "url(#cobotArrowHead)");
  svg.appendChild(line);
}

function renderBoardInto(el, fen, options = {}) {
  const rows = fen.split(" ")[0].split("/").map((row) => {
    const cells = [];
    for (const ch of row) {
      if (/\d/.test(ch)) for (let i = 0; i < Number(ch); i++) cells.push(null);
      else cells.push(ch);
    }
    return cells;
  });

  const files = "abcdefgh";
  const canMoveUi = Boolean(
    !options.mini &&
    !options.scan &&
    options.phase &&
    ["READY", "HUMAN_TURN"].includes(options.phase) &&
    !options.activeTrajectory
  );
  const legalList = (options.legal && options.legal.length)
    ? options.legal
    : (options.uiLegal || []);
  const legalByFrom = new Map();
  if (canMoveUi) {
    for (const m of legalList) {
      const f = m.slice(0, 2);
      const t = m.slice(2, 4);
      if (!legalByFrom.has(f)) legalByFrom.set(f, new Set());
      legalByFrom.get(f).add(t);
    }
  }
  const selectedSq = canMoveUi && options.selectedSq && legalByFrom.has(options.selectedSq)
    ? options.selectedSq
    : null;
  const legalTo = selectedSq ? legalByFrom.get(selectedSq) : new Set();

  // Check if selected piece is White King on e1 to annotate castling targets
  let selectedIsWhiteKingOnE1 = false;
  if (selectedSq === "e1" && rows[7] && rows[7][4] === "K") {
    selectedIsWhiteKingOnE1 = true;
  }

  // Last-move highlight squares (including rook squares for castling)
  const lastSquares = new Set();
  if (options.last && options.last.from && options.last.to) {
    lastSquares.add(options.last.from);
    lastSquares.add(options.last.to);
    const key = options.last.from + options.last.to;
    const CASTLE_EXTRA = {
      e1g1: ["h1", "f1", "K"],
      e1c1: ["a1", "d1", "K"],
      e8g8: ["h8", "f8", "k"],
      e8c8: ["a8", "d8", "k"],
    };
    if (CASTLE_EXTRA[key]) {
      const [rFrom, rTo, kingSym] = CASTLE_EXTRA[key];
      const toFile = files.indexOf(options.last.to[0]);
      const toRank = 8 - Number(options.last.to[1]);
      if (rows[toRank] && rows[toRank][toFile] === kingSym) {
        lastSquares.add(rFrom);
        lastSquares.add(rTo);
      }
    }
  }

  const traj = options.activeTrajectory || null;

  el.replaceChildren();

  for (let r = 0; r < 8; r++) {
    for (let file = 0; file < 8; file++) {
      const ch = rows[r][file];
      const rank = 8 - r;
      const sqName = files[file] + rank;
      const light = (r + file) % 2 === 0;

      const sq = document.createElement("div");
      sq.className = "sq " + (light ? "light" : "dark");

      if (!options.mini) {
        sq.dataset.sq = sqName;
        sq.setAttribute("role", "gridcell");
        sq.setAttribute("aria-label", `${sqName}, ${ch ? PIECE_VI[ch] : "trống"}`);
      }

      if (lastSquares.has(sqName)) {
        sq.classList.add("last");
      }
      if (traj && traj.from === sqName) {
        sq.classList.add("robot-from");
      }
      if (traj && traj.to === sqName) {
        sq.classList.add("robot-to");
      }
      if (options.bestMove && options.bestMove.from === sqName) {
        sq.classList.add("best-from");
      }
      if (options.bestMove && options.bestMove.to === sqName) {
        sq.classList.add("best-to");
      }
      if (canMoveUi && ((ch && ch === ch.toUpperCase()) || legalByFrom.has(sqName))) {
        sq.classList.add("selectable");
      }
      if (selectedSq === sqName) {
        sq.classList.add("selected");
      }
      if (legalTo.has(sqName)) {
        const isCastleBlocked = selectedIsWhiteKingOnE1 && (sqName === "g1" || sqName === "c1");
        if (isCastleBlocked) {
          sq.classList.add("castle-blocked");
          sq.title = "Nhập thành cần đi trực tiếp bằng tay trên bàn cờ";
        } else {
          sq.classList.add(ch ? "legal-capture" : "legal");
          sq.classList.add("move-target");
        }
      }

      if (ch) {
        const img = document.createElement("img");
        img.className = "piece-img";
        img.src = "assets/pieces/" + PIECE_FILE[ch];
        img.alt = options.mini ? "" : PIECE_VI[ch];
        img.draggable = false;
        sq.appendChild(img);
      }

      el.appendChild(sq);
    }
  }
}

async function refreshBestMove() {
  const whiteTurn = state.screen === "play" && ["READY", "HUMAN_TURN"].includes(basePhase());
  if (!settings.bestMove || !whiteTurn || state.offline) {
    state.bestMove = null;
    state.bestMoveFen = "";
    return;
  }
  const fenNow = state.fen || START_FEN;
  if (state.bestMoveFen === fenNow || state.bestMoveBusy) return;
  state.bestMoveBusy = true;
  state.bestMove = null;
  try {
    const res = await apiRequest("GET", "/games/current/best-move");
    if (state.fen === fenNow || (!state.fen && fenNow === START_FEN)) {
      state.bestMoveFen = fenNow;
      state.bestMove = res && res.from && res.to ? res : null;
      if (state.screen === "play") {
        renderBoard();
        renderPanel();
      }
    }
  } catch {
    state.bestMove = null;
  } finally {
    state.bestMoveBusy = false;
  }
}

async function ensureUiLegalMoves() {
  const fenNow = state.fen || START_FEN;
  if (state.legal && state.legal.length) return state.legal;
  if (state.uiLegalFen === fenNow && state.uiLegal.length) return state.uiLegal;
  if (state.offline) return [];
  try {
    const res = await apiRequest("GET", "/games/current/legal-moves");
    if (res && Array.isArray(res.moves)) {
      state.uiLegal = res.moves;
      state.uiLegalFen = fenNow;
      return state.uiLegal;
    }
  } catch {
    // ignore
  }
  return [];
}

async function submitUiWhiteMove(fromSq, toSq, promotion = null) {
  if (state.moveBusy) return;
  state.moveBusy = true;
  state.selectedSq = null;
  // Immediate optimistic visual feedback (eliminates 250ms dead gap)
  state.optimisticMove = { from: fromSq, to: toSq, promotion };
  renderBoard();
  renderPanel();
  try {
    const body = { from: fromSq, to: toSq };
    if (promotion) body.promotion = promotion;
    await apiRequest("POST", "/games/current/move", body);
    state.uiLegal = [];
    state.uiLegalFen = "";
    lastSnapshotSignature = "";
    await pollState();
  } catch (err) {
    state.optimisticMove = null;
    showToast(extractErrorMsg(err, "Không thể đi nước này"));
    renderBoard();
    renderPanel();
  } finally {
    state.moveBusy = false;
  }
}

function getActiveTrajectory() {
  if (state.phase === "ROBOT_MOVING" && state.pending && state.pending.from && state.pending.to) {
    return { from: state.pending.from, to: state.pending.to };
  }
  if (state.optimisticMove) {
    return { from: state.optimisticMove.from, to: state.optimisticMove.to };
  }
  return null;
}

function renderBoard() {
  const canMove = ["READY", "HUMAN_TURN"].includes(basePhase());
  const showBest = settings.bestMove && canMove && !state.optimisticMove;
  if (!canMove) {
    state.selectedSq = null;
  }
  if (state.uiLegalFen && state.uiLegalFen !== (state.fen || START_FEN)) {
    state.uiLegal = [];
    state.uiLegalFen = "";
    state.selectedSq = null;
  }
  const traj = getActiveTrajectory();
  renderBoardInto($("#board"), state.fen || START_FEN, {
    last: state.last,
    legal: state.legal,
    uiLegal: state.uiLegal,
    phase: basePhase(),
    selectedSq: state.selectedSq,
    bestMove: showBest ? state.bestMove : null,
    activeTrajectory: traj,
  });
  renderTrajectoryArrow(traj && traj.from, traj && traj.to);
  $("#boardWrap").dataset.turn = (isRobotTurn() || Boolean(state.optimisticMove)) ? "robot" : "human";
}

function pieceAtFen(fen, sqName) {
  const rows = fenToGrid(fen);
  const file = "abcdefgh".indexOf(sqName[0]);
  const r = 8 - Number(sqName[1]);
  if (file < 0 || r < 0 || r > 7) return null;
  return rows[r][file];
}

$("#board").addEventListener("click", async (e) => {
  if (!["READY", "HUMAN_TURN"].includes(basePhase()) || state.moveBusy || state.optimisticMove) return;
  const sqEl = e.target.closest(".sq[data-sq]");
  if (!sqEl) return;
  const sqName = sqEl.dataset.sq;

  // Tapping an annotated castling-blocked square
  if (state.selectedSq && sqEl.classList.contains("castle-blocked")) {
    showToast("Nhập thành cần đi trực tiếp bằng tay trên bàn cờ");
    return;
  }

  // Clicking a highlighted destination square executes the White move via FR5
  if (state.selectedSq && sqEl.classList.contains("move-target")) {
    const fromSq = state.selectedSq;
    const movingPiece = pieceAtFen(state.fen || START_FEN, fromSq);
    // White pawn reaching rank 8 -> open Promotion Picker modal
    if (movingPiece === "P" && sqName[1] === "8") {
      state.promoPending = { from: fromSq, to: sqName };
      state.overlay = "promo";
      renderOverlays();
      return;
    }
    await submitUiWhiteMove(fromSq, sqName);
    return;
  }

  // Clicking the already selected square deselects it
  if (state.selectedSq === sqName) {
    state.selectedSq = null;
    renderBoard();
    return;
  }

  // Clicking a White piece selects it and loads its legal moves
  if (sqEl.classList.contains("selectable")) {
    const moves = await ensureUiLegalMoves();
    const hasMove = moves.some((m) => m.slice(0, 2) === sqName);
    state.selectedSq = hasMove ? sqName : null;
    renderBoard();
    return;
  }

  if (state.selectedSq) {
    state.selectedSq = null;
    renderBoard();
  }
});

function renderCaptured(el, list) {
  el.replaceChildren();
  if (!list.length) {
    el.classList.remove("has-pieces");
    el.textContent = "—";
    return;
  }
  el.classList.add("has-pieces");
  for (const ch of list) {
    const img = document.createElement("img");
    img.className = "cap-img";
    img.src = "assets/pieces/" + PIECE_FILE[ch];
    img.alt = PIECE_VI[ch];
    img.draggable = false;
    el.appendChild(img);
  }
}

function renderPanel() {
  const banner = $("#turnBanner");
  const label = $("#turnLabel");
  const badge = $("#turnStateBadge");
  const sub = $("#turnSub");
  const playersRow = $("#playersRow");
  const pendingBlock = $("#pendingBlock");

  const paused = state.phase === "PAUSED";
  const moving = state.phase === "ROBOT_MOVING" || Boolean(state.optimisticMove);
  const thinking = !paused && !moving && basePhase() === "ROBOT_THINKING";
  const robotTurn = isRobotTurn() || Boolean(state.optimisticMove);

  if (banner) {
    banner.dataset.turn = robotTurn ? "robot" : "human";
    if (paused) {
      banner.dataset.state = "paused";
      label.textContent = state.estop ? "ĐÃ DỪNG KHẨN CẤP" : "ĐANG TẠM DỪNG";
      badge.textContent = state.estop ? "E-STOP" : "PAUSED";
      sub.textContent = state.estop
        ? "Tay máy đã khóa an toàn · kiểm tra bàn cờ trước khi tiếp tục"
        : "Trận đấu đang tạm dừng · nhấn Tiếp tục để chơi tiếp";
    } else if (moving) {
      banner.dataset.state = "moving";
      const isWhiteMove = Boolean(state.optimisticMove) ||
        (state.pending && typeof state.pending.from_piece === "string" && state.pending.from_piece.startsWith("white_"));
      label.textContent = isWhiteMove ? "FR5 ĐANG ĐI HỘ (TRẮNG)" : "FR5 ĐANG DI CHUYỂN";
      badge.textContent = "AN TOÀN";
      sub.textContent = "KHÔNG CHẠM BÀN CỜ khi tay máy đang thao tác";
    } else if (thinking) {
      banner.dataset.state = "thinking";
      label.textContent = "FR5 ĐANG TÍNH TOÁN";
      badge.textContent = "STOCKFISH";
      sub.textContent = "Động cơ đang phân tích nước đáp trả tốt nhất…";
    } else {
      banner.dataset.state = "human";
      label.textContent = "LƯỢT CỦA BẠN";
      badge.textContent = "TRẮNG";
      sub.textContent = "Đi trên bàn cờ thật hoặc bấm quân Trắng để FR5 đi hộ";
    }
  }

  const pending = state.phase === "ROBOT_MOVING" ? state.pending : null;
  const showPending = Boolean(pending || state.optimisticMove);
  if (playersRow) playersRow.hidden = showPending;
  if (pendingBlock) pendingBlock.hidden = !showPending;
  if (showPending) {
    const active = pending || state.optimisticMove;
    const pct = pending
      ? Math.round(Math.max(0, Math.min(1, Number(pending.progress) || 0)) * 100)
      : 18;
    const pLabel = $(".pending-label", pendingBlock);
    if (pLabel) pLabel.textContent = "KHÔNG CHẠM BÀN CỜ";
    $("#pendingMove").textContent = `${active.from} → ${active.to}`;
    $("#pendingBar").style.width = `${pct}%`;
  }

  // Camera PiP state
  const pipEl = $("#panelCamera");
  const pipBtn = $("#btnPipToggle");
  if (pipEl && pipBtn) {
    pipEl.dataset.pip = state.pipMode;
    const expanded = state.pipMode === "expanded";
    pipBtn.textContent = expanded ? "Thu gọn" : "Phóng to";
    pipBtn.setAttribute("aria-expanded", String(expanded));
  }

  const bestBlock = $("#bestMoveBlock");
  const showBest = settings.bestMove && ["READY", "HUMAN_TURN"].includes(basePhase()) && !state.optimisticMove;
  if (bestBlock) {
    bestBlock.hidden = !showBest;
    if (showBest) {
      const bm = state.bestMove;
      $("#bestMoveVal").textContent = bm
        ? `${bm.from} → ${bm.to}${bm.san ? ` (${bm.san})` : ""}`
        : "Đang tính…";
    }
  }

  // Move list (safe DOM creation, no innerHTML)
  const history = state.moves;
  const list = $("#moveList");
  const countEl = $("#moveCount");
  if (countEl) countEl.textContent = `${history.length} nước`;
  list.replaceChildren();
  if (!history.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "Chưa có nước đi";
    list.appendChild(p);
  } else {
    for (let i = 0; i < history.length; i += 2) {
      const row = document.createElement("div");
      row.className = "move-row";
      const no = document.createElement("span");
      no.className = "no";
      no.textContent = `${i / 2 + 1}.`;
      const w = document.createElement("span");
      w.textContent = history[i] || "";
      if (i === history.length - 1) w.className = "mv-latest";
      const b = document.createElement("span");
      b.textContent = history[i + 1] || "";
      if (i + 1 === history.length - 1) b.className = "mv-latest";
      row.append(no, w, b);
      list.appendChild(row);
    }
  }
  list.scrollTop = list.scrollHeight;
  $("#moveListSection").hidden = !settings.moveList;

  renderCaptured($("#capturedHuman"), state.capturedHuman);
  renderCaptured($("#capturedRobot"), state.capturedRobot);
}

function renderOverlays() {
  $("#overlayPause").hidden = state.overlay !== "pause";
  $("#overlayGameOver").hidden = state.overlay !== "gameover";
  $("#overlayError").hidden = state.overlay !== "error";
  $("#overlayConfirm").hidden = state.overlay !== "confirm";
  $("#overlayOperator").hidden = state.overlay !== "operator";
  const promoOverlay = $("#overlayPromo");
  if (promoOverlay) promoOverlay.hidden = state.overlay !== "promo";
  const scanOverlay = $("#overlayScan");
  if (scanOverlay) scanOverlay.hidden = state.overlay !== "scan";
  $("#pauseNote").hidden = !state.estop;

  const resumeBtn = $("#btnResumeSaved");
  if (resumeBtn) {
    const saved = state.savedSession;
    resumeBtn.hidden = !saved;
    if (saved) {
      const lbl = $("#btnResumeSavedText");
      if (lbl) {
        const mvCount = Number(saved.moves || 0);
        lbl.textContent = mvCount > 0 ? `TIẾP TỤC (${mvCount} nước)` : "TIẾP TỤC VÁN TRƯỚC";
      }
    }
  }

  if (state.overlay === "scan") {
    renderScanModal();
  }

  if (state.result) {
    $("#resultTitle").textContent =
      state.result.winner === "human" ? "BẠN THẮNG"
      : state.result.winner === "robot" ? "FR5 THẮNG" : "HÒA";
    $("#resultReason").textContent = `${state.result.reason} · ${state.result.moves} nước`;
  }

  if (state.error) {
    $("#errTitle").textContent = state.error.title;
    const hintsUl = $("#errHints");
    hintsUl.replaceChildren();
    (state.error.hints || []).forEach((h) => {
      const li = document.createElement("li");
      li.textContent = h;
      hintsUl.appendChild(li);
    });
    $("#errDebug").hidden = !DEBUG;
    $("#errDebug").textContent = state.error.debug || "";
  }

  $("#opState").textContent = state.dryRun ? "DRY-RUN" : state.opState;
}

/* -------------------------------------------------------------- actions */
function openDrawer(tab = "settings") {
  state.drawerTab = tab;
  state.drawerOpen = true;
  if (tab === "device") {
    refreshTelemetry();
    refreshRecordingStatus();
  }
  render();
}

function closeDrawer() {
  state.drawerOpen = false;
  render();
}

function resetGame() {
  state.pending = null;
  state.optimisticMove = null;
  state.promoPending = null;
  state.result = null;
  state.error = null;
  state.estop = false;
}

function ensureCalibrationAnimation() {
  if (state.phase !== "CALIBRATING") {
    clearInterval(state.calibTimer);
    state.calibTimer = null;
    return;
  }
  if (state.calibTimer) return;
  state.calibTimer = setInterval(() => {
    state.calibStep = (state.calibStep + 1) % 5;
    updateCalibDots();
  }, 600);
}

function updateCalibDots() {
  $$("#cornerDots span").forEach((dot, i) => {
    dot.classList.toggle("on", i < state.calibStep);
  });
}

async function startGame() {
  resetGame();
  state.overlay = null;
  state.drawerOpen = false;
  try {
    await apiRequest("POST", "/games");
    lastSnapshotSignature = "";
    await pollState();
  } catch (err) {
    handleApiError(err);
  }
}

async function sendAction(action) {
  try {
    await apiRequest("POST", "/games/current/actions", { action });
    lastSnapshotSignature = "";
    await pollState();
    return true;
  } catch (err) {
    handleApiError(err);
    return false;
  }
}

async function goHome() {
  clearInterval(state.calibTimer);
  state.calibTimer = null;
  resetGame();
  await sendAction("home");
}

async function cancelCalibration() {
  await goHome();
}

function pauseGame() {
  if (state.phase === "ROBOT_MOVING") return;
  sendAction("pause");
}

function resumeGame() {
  if (state.phase !== "PAUSED") return;
  sendAction("resume");
}

async function estop() {
  if (state.screen !== "play") return;
  try {
    await apiRequest("POST", "/robot/estop");
    lastSnapshotSignature = "";
    await pollState();
  } catch (err) {
    handleApiError(err);
  }
}

function resign() {
  if (state.phase === "ROBOT_MOVING") return;
  const doResign = () => sendAction("resign");
  if (settings.confirmResign) {
    askConfirm({
      title: "Đầu hàng ván này?",
      body: "Ván sẽ kết thúc và tính là bạn thua.",
      yesLabel: "ĐẦU HÀNG",
      onYes: doResign,
    });
  } else {
    doResign();
  }
}

function rematch() {
  state.overlay = null;
  sendAction("rematch");
}

function goHomeWithConfirm() {
  const inLiveGame =
    state.screen === "play" &&
    state.moves.length > 0 &&
    !["GAME_OVER", "ERROR"].includes(state.phase);
  if (inLiveGame) {
    askConfirm({
      title: "Rời ván đang chơi?",
      body: "Ván hiện tại sẽ kết thúc.",
      yesLabel: "RỜI VÁN",
      onYes: goHome,
    });
  } else {
    goHome();
  }
}

function quitApp() {
  askConfirm({
    title: "Thoát ứng dụng?",
    body: "Robot sẽ ngừng nhận lệnh.",
    yesLabel: "THOÁT",
    onYes: async () => {
      await sendAction("quit");
      showToast("Đã gửi lệnh thoát. Có thể đóng cửa sổ trình duyệt.");
    },
  });
}

function askConfirm({ title, body, yesLabel, onYes }) {
  state.previousOverlay = state.overlay;
  state.overlay = "confirm";
  $("#confirmTitle").textContent = title;
  $("#confirmBody").textContent = body;
  $("#confirmYes").textContent = yesLabel || "ĐỒNG Ý";
  confirmCallback = onYes;
  render();
}

function closeConfirm() {
  state.overlay = state.previousOverlay;
  state.previousOverlay = null;
  confirmCallback = null;
  render();
}

function setSetting(key, value) {
  if (key === "difficulty") {
    settings.difficulty = value;
    settings.gameDifficulty = value;
  } else {
    settings[key] = value;
  }
  saveSettings();
  if (key === "theme") applyTheme();
  if (key === "cameraSource") {
    cameraRefreshDevices().then(() => cameraStart());
  }
  render();
}

function toggleSetting(key) {
  settings[key] = !settings[key];
  saveSettings();
  if (key === "bestMove") {
    state.bestMove = null;
    state.bestMoveFen = "";
    refreshBestMove();
  }
  render();
}

async function toggleDryRun() {
  const nextVal = !state.dryRun;
  try {
    const res = await apiRequest("PATCH", "/config", { dry_run: nextVal });
    state.dryRun = Boolean(res && res.dry_run !== undefined ? res.dry_run : nextVal);
    if (res) state.configInfo = res;
    state.opState = state.dryRun ? "DRY-RUN" : "SẴN SÀNG";
    showToast(state.dryRun ? "Đã bật chế độ Dry-run" : "Đã tắt chế độ Dry-run");
  } catch (err) {
    showToast(extractErrorMsg(err, "Không thể đổi chế độ Dry-run"));
  }
  render();
}

function openOperator() {
  state.drawerOpen = false;
  state.overlay = "operator";
  refreshTelemetry();
  render();
}

function closeOverlay() {
  state.overlay = null;
  state.promoPending = null;
  render();
}

async function retryError() {
  state.error = null;
  state.overlay = null;
  const ok = await sendAction("retry");
  if (!ok) {
    await goHome();
    await startGame();
  }
}

async function checkConnection() {
  const btns = [$("#btnCheck"), $("#btnCheckConn"), $("#btnReconnect")].filter(Boolean);
  btns.forEach((btn) => { btn.disabled = true; });
  try {
    await Promise.all([apiRequest("GET", "/health"), refreshStatus(), refreshTelemetry()]);
    state.offline = false;
    state.opState = state.device.robot ? "SẴN SÀNG" : "ROBOT CHƯA KẾT NỐI";
    if (settings.cameraSource === "mjpeg" && !state.cameraPaused && !camera.mjpegOk) {
      cameraStartMjpeg();
    }
    showToast("API phản hồi bình thường");
  } catch (err) {
    state.offline = true;
    state.opState = "MẤT KẾT NỐI";
    handleApiError(err);
  } finally {
    btns.forEach((btn) => { btn.disabled = false; });
    render();
  }
}

/* -------------------------------------------------------------- wiring */
$("#btnStart").addEventListener("click", () => startGame());
$("#btnSettings").addEventListener("click", () => openDrawer("settings"));
$("#btnCloseDrawer").addEventListener("click", closeDrawer);
$("#drawerScrim").addEventListener("click", closeDrawer);
$("#btnCalibCancel").addEventListener("click", cancelCalibration);
$("#btnPause").addEventListener("click", pauseGame);
$("#btnEstop").addEventListener("click", estop);
$("#btnPower").addEventListener("click", quitApp);
$("#btnResign").addEventListener("click", resign);
$("#btnReconnect")?.addEventListener("click", checkConnection);

$("#btnPipToggle")?.addEventListener("click", () => {
  state.pipMode = state.pipMode === "expanded" ? "compact" : "expanded";
  renderPanel();
});

$$("[data-drawer]").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.drawerTab = btn.dataset.drawer;
    if (state.drawerTab === "device") {
      refreshTelemetry();
      refreshRecordingStatus();
    }
    render();
  });
});

$$("[data-setting]").forEach((group) => {
  $$("button", group).forEach((btn) => {
    btn.addEventListener("click", () => {
      setSetting(group.dataset.setting, btn.dataset.value);
    });
  });
});

$$("[data-toggle]").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (btn.dataset.toggle === "dryRun") {
      toggleDryRun();
    } else {
      toggleSetting(btn.dataset.toggle);
    }
  });
});

$("#btnCheck").addEventListener("click", checkConnection);
$("#btnRecRefresh")?.addEventListener("click", refreshRecordingStatus);
$("#btnRecStart")?.addEventListener("click", startRecording);
$("#btnRecStop")?.addEventListener("click", stopRecording);

$$("[data-camera-on]").forEach((btn) => {
  btn.addEventListener("click", () => cameraStart(camera.deviceId || ""));
});
$$("[data-camera-select]").forEach((sel) => {
  sel.addEventListener("change", () => cameraSelect(sel.value));
});
$("#btnCameraRefresh").addEventListener("click", () => cameraRefreshDevices(true));
$("#btnCameraView")?.addEventListener("click", () => {
  cameraSetView(settings.cameraView === "raw" ? "ai" : "raw");
});
$("#btnCameraPower")?.addEventListener("click", cameraPower);

if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
  navigator.mediaDevices.addEventListener("devicechange", cameraRefreshDevices);
}

$("#btnCheckConn").addEventListener("click", checkConnection);
$("#btnRecalib").addEventListener("click", async () => {
  state.overlay = null;
  state.drawerOpen = false;
  await sendAction("recalibrate");
});
$("#btnLogs").addEventListener("click", () => {
  state.opState = "Log in ra terminal";
  render();
  showToast("Log được in trực tiếp ở cửa sổ chạy chessrobotAI.py");
});

/* Promotion picker wiring */
$$("#promoChoices [data-promo]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const piece = btn.dataset.promo;
    const pending = state.promoPending;
    state.promoPending = null;
    state.overlay = null;
    renderOverlays();
    if (pending && piece) {
      await submitUiWhiteMove(pending.from, pending.to, piece);
    }
  });
});
$("#btnPromoCancel")?.addEventListener("click", () => {
  state.promoPending = null;
  state.overlay = null;
  renderOverlays();
});

/* ----------------------------------------------- scan / edit board modal */
// Symmetric 6 White + 6 Black piece palette; Erase is its own labeled button below.
const SCAN_PIECES = ["K", "Q", "R", "B", "N", "P", "k", "q", "r", "b", "n", "p"];

function fenToGrid(fen) {
  return (fen || START_FEN).split(" ")[0].split("/").map((row) => {
    const cells = [];
    for (const ch of row) {
      if (/\d/.test(ch)) for (let i = 0; i < Number(ch); i++) cells.push(null);
      else cells.push(ch);
    }
    return cells;
  });
}

function gridToPlacement(rows) {
  return rows.map((row) => {
    let out = "";
    let run = 0;
    for (const ch of row) {
      if (!ch) run += 1;
      else {
        if (run) { out += String(run); run = 0; }
        out += ch;
      }
    }
    if (run) out += String(run);
    return out;
  }).join("/");
}

function inferCastlingFromRows(rows) {
  let rights = "";
  if (rows[7][4] === "K") {
    if (rows[7][7] === "R") rights += "K";
    if (rows[7][0] === "R") rights += "Q";
  }
  if (rows[0][4] === "k") {
    if (rows[0][7] === "r") rights += "k";
    if (rows[0][0] === "r") rights += "q";
  }
  return rights || "-";
}

function validateScanRows(rows) {
  if (!rows || rows.length !== 8) {
    return { valid: false, reason: "Bàn cờ chưa sẵn sàng" };
  }
  let whiteKings = 0;
  let blackKings = 0;
  let invalidPawn = false;
  for (let r = 0; r < 8; r++) {
    for (let c = 0; c < 8; c++) {
      const ch = rows[r][c];
      if (ch === "K") whiteKings++;
      if (ch === "k") blackKings++;
      if ((ch === "P" || ch === "p") && (r === 0 || r === 7)) {
        invalidPawn = true;
      }
    }
  }
  if (whiteKings !== 1 && blackKings !== 1) {
    return { valid: false, reason: `Cần đúng 1 Vua Trắng (${whiteKings}) và 1 Vua Đen (${blackKings})` };
  }
  if (whiteKings !== 1) {
    return { valid: false, reason: `Cần đúng 1 Vua Trắng (hiện có ${whiteKings})` };
  }
  if (blackKings !== 1) {
    return { valid: false, reason: `Cần đúng 1 Vua Đen (hiện có ${blackKings})` };
  }
  if (invalidPawn) {
    return { valid: false, reason: "Quân Tốt không được nằm ở hàng 1 hoặc hàng 8" };
  }
  return { valid: true, reason: "Thế cờ hợp lệ · Sẵn sàng xác nhận" };
}

function buildScanFen() {
  const rows = state.scan.rows || fenToGrid(START_FEN);
  const placement = gridToPlacement(rows);
  const side = state.scan.turn === "robot" ? "b" : "w";
  const castling = inferCastlingFromRows(rows);
  return `${placement} ${side} ${castling} - 0 1`;
}

function refreshScanCameraRef() {
  const img = $("#scanCamImg");
  const empty = $("#scanCamEmpty");
  if (!img || !empty) return;
  if (state.offline || state.cameraPaused) {
    img.hidden = true;
    empty.hidden = false;
    empty.textContent = state.cameraPaused ? "Camera đang tạm dừng" : "Chưa có ảnh camera tham chiếu";
    return;
  }
  img.onload = () => {
    img.hidden = false;
    empty.hidden = true;
  };
  img.onerror = () => {
    img.hidden = true;
    empty.hidden = false;
    empty.textContent = "Không tải được ảnh tham chiếu từ camera";
  };
  img.src = `${API}/cameras/current/snapshot?view=raw&t=${Date.now()}`;
}

function initScanPalette() {
  const pal = $("#scanPalette");
  if (!pal || pal.childElementCount > 0) return;
  for (const tool of SCAN_PIECES) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "scan-tool";
    btn.dataset.scanTool = tool;
    const img = document.createElement("img");
    img.src = "assets/pieces/" + PIECE_FILE[tool];
    img.alt = PIECE_VI[tool];
    btn.title = PIECE_VI[tool];
    btn.appendChild(img);
    btn.addEventListener("click", () => {
      state.scan.tool = tool;
      renderScanModal();
    });
    pal.appendChild(btn);
  }
}

function renderScanModal() {
  initScanPalette();
  const titleEl = $("#scanTitle");
  if (titleEl) {
    titleEl.textContent = state.scan.mode === "resync"
      ? "Đồng bộ lại bàn cờ hiện tại"
      : "Xác nhận thế cờ hiện tại";
  }

  const check = validateScanRows(state.scan.rows);
  state.scan.valid = check.valid;

  const statusEl = $("#scanStatus");
  if (statusEl) {
    statusEl.textContent = state.scan.busy
      ? state.scan.statusText
      : state.scan.statusText || check.reason;
    statusEl.className = "scan-status" + (state.scan.busy ? "" : check.valid ? " ok" : " warn");
  }
  $$("[data-scan-turn]").forEach((b) => {
    b.classList.toggle("active", b.dataset.scanTurn === state.scan.turn);
  });
  $$("[data-scan-tool]").forEach((b) => {
    b.classList.toggle("active", b.dataset.scanTool === state.scan.tool);
  });
  const confirmBtn = $("#btnScanConfirm");
  const againBtn = $("#btnScanAgain");
  if (confirmBtn) confirmBtn.disabled = state.scan.busy || !check.valid;
  if (againBtn) againBtn.disabled = state.scan.busy;

  const boardEl = $("#scanBoard");
  if (!boardEl) return;
  const fen = buildScanFen();
  renderBoardInto(boardEl, fen, { mini: false, scan: true });
}

async function runBoardScan() {
  state.scan.busy = true;
  state.scan.statusText = "Đang hiệu chuẩn & quét đa khung hình (bỏ tay khỏi bàn cờ)…";
  refreshScanCameraRef();
  render();
  try {
    const res = await apiRequest("POST", "/games/scan");
    state.scan.rows = fenToGrid(res.fen || START_FEN);
    state.scan.frames = Number(res.frames || 0);
    const check = validateScanRows(state.scan.rows);
    state.scan.valid = check.valid;
    state.scan.statusText = check.valid
      ? `Đã quét ${res.frames} khung hình · Thế cờ hợp lệ (chạm ô để sửa nếu cần)`
      : `Đã quét ${res.frames} khung hình · ${check.reason}`;
  } catch (err) {
    const check = validateScanRows(state.scan.rows);
    state.scan.valid = check.valid;
    state.scan.statusText = extractErrorMsg(err, "Không quét được bàn cờ — có thể chỉnh tay trực tiếp");
  } finally {
    state.scan.busy = false;
    refreshScanCameraRef();
    render();
  }
}

async function openScanModal(mode = "new") {
  state.scan.mode = mode;
  state.scan.rows = fenToGrid(mode === "resync" ? state.fen : START_FEN);
  state.scan.turn = mode === "resync" && state.turn === "robot" ? "robot" : "human";
  state.scan.tool = "erase";
  state.overlay = "scan";
  render();
  await runBoardScan();
}

function closeScanModal() {
  state.overlay = state.phase === "PAUSED" ? "pause" : null;
  render();
}

async function confirmScanPosition() {
  if (state.scan.busy) return;
  const check = validateScanRows(state.scan.rows);
  if (!check.valid) {
    state.scan.statusText = check.reason;
    renderScanModal();
    return;
  }
  const fen = buildScanFen();
  state.scan.busy = true;
  state.scan.statusText = "Đang nạp thế cờ…";
  render();
  try {
    await apiRequest("POST", "/games/current/position", {
      fen,
      turn: state.scan.turn,
      mode: state.scan.mode,
    });
    state.overlay = null;
    state.uiLegal = [];
    state.uiLegalFen = "";
    lastSnapshotSignature = "";
    await pollState();
  } catch (err) {
    state.scan.statusText = extractErrorMsg(err, "Thế cờ không hợp lệ");
    showToast(state.scan.statusText);
  } finally {
    state.scan.busy = false;
    render();
  }
}

async function resumeSavedGame() {
  showToast("Đang hiệu chuẩn & khôi phục ván trước…");
  try {
    await apiRequest("POST", "/games/resume-saved");
    state.overlay = null;
    lastSnapshotSignature = "";
    await pollState();
  } catch (err) {
    handleApiError(err);
  }
}

$("#btnCloseOperator").addEventListener("click", closeOverlay);
$("#btnScanBoard")?.addEventListener("click", () => openScanModal("new"));
$("#btnResumeSaved")?.addEventListener("click", resumeSavedGame);
$("#btnCloseScan")?.addEventListener("click", closeScanModal);
$("#btnScanAgain")?.addEventListener("click", runBoardScan);
$("#btnScanConfirm")?.addEventListener("click", confirmScanPosition);
$("#btnScanCamRefresh")?.addEventListener("click", refreshScanCameraRef);

$("#btnScanErase")?.addEventListener("click", () => {
  state.scan.tool = "erase";
  renderScanModal();
});
$("#btnScanPresetStart")?.addEventListener("click", () => {
  state.scan.rows = fenToGrid(START_FEN);
  state.scan.statusText = "Đã nạp thế cờ chuẩn ban đầu";
  renderScanModal();
});
$("#btnScanPresetClear")?.addEventListener("click", () => {
  state.scan.rows = Array.from({ length: 8 }, () => Array(8).fill(null));
  state.scan.statusText = "Đã xóa sạch bàn cờ · Đặt đủ Vua Trắng & Vua Đen để xác nhận";
  renderScanModal();
});

$$("[data-scan-turn]").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.scan.turn = btn.dataset.scanTurn;
    renderScanModal();
  });
});

$("#scanBoard")?.addEventListener("click", (e) => {
  if (state.scan.busy || !state.scan.rows) return;
  const sqEl = e.target.closest(".sq[data-sq]");
  if (!sqEl) return;
  const sq = sqEl.dataset.sq;
  const file = "abcdefgh".indexOf(sq[0]);
  const r = 8 - Number(sq[1]);
  if (file < 0 || r < 0 || r > 7) return;
  const tool = state.scan.tool;
  state.scan.rows[r][file] = tool === "erase" ? null : tool;
  const check = validateScanRows(state.scan.rows);
  state.scan.statusText = check.valid
    ? `Đã chỉnh ô ${sq} · ${check.reason}`
    : `Đã chỉnh ô ${sq} · ${check.reason}`;
  renderScanModal();
});

$("#confirmYes").addEventListener("click", () => {
  const fn = confirmCallback;
  state.overlay = null;
  state.previousOverlay = null;
  confirmCallback = null;
  if (fn) fn();
  render();
});
$("#confirmNo").addEventListener("click", closeConfirm);

$$("[data-action]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const action = btn.dataset.action;
    if (action === "resume") resumeGame();
    if (action === "resync") openScanModal("resync");
    if (action === "resign") resign();
    if (action === "home") goHomeWithConfirm();
    if (action === "quit") quitApp();
    if (action === "rematch") rematch();
    if (action === "retry") retryError();
  });
});

/* keyboard */
document.addEventListener("keydown", (e) => {
  const ctrlShiftO = e.ctrlKey && e.shiftKey && (e.key === "O" || e.key === "o");
  if (ctrlShiftO) {
    e.preventDefault();
    if (state.overlay === "operator") closeOverlay();
    else openOperator();
    return;
  }

  if (e.key === "Escape") {
    if (state.drawerOpen) {
      closeDrawer();
    } else if (state.overlay === "scan") {
      closeScanModal();
    } else if (state.overlay === "promo") {
      state.promoPending = null;
      state.overlay = null;
      renderOverlays();
    } else if (["operator", "confirm", "error"].includes(state.overlay)) {
      if (state.overlay === "confirm") closeConfirm();
      else closeOverlay();
    } else if (state.overlay === "pause") {
      resumeGame();
    } else if (state.screen === "play") {
      pauseGame();
    }
    return;
  }

  if (e.code === "Space" && state.screen === "play") {
    if (state.overlay && state.overlay !== "pause") return;
    e.preventDefault();
    if (state.phase === "PAUSED") resumeGame();
    else pauseGame();
  }
});

/* boot */
function bootView() {
  const query = new URLSearchParams(location.search);
  if (query.get("theme") === "dark" || query.get("theme") === "light") {
    settings.theme = query.get("theme");
  }
  if (query.get("hints") === "1") settings.hints = true;
  if (query.get("hints") === "0") settings.hints = false;
  if (query.get("camera") === "webcam") settings.cameraSource = "webcam";
  if (query.get("view") === "ai" || query.get("view") === "raw") {
    settings.cameraView = query.get("view");
  }

  const view = location.hash.replace("#", "");
  if (!view || view === "home" || view === "menu" || view === "splash") {
    state.screen = "home";
    state.phase = "MENU";
  }
  if (view === "settings") {
    state.screen = "home";
    state.phase = "MENU";
    state.drawerOpen = true;
    state.drawerTab = "settings";
  }
  if (view === "device") {
    state.screen = "home";
    state.phase = "MENU";
    state.drawerOpen = true;
    state.drawerTab = "device";
  }
  if (view === "howto") {
    state.screen = "home";
    state.phase = "MENU";
    state.drawerOpen = true;
    state.drawerTab = "howto";
  }
  if (view === "calibrating") {
    state.screen = "calibrating";
    state.phase = "CALIBRATING";
    state.calibStep = 2;
    updateCalibDots();
  }
  if (view === "play") {
    state.screen = "play";
    state.phase = "HUMAN_TURN";
    state.fen = SAMPLE_FEN;
    state.moves = [...SAMPLE_MOVES];
    state.capturedHuman = ["p", "n"];
    state.capturedRobot = ["P", "B"];
    state.last = { ...SAMPLE_LAST };
    state.ply = state.moves.length;
  }
  if (view === "robot") {
    state.screen = "play";
    state.phase = "ROBOT_MOVING";
    state.fen = SAMPLE_FEN;
    state.moves = [...SAMPLE_MOVES];
    state.last = { ...SAMPLE_LAST };
    state.ply = state.moves.length;
    state.pending = { from: "f8", to: "d6", progress: 0.6 };
  }
  if (view === "gameover") {
    state.screen = "play";
    state.phase = "GAME_OVER";
    state.fen = SAMPLE_FEN;
    state.moves = [...SAMPLE_MOVES];
    state.ply = state.moves.length;
    state.result = { winner: "human", reason: "Chiếu hết", moves: 34 };
    state.overlay = "gameover";
  }
  if (view === "error") {
    state.screen = "play";
    state.phase = "ERROR";
    state.fen = SAMPLE_FEN;
    state.moves = [...SAMPLE_MOVES];
    state.ply = state.moves.length;
    state.error = {
      title: "KHÔNG KẾT NỐI ĐƯỢC ROBOT",
      hints: ["Middleware đang chạy?", "IP robot 192.168.58.2", "Cáp mạng"],
      debug: "connection refused 127.0.0.1:8080",
    };
    state.overlay = "error";
  }
  if (view === "operator") {
    state.screen = "play";
    state.phase = "HUMAN_TURN";
    state.fen = SAMPLE_FEN;
    state.moves = [...SAMPLE_MOVES];
    state.ply = state.moves.length;
    state.overlay = "operator";
  }
  if (view === "pause") {
    state.screen = "play";
    state.phase = "PAUSED";
    state.resumePhase = "HUMAN_TURN";
    state.fen = SAMPLE_FEN;
    state.moves = [...SAMPLE_MOVES];
    state.ply = state.moves.length;
    state.overlay = "pause";
  }
  if (view === "scan") {
    state.screen = "home";
    state.phase = "MENU";
    state.scan.rows = fenToGrid(SAMPLE_FEN);
    state.overlay = "scan";
  }
}

applyTheme();
bootView();
render();
cameraBoot();
startPolling();
