/* ==========================================================================
   BondProvenance Web — front-end logic
   ========================================================================== */
(function () {
  "use strict";

  var INITIAL_SMILES = "CC(=O)Oc1ccccc1C(=O)O";

  var EXAMPLES = [
    { name: "阿司匹林", smiles: "CC(=O)Oc1ccccc1C(=O)O", canonical: "CC(=O)Oc1ccccc1C(=O)O" },
    { name: "咖啡因", smiles: "Cn1cnc2c1c(=O)n(C)c(=O)n2C", canonical: "Cn1c(=O)c2c(ncn2C)n(C)c1=O" },
    { name: "对乙酰氨基酚", smiles: "CC(=O)Nc1ccc(O)cc1", canonical: "CC(=O)Nc1ccc(O)cc1" },
    { name: "水杨酸", smiles: "O=C(O)c1ccccc1O", canonical: "O=C(O)c1ccccc1O" },
    { name: "槲皮素", smiles: "O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12", canonical: "O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12" },
    { name: "睾酮", smiles: "CC12CCC3C(C1CCC2O)CCC4=CC(=O)CCC34C", canonical: "CC12CCC(=O)C=C1CCC1C2CCC2(C)C(O)CCC12" },
    { name: "雌二醇", smiles: "CC12CCC3C(C1CCC2O)CCC4=C3C=CC(=C4)O", canonical: "CC12CCC3c4ccc(O)cc4CCC3C1CCC2O" }
  ];

  var state = {
    role: "downstream",
    currentSmiles: "",
    editorSmiles: "",
    molecule: null,
    previewData: null,
    result: null,
    previewSeq: 0,
    previewTimer: null,
    isPredicting: false,
    modelReady: false,
    modelInfo: null,
    inputDirty: false,
    kb: {
      gene: null,
      offset: 0,
      limit: 8,
      token: 0,
      loading: false,
      querySvg: "",
      querySmiles: null,
      queryRole: null
    }
  };

  var stateExtra = {
    jsme: null,
    jsmeWidth: 0,
    suppressEditor: false,
    healthTimer: null,
    toastTimer: null,
    overlayTimer: null,
    initialised: false
  };

  var els = {};

  function $(id) {
    return document.getElementById(id);
  }

  function cacheEls() {
    els.statusPill = $("backendStatus");
    els.statusText = $("statusText");
    els.exampleChips = $("exampleChips");
    els.btnClear = $("btnClear");
    els.jsmeContainer = $("jsme_container");
    els.smilesInput = $("smilesInput");
    els.btnApplySmiles = $("btnApplySmiles");
    els.btnCopySmiles = $("btnCopySmiles");
    els.smilesError = $("smilesError");
    els.roleButtons = Array.prototype.slice.call(document.querySelectorAll(".role-option"));
    els.topK = $("topK");
    els.btnPredict = $("btnPredict");
    els.previewCanvas = $("previewCanvas");
    els.previewMeta = $("previewMeta");
    els.propsGrid = $("propsGrid");
    els.resultsSection = $("results");
    els.resultSummary = $("resultSummary");
    els.staleBanner = $("staleBanner");
    els.kbEmptyNote = $("kbEmptyNote");
    els.kbMatchCard = $("kbMatchCard");
    els.roleHint = $("roleHint");
    els.kbMatchTitle = $("kbMatchTitle");
    els.kbMatchMeta = $("kbMatchMeta");
    els.kbMatchBody = $("kbMatchBody");
    els.resultCards = $("resultCards");
    els.kbDialog = $("kbDialog");
    els.kbDialogTitle = $("kbDialogTitle");
    els.kbDialogSub = $("kbDialogSub");
    els.kbDialogBody = $("kbDialogBody");
    els.kbDialogNote = $("kbDialogNote");
    els.kbClose = $("kbClose");
    els.kbLoadMore = $("kbLoadMore");
    els.exportButtons = Array.prototype.slice.call(document.querySelectorAll("[data-export]"));
    els.toast = $("toast");
    els.loadingOverlay = $("loadingOverlay");
  }

  /* ---------------------------------------------------------------------- */
  /* Small helpers                                                          */
  /* ---------------------------------------------------------------------- */
  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatNum(value, digits) {
    var n = Number(value);
    if (!isFinite(n)) return "—";
    return n.toFixed(digits == null ? 2 : digits);
  }

  function formatScore(value) {
    var n = Number(value);
    if (!isFinite(n)) return "—";
    return n.toFixed(3);
  }

  function formatMs(ms) {
    var n = Number(ms);
    if (!isFinite(n)) return "—";
    if (n < 1000) return Math.max(1, Math.round(n)) + " ms";
    return (n / 1000).toFixed(2) + " s";
  }

  function prefersReducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function toast(message, type) {
    if (!els.toast) return;
    els.toast.textContent = message;
    els.toast.classList.toggle("is-error", type === "error");
    els.toast.hidden = false;
    // restart entry animation
    els.toast.style.animation = "none";
    void els.toast.offsetWidth;
    els.toast.style.animation = "";
    clearTimeout(stateExtra.toastTimer);
    stateExtra.toastTimer = setTimeout(function () {
      els.toast.hidden = true;
    }, 3200);
  }

  async function api(path, body) {
    var res;
    try {
      res = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
    } catch (networkErr) {
      throw new Error("无法连接后端服务，请确认服务已启动。");
    }
    var data = null;
    try {
      data = await res.json();
    } catch (parseErr) {
      data = null;
    }
    if (!res.ok) {
      var detail = data && data.detail;
      if (Array.isArray(detail)) {
        detail = detail
          .map(function (item) {
            return item && (item.msg || item.message) ? item.msg || item.message : JSON.stringify(item);
          })
          .join("；");
      }
      if (detail && typeof detail === "object") detail = JSON.stringify(detail);
      throw new Error(detail || "请求失败（HTTP " + res.status + "）");
    }
    return data;
  }

  async function getJson(path, params) {
    var qs = new URLSearchParams();
    Object.keys(params || {}).forEach(function (key) {
      var value = params[key];
      if (value !== undefined && value !== null && value !== "") qs.set(key, value);
    });
    var url = path + (qs.toString() ? "?" + qs.toString() : "");
    var res;
    try {
      res = await fetch(url, { cache: "no-store" });
    } catch (networkErr) {
      throw new Error("无法连接后端服务，请确认服务已启动。");
    }
    var data = null;
    try {
      data = await res.json();
    } catch (parseErr) {
      data = null;
    }
    if (!res.ok) {
      var detail = data && data.detail;
      if (Array.isArray(detail)) {
        detail = detail
          .map(function (item) {
            return item && (item.msg || item.message) ? item.msg || item.message : JSON.stringify(item);
          })
          .join("；");
      }
      if (detail && typeof detail === "object") detail = JSON.stringify(detail);
      throw new Error(detail || "请求失败（HTTP " + res.status + "）");
    }
    return data;
  }

  function downloadBlob(blob, filename) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1200);
  }

  async function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (err) {
        /* fall through to legacy path */
      }
    }
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      ta.style.top = "0";
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand("copy");
      ta.remove();
      return ok;
    } catch (err) {
      return false;
    }
  }

  /* ---------------------------------------------------------------------- */
  /* Examples                                                               */
  /* ---------------------------------------------------------------------- */
  function renderExampleChips() {
    els.exampleChips.innerHTML = "";
    EXAMPLES.forEach(function (ex) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.dataset.name = ex.name;
      btn.textContent = ex.name;
      btn.title = ex.smiles;
      btn.addEventListener("click", function () {
        loadExample(ex);
      });
      els.exampleChips.appendChild(btn);
    });
  }

  function refreshExampleActiveByCanonical(canonical) {
    var chips = els.exampleChips.querySelectorAll(".chip");
    Array.prototype.forEach.call(chips, function (chip) {
      var match = false;
      if (canonical) {
        EXAMPLES.forEach(function (ex) {
          if (ex.name === chip.dataset.name && (ex.canonical === canonical || stateExtra["canonical_" + ex.name] === canonical)) {
            match = true;
          }
        });
      }
      chip.classList.toggle("is-active", match);
    });
  }

  async function loadExample(ex) {
    var ok = await applySmilesFromInput(ex.smiles, { exampleName: ex.name });
    if (ok) {
      stateExtra["canonical_" + ex.name] = state.currentSmiles;
      refreshExampleActiveByCanonical(state.currentSmiles);
      toast("已载入示例：" + ex.name);
    }
  }

  /* ---------------------------------------------------------------------- */
  /* JSME editor                                                            */
  /* ---------------------------------------------------------------------- */
  function safeJsmeSmiles() {
    try {
      if (!stateExtra.jsme) return "";
      return String(stateExtra.jsme.smiles() || "").trim();
    } catch (err) {
      return "";
    }
  }

  function editorFallback(message) {
    if (!els.jsmeContainer) return;
    els.jsmeContainer.innerHTML =
      '<div class="editor-fallback">' +
      escapeHtml(message) +
      "<br><br>你仍然可以把 SMILES 粘贴到下方输入框，点击“应用 SMILES”后直接预测。</div>";
  }

  function initJsme() {
    if (stateExtra.jsme) return;
    var container = $("jsme_container");
    if (!container) return;
    if (!window.JSApplet || !window.JSApplet.JSME) {
      editorFallback("结构编辑器暂时没有加载成功。");
      return;
    }

    var width = Math.max(280, Math.floor(container.clientWidth || 460));
    var height = window.innerWidth < 560 ? 360 : 410;

    container.innerHTML = "";
    var instance;
    try {
      instance = new window.JSApplet.JSME("jsme_container", width + "px", height + "px", {
        options: "newlook,noquery,noreaction",
        smiles: INITIAL_SMILES
      });
    } catch (err) {
      console.error("JSME init failed", err);
      editorFallback("结构编辑器初始化失败。");
      return;
    }

    stateExtra.jsme = instance;
    stateExtra.jsmeWidth = width;
    window.__bpJsme = instance; // debug / automation hook (same instance the UI uses)

    try {
      instance.setCallBack("AfterStructureModified", function (evt) {
        if (stateExtra.suppressEditor) return;
        var smi = "";
        try {
          smi = evt && evt.src ? String(evt.src.smiles() || "").trim() : safeJsmeSmiles();
        } catch (err) {
          smi = "";
        }
        onEditorChange(smi);
      });
    } catch (err) {
      console.warn("JSME callback registration failed", err);
    }

    var initial = safeJsmeSmiles();
    if (!initial) {
      try {
        instance.readGenericMolecularInput(INITIAL_SMILES, false);
      } catch (err) {
        console.warn("JSME initial load failed", err);
      }
      initial = safeJsmeSmiles() || INITIAL_SMILES;
    }
    state.editorSmiles = "";
    onEditorChange(initial, true);
  }

  function onEditorChange(smi, force) {
    smi = String(smi || "").trim();
    if (!force && smi === state.editorSmiles) return;
    state.editorSmiles = smi;
    state.inputDirty = false;
    els.btnApplySmiles.classList.remove("is-attention");

    els.smilesInput.value = smi;
    els.smilesInput.classList.remove("is-invalid");
    hideFieldError();

    if (!smi) {
      state.previewSeq++;
      clearPreview("画板为空，请绘制或载入一个分子");
      refreshExampleActiveByCanonical("");
      updateStale();
      return;
    }
    // Invalidate the previous molecule immediately so a fast click cannot
    // predict the old structure while the debounced preview request is pending.
    state.currentSmiles = "";
    updatePredictEnabled();
    updateStale();
    schedulePreview(smi);
  }

  function schedulePreview(smi) {
    clearTimeout(state.previewTimer);
    state.previewTimer = setTimeout(function () {
      runPreview(smi);
    }, 360);
  }

  async function runPreview(smi) {
    var seq = ++state.previewSeq;
    setPreviewLoading(true);
    try {
      var data = await api("/api/render", { smiles: smi, width: 720, height: 420 });
      if (seq !== state.previewSeq) return;
      state.inputDirty = false;
      els.btnApplySmiles.classList.remove("is-attention");
      els.smilesInput.value = data.smiles;
      applyPreview(data);
    } catch (err) {
      if (seq !== state.previewSeq) return;
      showPreviewError(err.message || "无法解析该结构");
      markFieldInvalid(err.message || "无法解析该结构");
    }
  }

  async function applySmilesFromInput(raw, options) {
    options = options || {};
    var text = String(raw == null ? els.smilesInput.value : raw).trim();
    hideFieldError();
    els.smilesInput.classList.remove("is-invalid");

    if (!text) {
      showPreviewError("请输入 SMILES，或直接在画板上绘制分子。");
      markFieldInvalid("请输入 SMILES，或直接在画板上绘制分子。");
      return false;
    }

    var seq = ++state.previewSeq;
    setPreviewLoading(true);
    try {
      var data = await api("/api/render", { smiles: text, width: 720, height: 420 });
      if (seq !== state.previewSeq) return false;
      state.inputDirty = false;
      els.btnApplySmiles.classList.remove("is-attention");

      // Update the JSME canvas so it shows the applied molecule.
      if (stateExtra.jsme) {
        stateExtra.suppressEditor = true;
        try {
          stateExtra.jsme.readGenericMolecularInput(data.smiles, false);
        } catch (err) {
          console.warn("JSME readGenericMolecularInput failed", err);
        }
        stateExtra.suppressEditor = false;
      }
      state.editorSmiles = safeJsmeSmiles() || data.smiles;
      els.smilesInput.value = data.smiles;
      if (options.exampleName) {
        stateExtra["canonical_" + options.exampleName] = data.smiles;
      }
      applyPreview(data);
      return true;
    } catch (err) {
      if (seq !== state.previewSeq) return false;
      var msg = err.message || "无法解析该 SMILES";
      showPreviewError(msg);
      markFieldInvalid(msg);
      return false;
    }
  }

  function clearAll() {
    state.previewSeq++;
    clearTimeout(state.previewTimer);
    state.editorSmiles = "";
    state.inputDirty = false;
    els.btnApplySmiles.classList.remove("is-attention");
    els.smilesInput.value = "";
    els.smilesInput.classList.remove("is-invalid");
    hideFieldError();
    if (stateExtra.jsme) {
      stateExtra.suppressEditor = true;
      try {
        stateExtra.jsme.reset();
      } catch (err) {
        console.warn("JSME reset failed", err);
      }
      stateExtra.suppressEditor = false;
    }
    clearPreview("画板为空，请绘制或载入一个分子");
    refreshExampleActiveByCanonical("");
    updateStale();
    els.smilesInput.focus();
  }

  /* ---------------------------------------------------------------------- */
  /* Preview / descriptor card                                              */
  /* ---------------------------------------------------------------------- */
  function setPreviewLoading(loading) {
    els.previewCanvas.classList.toggle("is-loading", !!loading);
  }

  function hideFieldError() {
    els.smilesError.hidden = true;
    els.smilesError.textContent = "";
  }

  function markFieldInvalid(message) {
    els.smilesInput.classList.add("is-invalid");
    els.smilesError.textContent = message;
    els.smilesError.hidden = false;
  }

  function resetMoleculeState() {
    state.currentSmiles = "";
    state.molecule = null;
    state.previewData = null;
    setPreviewLoading(false);
    els.previewCanvas.classList.remove("is-loading");
    els.propsGrid.innerHTML = "";
    updatePredictEnabled();
  }

  function clearPreview(message) {
    resetMoleculeState();
    els.previewCanvas.classList.remove("is-invalid");
    els.previewCanvas.innerHTML = '<div class="preview-empty">' + escapeHtml(message || "等待输入") + "</div>";
    els.previewMeta.textContent = "等待输入";
    refreshExampleActiveByCanonical("");
    updateStale();
  }

  function showPreviewError(message) {
    resetMoleculeState();
    els.previewCanvas.classList.add("is-invalid");
    els.previewCanvas.innerHTML =
      '<div class="preview-error"><span class="err-mark" aria-hidden="true">!</span><span>' + escapeHtml(message) + "</span></div>";
    els.previewMeta.textContent = "结构无法解析";
    refreshExampleActiveByCanonical("");
    updateStale();
  }

  function applyPreview(data) {
    state.previewData = data;
    state.currentSmiles = data.smiles;
    state.molecule = data.molecule;

    els.previewCanvas.classList.remove("is-loading", "is-invalid");
    els.previewCanvas.innerHTML = '<div class="structure-svg">' + data.structure_svg + "</div>";
    els.previewMeta.textContent =
      data.molecule.formula + " · " + formatNum(data.molecule.molecular_weight, 2) + " Da";

    renderProps(data.molecule);
    refreshExampleActiveByCanonical(data.smiles);
    updatePredictEnabled();
    updateStale();
  }

  function renderProps(mol) {
    var props = [
      { label: "分子式", value: escapeHtml(mol.formula) },
      { label: "分子量", value: formatNum(mol.molecular_weight, 2) + "<small>Da</small>" },
      { label: "LogP", value: formatNum(mol.logp, 2) },
      { label: "TPSA", value: formatNum(mol.tpsa, 1) + "<small>Å²</small>" },
      { label: "氢键供体", value: escapeHtml(mol.hbd) },
      { label: "氢键受体", value: escapeHtml(mol.hba) },
      { label: "可旋转键", value: mol.rotatable_bonds == null ? "—" : escapeHtml(mol.rotatable_bonds) },
      { label: "芳香环", value: mol.aromatic_rings == null ? "—" : escapeHtml(mol.aromatic_rings) }
    ];
    els.propsGrid.innerHTML = props
      .map(function (p) {
        return '<div class="prop"><span>' + p.label + "</span><strong>" + p.value + "</strong></div>";
      })
      .join("");
  }

  function updatePredictEnabled() {
    if (!els.btnPredict) return;
    els.btnPredict.disabled = !(state.currentSmiles && !state.isPredicting);
  }

  function setPredictLoading(loading) {
    state.isPredicting = !!loading;
    if (!els.btnPredict) return;
    if (loading) {
      els.btnPredict.disabled = true;
      els.btnPredict.innerHTML = '<span class="spinner" aria-hidden="true"></span><span class="btn-label">预测中…</span>';
    } else {
      els.btnPredict.textContent = "预测";
      updatePredictEnabled();
    }
  }

  /* ---------------------------------------------------------------------- */
  /* Role, top-k, stale banner                                              */
  /* ---------------------------------------------------------------------- */
  function setRole(role) {
    state.role = role;
    els.roleButtons.forEach(function (btn) {
      var active = btn.dataset.role === role;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-checked", active ? "true" : "false");
      btn.tabIndex = active ? 0 : -1;
    });
    if (els.roleHint) {
      els.roleHint.textContent =
        role === "downstream"
          ? "预测可能催化该底物下一步反应的酶。"
          : "预测可能生成该产物的上游酶。";
    }
    updateStale();
  }

  function currentTopK() {
    return Number(els.topK.value) || 10;
  }

  function updateStale() {
    if (!els.staleBanner) return;
    if (!state.result) {
      els.staleBanner.hidden = true;
      return;
    }
    var changed =
      state.currentSmiles !== state.result.smiles ||
      state.role !== state.result.role ||
      currentTopK() !== state.result.top_k.length;
    els.staleBanner.hidden = !changed;
  }

  /* ---------------------------------------------------------------------- */
  /* Prediction                                                             */
  /* ---------------------------------------------------------------------- */
  async function runPrediction() {
    if (state.isPredicting) return;

    // If the user typed / pasted a SMILES and clicked predict directly,
    // apply it first so the prediction always matches the visible input.
    if (state.inputDirty) {
      var applied = await applySmilesFromInput();
      if (!applied) return;
    }

    if (!state.currentSmiles) {
      toast("请先绘制或载入一个有效的分子结构。", "error");
      return;
    }

    setPredictLoading(true);
    clearTimeout(stateExtra.overlayTimer);
    stateExtra.overlayTimer = setTimeout(function () {
      if (state.isPredicting) {
        els.loadingOverlay.hidden = false;
        document.body.classList.add("loading");
      }
    }, 260);

    try {
      var data = await api("/api/analyze", {
        smiles: state.currentSmiles,
        role: state.role,
        top_k: currentTopK()
      });
      state.result = data;
      if (els.kbDialog && els.kbDialog.open) els.kbDialog.close();
      renderResults(data);
      updateStale();
    } catch (err) {
      toast("预测失败：" + (err.message || "未知错误"), "error");
    } finally {
      clearTimeout(stateExtra.overlayTimer);
      els.loadingOverlay.hidden = true;
      document.body.classList.remove("loading");
      setPredictLoading(false);
      updateStale();
    }
  }

  function revealResults() {
    els.resultsSection.hidden = false;
    els.resultsSection.classList.remove("is-revealed");
    void els.resultsSection.offsetWidth;
    els.resultsSection.classList.add("is-revealed");
    setTimeout(function () {
      if (state.result) {
        els.resultsSection.scrollIntoView({
          behavior: prefersReducedMotion() ? "auto" : "smooth",
          block: "start"
        });
      }
    }, 70);
  }

  function renderResults(data) {
    var isDown = data.role === "downstream";
    var queryRole = isDown ? "底物" : "产物";
    var m = data.molecule;

    els.resultSummary.textContent =
      "查询分子 " +
      m.formula +
      "（" +
      formatNum(m.molecular_weight, 2) +
      " Da）· 作为" +
      queryRole +
      " · 共 " +
      data.top_k.length +
      " 个候选酶";

    renderKnownPairs(data);
    renderResultCards(data);
    revealResults();
  }

  function renderResultCards(data) {
    var rows = [
      '<div class="enzyme-head" role="row"><span>排名</span><span>候选酶</span><span>排序分</span><span>知识库中的已知反应</span><span></span></div>'
    ];

    data.top_k.forEach(function (item, idx) {
      var cnt = Number(item.known_reaction_count || 0);
      var qcnt = Number(item.known_query_reaction_count || 0);
      var info;
      var action;
      if (cnt > 0) {
        info =
          "<span>收录 " +
          cnt +
          " 条已知反应" +
          (qcnt > 0 ? "，其中 " + qcnt + " 条含查询分子" : "") +
          '</span><span class="info-sub">可查看底物 → 产物结构及来源</span>';
        action =
          '<button type="button" class="btn-link" data-kb-gene="' +
          escapeHtml(item.gene) +
          '">查看已知反应</button>';
      } else {
        info =
          '<span class="kb-none">暂无已知反应记录</span><span class="info-sub">数据库未收录不代表该酶没有催化功能</span>';
        action = '<span class="kb-none">—</span>';
      }
      rows.push(
        '<div class="enzyme-row' +
          (idx === 0 ? " is-top" : "") +
          '" role="row" aria-label="第 ' +
          item.rank +
          " 名候选酶 " +
          escapeHtml(item.gene) +
          '">' +
          '<span class="col-rank">' +
          item.rank +
          "</span>" +
          '<span class="col-gene">' +
          escapeHtml(item.gene) +
          "</span>" +
          '<span class="col-score">' +
          formatScore(item.score) +
          "</span>" +
          '<span class="col-info">' +
          info +
          "</span>" +
          '<span class="col-action">' +
          action +
          "</span></div>"
      );
    });

    els.resultCards.innerHTML = rows.join("");

    Array.prototype.forEach.call(els.resultCards.querySelectorAll("[data-kb-gene]"), function (btn) {
      btn.addEventListener("click", function () {
        openEnzymeKb(btn.getAttribute("data-kb-gene"));
      });
    });
  }

  /* ---------------------------------------------------------------------- */
  /* Known reaction knowledge base UI                                       */
  /* ---------------------------------------------------------------------- */
  function kbMolCap(mol) {
    return mol.name || mol.label || mol.formula || "分子";
  }

  function kbCofactorLabel(mol) {
    return mol.label || mol.name || mol.formula || mol.smiles || "辅因子";
  }

  function kbMolsHtml(mols, querySvg, queryTag) {
    return (mols || [])
      .map(function (mol) {
        var isQuery = !!mol.is_query;
        var svg = isQuery ? querySvg || "" : mol.svg || "";
        if (isQuery) {
          return (
            '<div class="kb-mol is-query"><span class="kb-mol-tag">' +
            escapeHtml(queryTag || "查询分子") +
            '</span><div class="kb-mol-svg structure-svg">' +
            svg +
            '</div><div class="kb-mol-cap">' +
            escapeHtml(mol.formula || "") +
            "</div></div>"
          );
        }
        if (svg) {
          return (
            '<div class="kb-mol"><div class="kb-mol-svg structure-svg">' +
            svg +
            '</div><div class="kb-mol-cap">' +
            escapeHtml(kbMolCap(mol)) +
            "</div></div>"
          );
        }
        var label = kbCofactorLabel(mol);
        return (
          '<div class="kb-mol is-cofactor"><div class="kb-cofactor-box">' +
          escapeHtml(label) +
          "</div>" +
          (mol.formula && label !== mol.formula ? '<div class="kb-mol-cap">' + escapeHtml(mol.formula) + "</div>" : "") +
          "</div>"
        );
      })
      .join("");
  }

  function kbQueryMolHtml(data, tagText) {
    return (
      '<div class="kb-mol is-query"><span class="kb-mol-tag">' +
      escapeHtml(tagText) +
      '</span><div class="kb-mol-svg structure-svg">' +
      data.thumb_svg +
      '</div><div class="kb-mol-cap">' +
      escapeHtml(data.molecule.formula) +
      "</div></div>"
    );
  }

  function kbGeneTagsHtml(item) {
    var hits = {};
    (item.candidate_genes || []).forEach(function (h) {
      hits[h.gene] = h.rank;
    });
    return (item.genes || [])
      .map(function (gene) {
        var rank = hits[gene];
        return (
          '<button type="button" class="kb-gene' +
          (rank ? " is-hit" : "") +
          '" data-kb-gene="' +
          escapeHtml(gene) +
          '">' +
          escapeHtml(gene) +
          (rank ? "<em>候选 #" + escapeHtml(rank) + "</em>" : "") +
          "</button>"
        );
      })
      .join("");
  }

  function kbCofactorChipsHtml(cofactors) {
    if (!cofactors || !cofactors.length) return "";
    var seen = {};
    var chips = cofactors
      .map(function (mol) {
        var label = kbCofactorLabel(mol);
        if (seen[label]) return "";
        seen[label] = true;
        return '<span class="kb-chip">' + escapeHtml(label) + "</span>";
      })
      .join("");
    return '<div class="kb-cofactor-line"><span>辅因子 / 其他参与者</span>' + chips + "</div>";
  }

  function kbReactionMeta(ids, sources, pmids) {
    var parts = [];
    var rheaIds = (ids || []).filter(function (x) {
      return String(x).indexOf("RHEA:") === 0;
    });
    if (rheaIds.length) {
      parts.push(rheaIds.slice(0, 2).join(" · ") + (rheaIds.length > 2 ? " 等 " + rheaIds.length + " 条" : ""));
    } else if (ids && ids.length) {
      parts.push(ids.length + " 条记录");
    }
    if (sources && sources.length) parts.push(sources.join(" / "));
    if (pmids && pmids.length) {
      parts.push("PMID " + pmids.slice(0, 2).join(", ") + (pmids.length > 2 ? " 等" : ""));
    }
    return escapeHtml(parts.join(" · "));
  }

  function kbMatchItemHtml(item, data, partnerRole) {
    var isDown = data.role === "downstream";
    var queryRole = isDown ? "底物" : "产物";
    var queryMol = '<div class="kb-mols">' + kbQueryMolHtml(data, "查询分子 · " + queryRole) + "</div>";
    var partnerMols = '<div class="kb-mols">' + kbMolsHtml(item.partners, data.thumb_svg, "查询分子 · " + queryRole) + "</div>";
    var partnerCount = (item.partners || []).length;
    var partnersLabel =
      (item.partners_are_cofactors ? "相关参与者（辅因子）" : "已知" + partnerRole) +
      "（" +
      partnerCount +
      "）";

    var leftHtml, rightHtml, leftLabel, rightLabel;
    if (isDown) {
      leftHtml = queryMol;
      rightHtml = partnerMols;
      leftLabel = "查询分子 · 底物";
      rightLabel = partnersLabel;
    } else {
      leftHtml = partnerMols;
      rightHtml = queryMol;
      leftLabel = partnersLabel;
      rightLabel = "查询分子 · 产物";
    }

    return (
      '<div class="kb-pair">' +
      '<div class="kb-pair-flow">' +
      '<div class="kb-pair-side"><div class="kb-pair-label">' +
      leftLabel +
      "</div>" +
      leftHtml +
      "</div>" +
      '<div class="kb-pair-arrow" aria-hidden="true">→</div>' +
      '<div class="kb-pair-side"><div class="kb-pair-label">' +
      rightLabel +
      "</div>" +
      rightHtml +
      "</div>" +
      "</div>" +
      kbCofactorChipsHtml(item.cofactors) +
      '<div class="kb-pair-foot"><div class="kb-pair-genes"><span>相关酶</span>' +
      kbGeneTagsHtml(item) +
      '</div><div class="kb-pair-meta">' +
      kbReactionMeta(item.reaction_ids, item.sources, item.pmids) +
      "</div></div></div>"
    );
  }

  function renderKnownPairs(data) {
    if (!els.kbMatchCard) return;
    var kp = data.known_pairs;
    var isDown = data.role === "downstream";
    var hasItems = kp && kp.available && kp.items && kp.items.length;

    if (!hasItems) {
      els.kbMatchCard.hidden = true;
      els.kbMatchBody.innerHTML = "";
      if (els.kbEmptyNote) {
        els.kbEmptyNote.hidden = false;
        els.kbEmptyNote.textContent = isDown
          ? "知识库中没有与该分子直接配对的下游产物记录。以下直接列出候选酶及其已知反应信息。"
          : "知识库中没有与该分子直接配对的上游反应物记录。以下直接列出候选酶及其已知反应信息。";
      }
      return;
    }

    if (els.kbEmptyNote) els.kbEmptyNote.hidden = true;
    var partnerRole = isDown ? "下游产物" : "上游反应物";
    els.kbMatchCard.hidden = false;
    els.kbMatchTitle.textContent = isDown ? "已知下游产物" : "已知上游反应物";
    els.kbMatchMeta.textContent = "共 " + kp.total_groups + " 组";

    var visibleN = 3;
    var visibleItems = kp.items.slice(0, visibleN);
    var restItems = kp.items.slice(visibleN);
    var html = '<div class="kb-match-list">' + visibleItems
      .map(function (item) {
        return kbMatchItemHtml(item, data, partnerRole);
      })
      .join("");
    if (restItems.length) {
      html +=
        '<div class="kb-match-more" id="kbMatchMore" hidden>' +
        restItems
          .map(function (item) {
            return kbMatchItemHtml(item, data, partnerRole);
          })
          .join("") +
        "</div>";
    }
    html += "</div>";
    if (restItems.length) {
      html +=
        '<div class="kb-expand-row"><button type="button" class="btn-link" id="kbExpandBtn" aria-expanded="false">展开其余 ' +
        restItems.length +
        " 组</button></div>";
    }
    if (kp.total_groups > kp.shown) {
      html +=
        '<p class="kb-more-note">此处显示前 ' +
        kp.shown +
        " 组（共 " +
        kp.total_groups +
        " 组）；选择下方某个候选酶可查看它的全部已知反应。</p>";
    }
    els.kbMatchBody.innerHTML = html;

    var expandBtn = $("kbExpandBtn");
    var moreBox = $("kbMatchMore");
    if (expandBtn && moreBox) {
      expandBtn.addEventListener("click", function () {
        var show = moreBox.hidden;
        moreBox.hidden = !show;
        expandBtn.setAttribute("aria-expanded", show ? "true" : "false");
        expandBtn.textContent = show
          ? "收起其余 " + restItems.length + " 组"
          : "展开其余 " + restItems.length + " 组";
      });
    }
    Array.prototype.forEach.call(els.kbMatchBody.querySelectorAll("[data-kb-gene]"), function (btn) {
      btn.addEventListener("click", function () {
        openEnzymeKb(btn.getAttribute("data-kb-gene"));
      });
    });
  }

  function splitKbMolsForEquation(mols) {
    var list = mols || [];
    var primary = list.filter(function (m) {
      return !m.cofactor || m.is_query;
    });
    var cofactors = list.filter(function (m) {
      return m.cofactor && !m.is_query;
    });
    if (!primary.length && cofactors.length) {
      primary = cofactors.slice(0, 4);
      cofactors = [];
    }
    return { primary: primary, cofactors: cofactors };
  }

  async function openEnzymeKb(gene, loadMore) {
    if (!els.kbDialog) return;
    if (!state.result) {
      toast("请先运行一次预测，再查看酶的已知反应。", "error");
      return;
    }
    var kbState = state.kb;
    var isMore = !!loadMore && kbState.gene === gene && !kbState.loading;
    if (!isMore) {
      kbState.gene = gene;
      kbState.offset = 0;
      kbState.limit = 8;
      kbState.querySvg = state.result.thumb_svg;
      kbState.querySmiles = state.result.smiles;
      kbState.queryRole = state.result.role;
    }
    kbState.token++;
    var token = kbState.token;
    kbState.loading = true;

    if (!isMore) {
      els.kbDialogTitle.textContent = gene + " · 已知反应";
      els.kbDialogSub.textContent = "正在读取知识库…";
      els.kbDialogNote.textContent = "";
      els.kbDialogBody.innerHTML =
        '<div class="kb-loading"><span class="spinner dark" aria-hidden="true"></span><span>正在加载 ' +
        escapeHtml(gene) +
        " 的已知反应与结构式…</span></div>";
      els.kbLoadMore.hidden = true;
      if (typeof els.kbDialog.showModal === "function") {
        if (!els.kbDialog.open) els.kbDialog.showModal();
      } else {
        els.kbDialog.setAttribute("open", "");
      }
    } else {
      els.kbLoadMore.disabled = true;
      els.kbLoadMore.textContent = "加载中…";
    }

    try {
      var res = await getJson("/api/enzyme_reactions", {
        gene: gene,
        query_smiles: kbState.querySmiles,
        role: kbState.queryRole,
        limit: kbState.limit,
        offset: kbState.offset
      });
      if (token !== kbState.token) return;
      kbState.loading = false;
      renderEnzymeKb(res, isMore);
    } catch (err) {
      if (token !== kbState.token) return;
      kbState.loading = false;
      if (isMore) {
        els.kbLoadMore.disabled = false;
        els.kbLoadMore.textContent = "加载更多";
        toast("加载失败：" + (err.message || "未知错误"), "error");
      } else {
        els.kbDialogSub.textContent = "";
        els.kbDialogBody.innerHTML =
          '<div class="kb-dialog-empty">加载已知反应失败：' + escapeHtml(err.message || "未知错误") + "</div>";
      }
    }
  }

  function renderEnzymeKb(res, append) {
    var kbState = state.kb;
    var gene = res.gene || kbState.gene;
    var queryTag = kbState.queryRole === "upstream" ? "查询分子 · 产物" : "查询分子 · 底物";

    els.kbDialogTitle.textContent = gene + " · 已知反应";
    if (!res.available) {
      els.kbDialogSub.textContent = "知识库未收录该酶";
      els.kbDialogBody.innerHTML =
        '<div class="kb-dialog-empty">知识库暂无 <strong>' +
        escapeHtml(gene) +
        "</strong> 的已知反应配对（数据库未收录不代表该酶没有催化功能）。</div>";
      els.kbLoadMore.hidden = true;
      els.kbDialogNote.textContent = res.note || "";
      return;
    }

    var items = res.items || [];
    var sub = "共 " + res.total + " 条已知反应";
    if (res.matches_query_total > 0) {
      sub += "；其中 " + res.matches_query_total + " 条含查询分子，已优先显示";
    }
    els.kbDialogSub.textContent = sub;

    var html = items
      .map(function (item) {
        var badges =
          '<span class="kb-react-id">' +
          escapeHtml(item.display_id || item.id || "") +
          '</span><span class="kb-react-source">' +
          escapeHtml(item.source || "") +
          "</span>";
        if (item.matches_query) {
          badges +=
            '<span class="kb-item-badge">含查询分子 · 作为' +
            (item.query_side === "products" ? "产物" : "底物") +
            "</span>";
        }
        var pmid =
          item.pmids && item.pmids.length
            ? '<span class="kb-react-pmid">PMID ' +
              escapeHtml(item.pmids.slice(0, 3).join(", ")) +
              (item.pmids.length > 3 ? " 等" : "") +
              "</span>"
            : "";
        var subSplit = splitKbMolsForEquation(item.substrates);
        var prodSplit = splitKbMolsForEquation(item.products);
        var eq =
          '<div class="kb-equation">' +
          '<div class="kb-eq-side"><div class="kb-eq-side-label">底物</div><div class="kb-mols">' +
          kbMolsHtml(subSplit.primary, kbState.querySvg, queryTag) +
          "</div></div>" +
          '<div class="kb-eq-arrow" aria-hidden="true">→</div>' +
          '<div class="kb-eq-side"><div class="kb-eq-side-label">产物</div><div class="kb-mols">' +
          kbMolsHtml(prodSplit.primary, kbState.querySvg, queryTag) +
          "</div></div></div>";
        var cofLine = kbCofactorChipsHtml(subSplit.cofactors.concat(prodSplit.cofactors));
        return (
          '<div class="kb-reaction-item"><div class="kb-react-head"><div class="kb-rxn-badges">' +
          badges +
          "</div>" +
          pmid +
          "</div>" +
          eq +
          cofLine +
          "</div>"
        );
      })
      .join("");

    if (!items.length) {
      if (append) {
        /* nothing more to append */
      } else {
        els.kbDialogBody.innerHTML = '<div class="kb-dialog-empty">该酶没有更多已知反应记录。</div>';
      }
    } else if (append) {
      els.kbDialogBody.insertAdjacentHTML("beforeend", html);
    } else {
      els.kbDialogBody.innerHTML = html;
    }

    kbState.offset = Number(res.offset || 0) + items.length;
    els.kbLoadMore.hidden = !res.has_more;
    els.kbLoadMore.disabled = false;
    els.kbLoadMore.textContent = "加载更多";
    els.kbDialogNote.textContent = res.note || "";
  }

  /* ---------------------------------------------------------------------- */
  /* Exports                                                                */
  /* ---------------------------------------------------------------------- */
  function exportBaseName() {
    var r = state.result;
    var key = (r.molecule && r.molecule.inchikey ? r.molecule.inchikey.split("-")[0] : "molecule");
    return "BondProvenance_" + r.role + "_" + key;
  }

  function csvEscape(value) {
    var s = String(value == null ? "" : value);
    if (/[",\n\r]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
    return s;
  }

  async function exportResult(kind) {
    var r = state.result;
    if (!r) {
      toast("请先运行一次预测，再导出结果。", "error");
      return;
    }
    var base = exportBaseName();

    if (kind === "json") {
      var payload = Object.assign({}, r, {
        exported_at: new Date().toISOString(),
        website: "BondProvenance Web"
      });
      downloadBlob(
        new Blob([JSON.stringify(payload, null, 2)], { type: "application/json;charset=utf-8" }),
        base + "_result.json"
      );
      toast("已导出结果 JSON");
      return;
    }

    if (kind === "csv") {
      var header = ["rank", "gene", "score", "relative_strength_pct", "role", "query_smiles", "inchikey", "formula"];
      var lines = [header.join(",")];
      r.top_k.forEach(function (item) {
        lines.push(
          [
            item.rank,
            item.gene,
            formatScore(item.score),
            Math.round(Number(item.bar_pct)),
            r.role,
            r.smiles,
            r.molecule.inchikey || "",
            r.molecule.formula || ""
          ]
            .map(csvEscape)
            .join(",")
        );
      });
      downloadBlob(
        new Blob(["\uFEFF" + lines.join("\r\n") + "\r\n"], { type: "text/csv;charset=utf-8" }),
        base + "_topk.csv"
      );
      toast("已导出结果 CSV");
      return;
    }

    if (kind === "svg") {
      var svgText = '<?xml version="1.0" encoding="UTF-8"?>\n' + r.structure_svg + "\n";
      downloadBlob(new Blob([svgText], { type: "image/svg+xml;charset=utf-8" }), base + "_structure.svg");
      toast("已下载结构图 SVG");
      return;
    }

    if (kind === "png") {
      await exportPng(r, base);
      return;
    }
  }

  async function exportPng(r, base) {
    var url = null;
    try {
      var svgText = '<?xml version="1.0" encoding="UTF-8"?>\n' + r.structure_svg;
      var svgBlob = new Blob([svgText], { type: "image/svg+xml;charset=utf-8" });
      url = URL.createObjectURL(svgBlob);
      var img = new Image();
      await new Promise(function (resolve, reject) {
        img.onload = resolve;
        img.onerror = function () {
          reject(new Error("SVG 渲染失败"));
        };
        img.src = url;
      });
      var w = img.naturalWidth || 720;
      var h = img.naturalHeight || 420;
      var scale = 2;
      var canvas = document.createElement("canvas");
      canvas.width = w * scale;
      canvas.height = h * scale;
      var ctx = canvas.getContext("2d");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      var blob = await new Promise(function (resolve) {
        canvas.toBlob(resolve, "image/png");
      });
      if (!blob) throw new Error("PNG 生成失败");
      downloadBlob(blob, base + "_structure.png");
      toast("已下载结构图 PNG");
    } catch (err) {
      toast("PNG 导出失败：" + (err.message || "未知错误"), "error");
    } finally {
      if (url) URL.revokeObjectURL(url);
    }
  }

  /* ---------------------------------------------------------------------- */
  /* Health + events + bootstrap                                            */
  /* ---------------------------------------------------------------------- */
  function onlineStatusText() {
    return "模型在线";
  }

  async function checkHealth() {
    try {
      var res = await fetch("/health", { cache: "no-store" });
      var data = null;
      try {
        data = await res.json();
      } catch (err) {
        data = null;
      }
      if (!res.ok) throw new Error((data && data.detail) || "HTTP " + res.status);
      state.modelReady = true;
      state.modelInfo = data;
      els.statusPill.classList.remove("is-loading", "err");
      els.statusPill.classList.add("ok");
      els.statusText.textContent = onlineStatusText(data);
    } catch (err) {
      state.modelReady = false;
      els.statusPill.classList.remove("ok", "is-loading");
      els.statusPill.classList.add("err");
      els.statusText.textContent = "模型离线，自动重试";
      clearTimeout(stateExtra.healthTimer);
      stateExtra.healthTimer = setTimeout(checkHealth, 6000);
    }
  }

  function bindEvents() {
    els.btnClear.addEventListener("click", clearAll);

    els.btnApplySmiles.addEventListener("click", function () {
      applySmilesFromInput();
    });

    els.smilesInput.addEventListener("input", function () {
      var value = (els.smilesInput.value || "").trim();
      state.inputDirty = value !== state.currentSmiles;
      els.btnApplySmiles.classList.toggle("is-attention", state.inputDirty);
      els.smilesInput.classList.remove("is-invalid");
      hideFieldError();
    });

    els.smilesInput.addEventListener("keydown", function (evt) {
      if (evt.key === "Enter") {
        evt.preventDefault();
        applySmilesFromInput();
      }
    });

    els.btnCopySmiles.addEventListener("click", async function () {
      var text = (els.smilesInput.value || state.currentSmiles || "").trim();
      if (!text) {
        toast("当前没有可复制的 SMILES。", "error");
        return;
      }
      var ok = await copyText(text);
      toast(ok ? "已复制 SMILES" : "复制失败，请手动选择文本复制", ok ? "info" : "error");
    });

    els.roleButtons.forEach(function (btn, index) {
      btn.addEventListener("click", function () {
        setRole(btn.dataset.role);
      });
      btn.addEventListener("keydown", function (evt) {
        if (evt.key === "ArrowLeft" || evt.key === "ArrowUp" || evt.key === "ArrowRight" || evt.key === "ArrowDown") {
          evt.preventDefault();
          var dir = evt.key === "ArrowLeft" || evt.key === "ArrowUp" ? -1 : 1;
          var next = els.roleButtons[(index + dir + els.roleButtons.length) % els.roleButtons.length];
          setRole(next.dataset.role);
          next.focus();
        }
      });
    });

    els.topK.addEventListener("change", updateStale);
    els.btnPredict.addEventListener("click", runPrediction);

    els.exportButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        exportResult(btn.dataset.export);
      });
    });

    if (els.kbClose) {
      els.kbClose.addEventListener("click", function () {
        if (els.kbDialog) els.kbDialog.close();
      });
    }
    if (els.kbLoadMore) {
      els.kbLoadMore.addEventListener("click", function () {
        if (state.kb.gene) openEnzymeKb(state.kb.gene, true);
      });
    }
    if (els.kbDialog) {
      els.kbDialog.addEventListener("click", function (evt) {
        if (evt.target === els.kbDialog) els.kbDialog.close();
      });
      els.kbDialog.addEventListener("close", function () {
        state.kb.token++;
        state.kb.loading = false;
      });
    }

    var resizeTimer = null;
    window.addEventListener("resize", function () {
      if (state.modelReady && state.modelInfo) {
        els.statusText.textContent = onlineStatusText(state.modelInfo);
      }
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () {
        if (!stateExtra.jsme || !els.jsmeContainer) return;
        var width = Math.max(280, Math.floor(els.jsmeContainer.clientWidth || 0));
        if (Math.abs(width - stateExtra.jsmeWidth) < 24) return;
        var height = window.innerWidth < 560 ? 360 : 410;
        try {
          stateExtra.jsme.setSize(width + "px", height + "px");
          stateExtra.jsmeWidth = width;
        } catch (err) {
          console.warn("JSME resize failed", err);
        }
      }, 180);
    });
  }

  function init() {
    if (stateExtra.initialised) return;
    stateExtra.initialised = true;
    cacheEls();
    renderExampleChips();
    bindEvents();
    setRole("downstream");

    els.smilesInput.value = INITIAL_SMILES;
    refreshExampleActiveByCanonical(EXAMPLES[0].canonical);
    checkHealth();

    if (window.__jsmeReady) initJsme();

    // If the editor never appears, keep the site usable through SMILES paste.
    setTimeout(function () {
      if (!stateExtra.jsme && !window.__jsmeReady) {
        var container = $("jsme_container");
        if (container && !container.querySelector(".editor-fallback")) {
          editorFallback("结构编辑器加载时间较长或加载失败。");
        }
      }
    }, 12000);
  }

  // Called by the inline jsmeOnLoad() hook once JSME has finished loading.
  window.initJsmeEditor = function () {
    if (!els.jsmeContainer) cacheEls();
    initJsme();
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
