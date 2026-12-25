/* استوديو FLUX : واجهة */
(function () {
  "use strict";

  var state = {
    catalog: null,
    jobs: [],
    image: { model: null, size: "square_hd", count: 1 },
    video: { model: null, duration: "8s", resolution: "720p", aspect: "16:9", audio: true },
    busyImage: false,
    busyVideo: false,
    confirm: null,
    pollTimers: {}
  };

  var $ = function (id) { return document.getElementById(id); };
  var el = function (tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  };

  /* ------------------------------------------------------------ helpers */

  var LRI = "\u2066";
  var PDI = "\u2069";

  /* Wrap Latin/number runs so they keep their order inside an RTL sentence. */
  function iso(text) { return LRI + String(text) + PDI; }

  function money(value) {
    var number = Number(value);
    if (!isFinite(number)) { return "-"; }
    var text = number.toFixed(4);
    if (text.indexOf(".") >= 0) {
      text = text.replace(/0+$/, "").replace(/\.$/, "");
    }
    var decimals = (text.split(".")[1] || "").length;
    if (decimals < 2) { text = number.toFixed(2); }
    return iso("$" + text);
  }

  function seconds(value) {
    var number = Math.round(Number(value) || 0);
    if (number < 60) { return number + " ث"; }
    var minutes = Math.floor(number / 60);
    var rest = number % 60;
    return minutes + ":" + (rest < 10 ? "0" : "") + rest;
  }

  function api(path, options) {
    var opts = options || {};
    var init = { method: opts.method || "GET", headers: {}, credentials: "same-origin" };
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    return fetch(path, init).then(function (response) {
      if (response.status === 401 && path !== "/api/login") {
        window.location.href = "/login";
        return Promise.reject(new Error("not_authed"));
      }
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) {
          var error = new Error((data.error && data.error.message) || "حصل خطأ غير متوقع.");
          error.code = (data.error && data.error.code) || "unexpected";
          error.status = response.status;
          throw error;
        }
        return data;
      });
    });
  }

  var toastTimer = null;
  function toast(message) {
    var node = $("toast");
    node.textContent = message;
    node.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { node.classList.add("hidden"); }, 4200);
  }

  function busy(button, on) {
    if (!button) { return; }
    button.classList.toggle("busy", !!on);
    button.disabled = !!on;
  }

  /* ------------------------------------------------------------ theme */

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("flux-theme", theme); } catch (e) {}
  }

  function initTheme() {
    var saved = null;
    try { saved = localStorage.getItem("flux-theme"); } catch (e) {}
    if (!saved) {
      saved = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark" : "light";
    }
    applyTheme(saved);
  }

  /* ------------------------------------------------------------ tabs */

  function showTab(name) {
    var images = name === "images";
    $("tabImages").classList.toggle("selected", images);
    $("tabVideo").classList.toggle("selected", !images);
    $("tabImages").setAttribute("aria-selected", images ? "true" : "false");
    $("tabVideo").setAttribute("aria-selected", images ? "false" : "true");
    $("panelImages").classList.toggle("hidden", !images);
    $("panelVideo").classList.toggle("hidden", images);
    $("galleryCardImages").classList.toggle("hidden", !images);
    $("galleryCardVideo").classList.toggle("hidden", images);
    $("footbarImages").classList.toggle("hidden", !images);
    $("footbarVideo").classList.toggle("hidden", images);
    try { localStorage.setItem("flux-tab", name); } catch (e) {}
  }

  /* ------------------------------------------------------------ catalog */

  function renderImageModels() {
    var host = $("modelList");
    host.innerHTML = "";
    state.catalog.image_models.forEach(function (model) {
      var card = el("label", "model-card");
      var input = el("input");
      input.type = "radio";
      input.name = "image-model";
      input.value = model.id;
      input.checked = model.id === state.image.model;
      input.addEventListener("change", function () {
        state.image.model = model.id;
        renderImageModels();
        updateImageCost();
      });
      var left = el("div");
      var name = el("div", "model-name");
      name.appendChild(el("span", null, model.label));
      if (model.tag) { name.appendChild(el("span", "model-tag", model.tag)); }
      left.appendChild(name);
      left.appendChild(el("div", "model-note", model.note));
      var price = el("div", "model-price");
      price.appendChild(el("span", "amount", "$" + model.price_per_mp.toFixed(3)));
      price.appendChild(el("span", "unit", "لكل ميجابكسل"));
      card.appendChild(input);
      card.appendChild(left);
      card.appendChild(price);
      if (input.checked) { card.classList.add("selected"); }
      host.appendChild(card);
    });
  }

  function renderSizes() {
    var host = $("sizeList");
    host.innerHTML = "";
    state.catalog.sizes.forEach(function (size) {
      var card = el("label", "size-card");
      var input = el("input");
      input.type = "radio";
      input.name = "image-size";
      input.value = size.key;
      input.checked = size.key === state.image.size;
      input.addEventListener("change", function () {
        state.image.size = size.key;
        renderSizes();
        updateImageCost();
      });
      var ratio = size.width / size.height;
      var box = el("span", "ratio-box");
      if (ratio >= 1) { box.style.width = "26px"; box.style.height = Math.round(26 / ratio) + "px"; }
      else { box.style.height = "26px"; box.style.width = Math.round(26 * ratio) + "px"; }
      card.appendChild(input);
      card.appendChild(box);
      card.appendChild(el("span", "size-name", size.ar));
      card.appendChild(el("span", "size-dims", size.width + "×" + size.height));
      if (input.checked) { card.classList.add("selected"); }
      host.appendChild(card);
    });
    var current = state.catalog.sizes.filter(function (s) { return s.key === state.image.size; })[0];
    $("sizeHint").textContent = current ? (current.ratio + " · " + current.width + "×" + current.height) : "";
  }

  function renderCounts() {
    var host = $("countList");
    host.innerHTML = "";
    for (var count = 1; count <= state.catalog.max_images; count += 1) {
      (function (value) {
        var item = el("label", "seg-item");
        var input = el("input");
        input.type = "radio";
        input.name = "image-count";
        input.value = String(value);
        input.checked = value === state.image.count;
        input.addEventListener("change", function () {
          state.image.count = value;
          renderCounts();
          updateImageCost();
        });
        item.appendChild(input);
        item.appendChild(document.createTextNode(String(value)));
        if (input.checked) { item.classList.add("selected"); }
        host.appendChild(item);
      })(count);
    }
  }

  function seg(hostId, name, values, selected, onPick, labelOf) {
    var host = $(hostId);
    host.innerHTML = "";
    values.forEach(function (value) {
      var item = el("label", "seg-item");
      var input = el("input");
      input.type = "radio";
      input.name = name;
      input.value = value;
      input.checked = value === selected;
      input.addEventListener("change", function () { onPick(value); });
      item.appendChild(input);
      item.appendChild(document.createTextNode(labelOf ? labelOf(value) : value));
      if (input.checked) { item.classList.add("selected"); }
      host.appendChild(item);
    });
  }

  /* ------------------------------------------------------------ image cost */

  function imageCost() {
    var model = state.catalog.image_models.filter(function (m) { return m.id === state.image.model; })[0];
    var size = state.catalog.sizes.filter(function (s) { return s.key === state.image.size; })[0];
    if (!model || !size) { return null; }
    var mp = (size.width * size.height) / 1000000;
    var perImage = model.price_per_mp * mp;
    return {
      perImage: perImage,
      total: perImage * state.image.count,
      megapixels: mp,
      rate: model.price_per_mp,
      count: state.image.count
    };
  }

  function updateImageCost() {
    var cost = imageCost();
    if (!cost) { return; }
    $("costValue").textContent = money(cost.total);
    $("costDetail").textContent = money(cost.perImage) + " للصورة × " + cost.count +
      " · " + cost.megapixels.toFixed(2) + " ميجابكسل";
  }

  /* ------------------------------------------------------------ stage */

  function setImageStage(which) {
    ["stageIdle", "stageProgress", "stageError", "stageResult"].forEach(function (id) {
      $(id).classList.toggle("hidden", id !== which);
    });
    document.querySelector("#panelImages .stage").classList.toggle("has-result", which === "stageResult");
  }

  function setVideoStage(which) {
    ["vStageIdle", "vStageProgress", "vStageError", "vStageResult"].forEach(function (id) {
      $(id).classList.toggle("hidden", id !== which);
    });
    document.querySelector("#panelVideo .stage").classList.toggle("has-result", which === "vStageResult");
  }

  function showError(prefix, title, message, retry) {
    var isVideo = prefix === "v";
    $(prefix === "v" ? "vErrTitle" : "errTitle").textContent = title;
    $(prefix === "v" ? "vErrMsg" : "errMsg").textContent = message;
    if (isVideo) { setVideoStage("vStageError"); } else { setImageStage("stageError"); }
    var button = $(prefix === "v" ? "vErrRetry" : "errRetry");
    button.onclick = retry || null;
  }

  function errorTitle(code, kind) {
    var map = {
      bad_key: "مفتاح fal مش مقبول",
      no_credits: "رصيد fal خلص",
      forbidden: "مشكلة صلاحيات على fal",
      rate_limited: "طلبات كتير على fal",
      content_policy: "الوصف اترفض",
      bad_prompt: "الوصف مش مقبول",
      network: "مفيش نت",
      timeout: "خد وقت أطول من المتوقع",
      video_timeout: "الفيديو خد وقت طويل",
      download_failed: "مشكلة في تنزيل الملف",
      generation_failed: "fal وقف التوليد",
      server: "مشكلة مؤقتة في fal",
      busy: "في مهام كتير شغالة",
      no_key: "مفيش مفتاح",
      no_video_key: "مفيش مفتاح للفيديو",
      video_over_cap: "فوق الحد المسموح",
      bad_login: "كلمة السر غلط"
    };
    if (map[code]) { return map[code]; }
    return kind === "video" ? "مشكلة في الفيديو" : "حصلت مشكلة";
  }

  /* ------------------------------------------------------------ progress */

  function progressText(job) {
    var progress = job.progress || {};
    var stage = progress.stage || job.status;
    var position = progress.queue_position;
    if (stage === "submitting") { return "بنبعت الطلب لـ fal…"; }
    if (stage === "queued") {
      if (position === null || position === undefined) { return "مستني دورك في طابور fal…"; }
      if (Number(position) === 0) { return "انت اللي بعده في الطابور."; }
      return "ترتيبك في الطابور: " + position;
    }
    if (stage === "running") {
      return job.kind === "video"
        ? "fal بيولّد الفيديو دلوقتي…"
        : "fal بيولّد الصور دلوقتي…";
    }
    if (stage === "downloading") { return "بننزّل الملفات ونحفظها…"; }
    if (stage === "done") { return "خلص."; }
    if (stage === "canceled") { return "المهمة اتلغت."; }
    return progress.message || "شغال…";
  }

  function renderProgress(job) {
    var video = job.kind === "video";
    var prefix = video ? "v" : "";
    if (video) { setVideoStage("vStageProgress"); } else { setImageStage("stageProgress"); }
    $(prefix ? "vProgressMsg" : "progressMsg").textContent = progressText(job);
    $(prefix ? "vProgressModel" : "progressModel").textContent = job.model_label || job.model || "";
    var elapsed = (job.progress && job.progress.elapsed) || 0;
    $(prefix ? "vProgressTime" : "progressTime").textContent = seconds(elapsed);
  }

  /* ------------------------------------------------------------ results */

  function resultItem(job, item, big) {
    var isVideo = (item.content_type || "").indexOf("video/") === 0;
    var wrap = el("div", "result-item" + (isVideo ? " is-video" : ""));
    var media;
    if (isVideo) {
      media = document.createElement("video");
      media.src = item.url + "#t=0.1";
      media.muted = true;
      media.playsInline = true;
      media.preload = "metadata";
    } else {
      media = document.createElement("img");
      media.src = item.url;
      media.alt = job.params && job.params.prompt ? job.params.prompt : "صورة مولدة";
      media.loading = "lazy";
    }
    wrap.appendChild(media);
    if (isVideo) {
      var badge = el("div", "play-badge");
      var circle = el("span");
      circle.innerHTML = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M9 6.5l9 5.5-9 5.5z"></path></svg>';
      badge.appendChild(circle);
      wrap.appendChild(badge);
    }
    var tag = el("div", "item-tag");
    tag.appendChild(el("span", "nm", (job.params && job.params.size) || (job.params && job.params.resolution) || ""));
    tag.appendChild(el("span", null, item.filename ? item.filename.split("-").slice(-1)[0] : ""));
    wrap.appendChild(tag);
    wrap.addEventListener("click", function () { openLightbox(job, item); });
    return wrap;
  }

  function renderResult(job) {
    var isVideo = job.kind === "video";
    var host = $(isVideo ? "vStageResult" : "stageResult");
    host.innerHTML = "";
    if (!job.results || !job.results.length) { return; }
    if (isVideo) {
      setVideoStage("vStageResult");
      var head = el("div", "result-head");
      head.appendChild(el("h2", null, "الفيديو جاهز"));
      var actions = el("div", "lightbox-actions");
      var open = el("a", "ghost-btn small", "نزّل الفيديو");
      open.href = job.results[0].download;
      open.setAttribute("download", "");
      actions.appendChild(open);
      head.appendChild(actions);
      host.appendChild(head);
      var frame = el("div", "video-frame");
      var player = document.createElement("video");
      player.src = job.results[0].url;
      player.controls = true;
      player.playsInline = true;
      frame.appendChild(player);
      host.appendChild(frame);
      var meta = el("p", "result-meta");
      meta.textContent = (job.model_label || "") + " · " + (job.params.duration || "") +
        " · " + (job.params.resolution || "") + " · " + money(job.cost && job.cost.total_usd);
      host.appendChild(meta);
      return;
    }
    setImageStage("stageResult");
    var top = el("div", "result-head");
    top.appendChild(el("h2", null, "الصور جاهزة"));
    var info = el("span", "result-meta");
    info.textContent = (job.model_label || "") + " · " + job.results.length + " صورة · " +
      money(job.cost && job.cost.total_usd);
    top.appendChild(info);
    host.appendChild(top);
    var grid = el("div", "result-grid");
    job.results.forEach(function (item) { grid.appendChild(resultItem(job, item, true)); });
    host.appendChild(grid);
  }

  /* ------------------------------------------------------------ polling */

  function replaceJob(job) {
    var found = false;
    state.jobs = state.jobs.map(function (existing) {
      if (existing.id === job.id) { found = true; return job; }
      return existing;
    });
    if (!found) { state.jobs.unshift(job); }
  }

  function stopPolling(jobId) {
    if (state.pollTimers[jobId]) {
      clearTimeout(state.pollTimers[jobId]);
      delete state.pollTimers[jobId];
    }
  }

  function finishJob(job) {
    stopPolling(job.id);
    var isVideo = job.kind === "video";
    if (job.status === "done") {
      renderResult(job);
      renderGalleries();
      toast(isVideo ? "الفيديو خلص واتحفظ." : "الصور خلصت واتحفظت.");
      if (isVideo) { state.busyVideo = false; busy($("videoBtn"), false); }
      else { state.busyImage = false; busy($("genBtn"), false); }
      return;
    }
    if (job.status === "canceled") {
      if (isVideo) { state.busyVideo = false; busy($("videoBtn"), false); setVideoStage("vStageIdle"); }
      else { state.busyImage = false; busy($("genBtn"), false); setImageStage("stageIdle"); }
      toast("المهمة اتلغت.");
      renderGalleries();
      return;
    }
    var error = job.error || {};
    var retry = function () {
      if (isVideo) { openConfirm(); } else { submitImage(); }
    };
    showError(isVideo ? "v" : "", errorTitle(error.code, job.kind), error.message || "حصل خطأ.", retry);
    if (isVideo) { state.busyVideo = false; busy($("videoBtn"), false); }
    else { state.busyImage = false; busy($("genBtn"), false); }
    renderGalleries();
  }

  function watchJob(job) {
    stopPolling(job.id);
    renderProgress(job);
    var tick = function () {
      api("/api/jobs/" + job.id).then(function (data) {
        var current = data.job;
        replaceJob(current);
        if (current.status === "done" || current.status === "error" || current.status === "canceled") {
          finishJob(current);
          return;
        }
        renderProgress(current);
        state.pollTimers[job.id] = setTimeout(tick, 1200);
      }).catch(function (error) {
        stopPolling(job.id);
        if (error.code === "job_not_found") {
          showError(job.kind === "video" ? "v" : "", "المهمة مش موجودة", error.message);
        } else if (error.code !== "not_authed") {
          state.pollTimers[job.id] = setTimeout(tick, 2500);
        }
      });
    };
    state.pollTimers[job.id] = setTimeout(tick, 600);
  }

  /* ------------------------------------------------------------ images: run */

  function submitImage() {
    if (state.busyImage || !state.catalog) { return; }
    var prompt = $("prompt").value.trim();
    if (!prompt) {
      showError("", "اكتب الوصف", "اكتب وصف الصورة الأول، وبعدها اضغط «ولّد الصور».", null);
      $("prompt").focus();
      return;
    }
    state.busyImage = true;
    busy($("genBtn"), true);
    setImageStage("stageProgress");
    $("progressMsg").textContent = "بنبعت الطلب لـ fal…";
    api("/api/images", {
      method: "POST",
      body: {
        prompt: prompt,
        model: state.image.model,
        size: state.image.size,
        count: state.image.count
      }
    }).then(function (job) {
      replaceJob(job);
      watchJob(job);
    }).catch(function (error) {
      state.busyImage = false;
      busy($("genBtn"), false);
      if (error.code === "busy") {
        showError("", "استنى شوية", error.message, submitImage);
      } else {
        showError("", errorTitle(error.code, "image"), error.message, submitImage);
      }
    });
  }

  /* ------------------------------------------------------------ video: cost */

  function videoCost() {
    var model = state.catalog.video_models.filter(function (m) { return m.id === state.video.model; })[0];
    if (!model) { return null; }
    var rate = null;
    model.rates.forEach(function (row) {
      if (row.resolution === state.video.resolution && row.audio === state.video.audio) {
        rate = row.usd_per_second;
      }
    });
    if (rate === null) { return null; }
    var secondsValue = parseInt(state.video.duration, 10);
    return { rate: rate, total: rate * secondsValue, seconds: secondsValue };
  }

  function updateVideoCost() {
    var cost = videoCost();
    if (!cost) { return; }
    $("videoTotal").textContent = money(cost.total);
    $("videoCostDetail").textContent = money(cost.rate) + " للثانية × " + cost.seconds + " ثانية" +
      (state.video.audio ? " · بصوت" : " · من غير صوت");
    var cap = state.catalog ? state.catalog.max_video_cost_usd : null;
    var row = $("videoCostRow");
    if (cap && cost.total > cap + 1e-9) {
      row.classList.add("warn");
      $("videoCostDetail").textContent += " · فوق الحد المسموح (" + money(cap) + ")";
    } else {
      row.classList.remove("warn");
    }
  }

  function renderVideoModels() {
    var host = $("videoModelList");
    host.innerHTML = "";
    state.catalog.video_models.forEach(function (model) {
      var card = el("label", "model-card");
      var input = el("input");
      input.type = "radio";
      input.name = "video-model";
      input.value = model.id;
      input.checked = model.id === state.video.model;
      input.addEventListener("change", function () {
        state.video.model = model.id;
        renderVideoModels();
        updateVideoCost();
      });
      var left = el("div");
      var name = el("div", "model-name");
      name.appendChild(el("span", null, model.label));
      if (model.tag) { name.appendChild(el("span", "model-tag", model.tag)); }
      left.appendChild(name);
      left.appendChild(el("div", "model-note", model.note));
      var cheapest = model.rates.reduce(function (min, row) {
        return row.usd_per_second < min ? row.usd_per_second : min;
      }, 999);
      var price = el("div", "model-price");
      price.appendChild(el("span", "amount", "$" + cheapest.toFixed(2)));
      price.appendChild(el("span", "unit", "لكل ثانية"));
      card.appendChild(input);
      card.appendChild(left);
      card.appendChild(price);
      if (input.checked) { card.classList.add("selected"); }
      host.appendChild(card);
    });
  }

  /* ------------------------------------------------------------ video: confirm gate */

  function videoParams() {
    return {
      prompt: $("videoPrompt").value.trim(),
      model: state.video.model,
      duration: state.video.duration,
      resolution: state.video.resolution,
      aspect_ratio: state.video.aspect,
      audio: state.video.audio
    };
  }

  function closeConfirm() {
    $("confirmDialog").classList.add("hidden");
    state.confirm = null;
  }

  function openConfirm() {
    if (state.busyVideo || !state.catalog) { return; }
    var params = videoParams();
    if (!params.prompt) {
      showError("v", "اكتب الوصف", "اكتب وصف الفيديو الأول، وبعدها اضغط «شغّل الفيديو».", null);
      $("videoPrompt").focus();
      return;
    }
    var button = $("videoBtn");
    busy(button, true);
    $("confirmNote").textContent = "بنسأل fal عن السعر دلوقتي…";
    $("confirmTotal").textContent = "-";
    api("/api/video/quote", { method: "POST", body: params }).then(function (quote) {
      state.confirm = { quoteId: quote.quote_id, params: quote.params, cost: quote.cost };
      $("confirmModel").textContent = labelOfVideoModel(quote.params.model);
      $("confirmDuration").textContent = parseInt(quote.params.duration, 10) + " ثانية";
      $("confirmResolution").textContent = quote.params.resolution;
      $("confirmAudio").textContent = quote.params.audio ? "بصوت" : "من غير صوت";
      $("confirmAspect").textContent = quote.params.aspect_ratio;
      $("confirmPrompt").textContent = quote.params.prompt;
      $("confirmTotal").textContent = money(quote.cost.total_usd);
      $("confirmNote").textContent = money(quote.cost.per_second_usd) + " للثانية × " +
        quote.cost.seconds + " ثانية. الحد الأعلى المسموح للفيديو الواحد " +
        money(quote.max_cost_usd) + ". العرض ده صالح 5 دقايق.";
      $("confirmNote").classList.remove("warn");
      $("confirmDialog").classList.remove("hidden");
      busy(button, false);
    }).catch(function (error) {
      busy(button, false);
      if (error.code === "video_over_cap") {
        $("confirmNote").classList.add("warn");
      }
      showError("v", errorTitle(error.code, "video"), error.message, openConfirm);
    });
  }

  function labelOfVideoModel(id) {
    var model = state.catalog.video_models.filter(function (m) { return m.id === id; })[0];
    return model ? model.label : id;
  }

  function startVideo() {
    if (!state.confirm || state.busyVideo) { return; }
    var payload = {
      quote_id: state.confirm.quoteId,
      confirmed: true,
      prompt: state.confirm.params.prompt,
      model: state.confirm.params.model,
      duration: state.confirm.params.duration,
      resolution: state.confirm.params.resolution,
      aspect_ratio: state.confirm.params.aspect_ratio,
      audio: state.confirm.params.audio
    };
    state.busyVideo = true;
    busy($("videoBtn"), true);
    busy($("confirmStart"), true);
    api("/api/video", { method: "POST", body: payload }).then(function (job) {
      closeConfirm();
      busy($("confirmStart"), false);
      replaceJob(job);
      watchJob(job);
    }).catch(function (error) {
      state.busyVideo = false;
      busy($("videoBtn"), false);
      busy($("confirmStart"), false);
      closeConfirm();
      showError("v", errorTitle(error.code, "video"), error.message, openConfirm);
    });
  }

  /* ------------------------------------------------------------ galleries */

  function galleryNode(job) {
    var item = job.results[0];
    var isVideo = job.kind === "video";
    var node = el("div", "gallery-item" + (isVideo ? " is-video" : ""));
    var media;
    if (isVideo) {
      media = document.createElement("video");
      media.src = item.url + "#t=0.1";
      media.muted = true;
      media.playsInline = true;
      media.preload = "metadata";
    } else {
      media = document.createElement("img");
      media.src = item.url;
      media.alt = "صورة";
      media.loading = "lazy";
    }
    node.appendChild(media);
    node.title = (job.params && job.params.prompt) || "";
    node.addEventListener("click", function () { openLightbox(job, item); });
    return node;
  }

  function renderGalleries() {
    var images = state.jobs.filter(function (job) {
      return job.kind === "image" && job.results && job.results.length;
    });
    var videos = state.jobs.filter(function (job) {
      return job.kind === "video" && job.results && job.results.length;
    });

    var imageHost = $("gallery");
    imageHost.innerHTML = "";
    var imageCount = 0;
    images.slice(0, 24).forEach(function (job) {
      job.results.forEach(function (item) {
        if (imageCount >= 48) { return; }
        imageCount += 1;
        var node = el("div", "gallery-item");
        var img = document.createElement("img");
        img.src = item.url;
        img.alt = "صورة";
        img.loading = "lazy";
        node.appendChild(img);
        node.title = (job.params && job.params.prompt) || "";
        node.addEventListener("click", function () { openLightbox(job, item); });
        imageHost.appendChild(node);
      });
    });
    $("galleryCount").textContent = imageCount + " صورة";
    $("galleryEmpty").classList.toggle("hidden", imageCount > 0);

    var videoHost = $("vGallery");
    videoHost.innerHTML = "";
    videos.slice(0, 18).forEach(function (job) {
      videoHost.appendChild(galleryNode(job));
    });
    $("vGalleryCount").textContent = videos.length + " فيديو";
    $("vGalleryEmpty").classList.toggle("hidden", videos.length > 0);
  }

  /* ------------------------------------------------------------ lightbox */

  function openLightbox(job, item) {
    var isVideo = (item.content_type || "").indexOf("video/") === 0;
    var img = $("lightboxImg");
    var video = $("lightboxVideo");
    if (isVideo) {
      img.classList.add("hidden");
      img.removeAttribute("src");
      video.classList.remove("hidden");
      video.src = item.url;
    } else {
      video.classList.add("hidden");
      video.removeAttribute("src");
      img.classList.remove("hidden");
      img.src = item.url;
    }
    $("lightboxPrompt").textContent = (job.params && job.params.prompt) || "";
    $("lightboxDownload").href = item.download;
    $("lightbox").classList.remove("hidden");
  }

  function closeLightbox() {
    var video = $("lightboxVideo");
    video.pause();
    video.removeAttribute("src");
    video.classList.add("hidden");
    $("lightboxImg").removeAttribute("src");
    $("lightbox").classList.add("hidden");
  }

  /* ------------------------------------------------------------ init */

  function bindEvents() {
    $("tabImages").addEventListener("click", function () { showTab("images"); });
    $("tabVideo").addEventListener("click", function () { showTab("video"); });

    $("themeBtn").addEventListener("click", function () {
      var current = document.documentElement.getAttribute("data-theme");
      applyTheme(current === "dark" ? "light" : "dark");
    });

    $("logoutBtn").addEventListener("click", function () {
      busy($("logoutBtn"), true);
      api("/api/logout", { method: "POST", body: {} }).then(function () {
        window.location.href = "/login";
      }).catch(function () {
        window.location.href = "/login";
      });
    });

    $("genForm").addEventListener("submit", function (event) {
      event.preventDefault();
      submitImage();
    });

    $("videoForm").addEventListener("submit", function (event) {
      event.preventDefault();
      openConfirm();
    });

    $("prompt").addEventListener("input", function () {
      $("promptCount").textContent = $("prompt").value.length + " / " +
        (state.catalog ? state.catalog.max_prompt_chars : 5000);
    });

    $("videoPrompt").addEventListener("input", function () {
      $("videoPromptCount").textContent = $("videoPrompt").value.length + " / " +
        (state.catalog ? state.catalog.max_prompt_chars : 5000);
    });

    $("confirmStart").addEventListener("click", startVideo);
    $("confirmCancel").addEventListener("click", closeConfirm);
    $("confirmDialog").addEventListener("click", function (event) {
      if (event.target === $("confirmDialog")) { closeConfirm(); }
    });

    $("lightboxClose").addEventListener("click", closeLightbox);
    $("lightbox").addEventListener("click", function (event) {
      if (event.target === $("lightbox")) { closeLightbox(); }
    });

    document.addEventListener("keydown", function (event) {
      if (event.key !== "Escape") { return; }
      if (!$("lightbox").classList.contains("hidden")) { closeLightbox(); }
      else if (!$("confirmDialog").classList.contains("hidden")) { closeConfirm(); }
    });

    [$("openFolder"), $("openFolderVideo")].forEach(function (button) {
      button.addEventListener("click", function () {
        api("/api/open-folder", { method: "POST", body: {} }).then(function (data) {
          toast("فتحت المجلد: " + data.path);
        }).catch(function (error) {
          toast(error.message);
        });
      });
    });
  }

  function resume(jobs) {
    var active = jobs.filter(function (job) {
      return ["submitting", "queued", "running", "downloading"].indexOf(job.status) >= 0;
    });
    active.forEach(function (job) {
      if (job.kind === "video") {
        state.busyVideo = true;
        busy($("videoBtn"), true);
      } else {
        state.busyImage = true;
        busy($("genBtn"), true);
      }
      watchJob(job);
    });
    var finished = jobs.filter(function (job) { return job.status === "done"; });
    if (finished.length) {
      renderResult(finished[0]);
    }
  }

  function load() {
    api("/api/state").then(function (data) {
      state.catalog = data.catalog;
      state.catalog.max_video_cost_usd = data.limits.max_video_cost_usd;
      state.jobs = data.jobs || [];

      state.image.model = state.catalog.image_models[0].id;
      state.video.model = state.catalog.video_models[0].id;

      renderImageModels();
      renderSizes();
      renderCounts();
      updateImageCost();

      renderVideoModels();
      renderVideoSegs();

      $("videoAudio").checked = state.video.audio;
      updateVideoCost();
      renderGalleries();
      resume(state.jobs);

      if (data.output_dir) {
        $("outputPath").textContent = data.output_dir;
        $("outputPathVideo").textContent = data.output_dir;
      }

      var tab = null;
      try { tab = localStorage.getItem("flux-tab"); } catch (e) {}
      showTab(tab === "video" ? "video" : "images");
    }).catch(function (error) {
      if (error.code === "not_authed") { return; }
      showError("", "البرنامج مش راضي يفتح", error.message || "مقدرناش نقرا إعدادات البرنامج.");
    });
  }

  function renderVideoSegs() {
    seg("videoDuration", "video-duration", state.catalog.video_durations, state.video.duration,
      function (value) { state.video.duration = value; renderVideoSegs(); },
      function (value) { return parseInt(value, 10) + " ث"; });
    seg("videoResolution", "video-resolution", state.catalog.video_resolutions,
      state.video.resolution,
      function (value) { state.video.resolution = value; renderVideoSegs(); });
    seg("videoAspect", "video-aspect", state.catalog.video_aspects, state.video.aspect,
      function (value) { state.video.aspect = value; renderVideoSegs(); });
    updateVideoCost();
  }

  function start() {
    initTheme();
    bindEvents();
    $("videoAudio").addEventListener("change", function () {
      state.video.audio = $("videoAudio").checked;
      updateVideoCost();
    });
    load();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
