(async function () {
  'use strict';
  const envelope = JSON.parse(document.getElementById('review-data').textContent);
  const catalog = await ReviewData.decode(envelope);
  const $ = function (id) { return document.getElementById(id); };
  const colors = { blue: '#0071e3', teal: '#218579', orange: '#b96d24', gray: '#778491', ink: '#273443', pale: '#e5eaf0' };
  const state = { current: null, filtered: [], theta: 0, playing: false, speed: 1, point: '', component: 'y',
    scene: null, zoom: 1, pan: [0, 0], curve: [], profile: [], points: null, camPose: null, lastTime: 0, accumulator: 0, drawCount: 0 };
  const categoryNames = Array.from(new Set(catalog.cases.map(function (c) { return c.category; })));
  const tests = catalog.test_report || { tests: [], passed: 0, total: 0 };
  const fmt = function (v, digits) {
    if (v === null || v === undefined || !Number.isFinite(v)) return '—';
    const n = Math.abs(v) < 5e-10 ? 0 : v;
    return n.toLocaleString('zh-CN', { minimumFractionDigits: digits === undefined ? 2 : digits, maximumFractionDigits: digits === undefined ? 2 : digits });
  };
  const sci = function (v) {
    if (v === null || v === undefined || !Number.isFinite(v)) return '—';
    return v === 0 ? '0' : Math.abs(v) < .001 ? v.toExponential(2) : fmt(v, 3);
  };
  const displayAngle = function () {
    if (state.theta >= 0 && state.theta <= 360) return state.theta;
    return ((state.theta % 360) + 360) % 360;
  };
  const pointAdd = function (a, b) { return [a[0] + b[0], a[1] + b[1]]; };
  const pointScale = function (a, b) { return [a[0] * b, a[1] * b]; };
  const showError = function (err) {
    pause();
    $('fatal').textContent = '当前计算已停止：' + (err.code ? err.code + ' · ' : '') + err.message;
    $('fatal').hidden = false;
  };
  function option(select, value, label) {
    const el = document.createElement('option'); el.value = value; el.textContent = label; select.appendChild(el);
  }
  function textList(element, rows) {
    element.replaceChildren();
    rows.forEach(function (text) { const li = document.createElement('li'); li.textContent = text; element.appendChild(li); });
  }
  function tableRow(tbody, values) {
    const row = document.createElement('tr');
    values.forEach(function (value) { const td = document.createElement('td'); td.textContent = value; row.appendChild(td); });
    tbody.appendChild(row); return row;
  }
  function setPanel(name) {
    const audit = name === 'audit';
    $('explore-panel').hidden = audit; $('audit-panel').hidden = !audit;
    $('tab-audit').setAttribute('aria-pressed', String(audit));
    $('tab-explore').setAttribute('aria-pressed', String(!audit));
    if (audit) pause(); else {window.scrollTo(0,0);requestAnimationFrame(render);}
  }
  function filterCases(preferred) {
    const cat = $('category-select').value, query = $('case-search').value.trim().toLowerCase();
    state.filtered = catalog.cases.filter(function (c) {
      if (cat ? c.category !== cat : !c.primary) return false;
      return !query || [c.id, c.title, c.description, c.category].join(' ').toLowerCase().includes(query);
    });
    $('case-select').replaceChildren();
    state.filtered.forEach(function (c) { option($('case-select'), c.id, c.title); });
    const empty = state.filtered.length === 0;
    $('empty').hidden = !empty; $('case-body').hidden = empty;
    $('case-prev').disabled = empty; $('case-next').disabled = empty; $('case-select').disabled = empty;
    if (empty) { pause(); return; }
    const id = state.filtered.some(function (c) { return c.id === preferred; }) ? preferred : state.filtered[0].id;
    selectCase(id, false);
  }
  function selectCase(id, reveal) {
    const item = catalog.cases.find(function (c) { return c.id === id; });
    if (!item) throw new Error('未知案例：' + id);
    if (reveal !== false && !state.filtered.some(function (c) { return c.id === id; })) {
      $('category-select').value = item.primary ? '' : item.category;
      $('case-search').value = '';
      filterCases(id); setPanel('explore'); return;
    }
    pause(); state.current = item; state.theta = 0; state.point = item.default_point;
    state.component = item.default_component || (item.kind === 'cam' ? 's' : 'y');
    state.zoom = 1; state.pan = [0, 0]; state.profile = [];
    $('fatal').hidden = true; $('case-select').value = item.id;
    $('case-category').textContent = item.category; $('case-id').textContent = item.id;
    $('case-title').textContent = item.title; $('case-description').textContent = item.description;
    $('case-count').textContent = (state.filtered.findIndex(function (c) { return c.id === id; }) + 1) + ' / ' + state.filtered.length;
    $('case-prev').disabled = state.filtered.length < 2; $('case-next').disabled = state.filtered.length < 2;
    $('case-warning').hidden = item.primary;
    $('case-warning').textContent = item.playable === false ?
      '不连续行程反例：100° 和 200° 附近发生跳变。几何采样通过不代表连续运动；自动播放已关闭，可拖动角度检查两侧位置。' :
      '边界验证样例，用于检查同一算法在零行程或离散数据输入时的行为，不计入主要机构示例。';
    $('play').disabled = item.playable === false; $('reset').disabled = false;
    const isCam = item.kind === 'cam';
    $('brief').textContent = item.description;
    $('toggle-inverse').hidden = !isCam;
    if (!isCam) toggle('inverse',false);
    state.scene = isCam ? null : PlanarRenderer.assembly(item);
    $('canvas-grid').classList.toggle('cam-mode', isCam); $('inverse-wrap').hidden = !isCam;
    $('motion-heading').textContent = isCam ? '凸轮与从动件' : '构件与运动副';
    $('motion-caption').textContent = '平面机构 · ' + (isCam ? (item.config.direction === 'clockwise' ? '顺时针' : '逆时针') : '实时求解');
    $('legend').replaceChildren();
    const legend = isCam ? [
      ['#0071e3', '凸轮'], ['#778491', '尖顶从动件 / 导向'], ['#318667', 'R 转动 · P 移动'], ['#b96d24', '接触点 / 行程']
    ] : [['#778491', '机架 / 导轨']].concat(state.scene.bodies.map(function (body) {
      return [body.color, body.members.join('') + (body.drive ? ' · 输入' : body.rigid ? ' · 刚体' : '')];
    })).concat(state.scene.guides.length ? [['#a9b8c9', '独立滑块 / 套筒']] : []).concat([['#318667', 'R 转动 · P 移动'], ['#b96d24', '观察点']]);
    legend.forEach(function (entry) {
      const node = document.createElement('span'), swatch = document.createElement('i');
      swatch.className = 'swatch'; swatch.style.background = entry[0];
      node.append(swatch, document.createTextNode(entry[1])); $('legend').appendChild(node);
    });
    $('point-select').replaceChildren(); $('component-select').replaceChildren();
    if (isCam) {
      option($('point-select'), 'tip', '尖顶接触点');
      option($('component-select'), 's', '行程 s');
      option($('component-select'), 'y', '尖顶 y 坐标');
      option($('component-select'), 'x', '尖顶 x 坐标');
      state.point = 'tip'; state.profile = CamSolver.profile(item.config, .1);
      state.scene = PlanarRenderer.camAssembly(item.config, state.profile);
    } else {
      const p = LinkageSolver.solve(item.model, 0);
      const materials = new Set((item.presentation || {}).material_points || []);
      Object.keys(p).forEach(function (key) { option($('point-select'), key, key + (key in item.model.fixed ? ' · 固定点' : materials.has(key) ? ' · 材料点' : ' · 运动铰点')); });
      option($('component-select'), 'x', 'x 坐标'); option($('component-select'), 'y', 'y 坐标');
      if (!(state.point in p)) state.point = item.model.plan[item.model.plan.length - 1].out;
    }
    $('point-select').value = state.point; $('component-select').value = state.component;
    $('metric-x-label').textContent = isCam ? '行程 s / mm' : 'x / mm';
    $('metric-y-label').textContent = 'y / mm';
    textList($('focus-list'), item.focus || []);
    const steps = isCam ? [
      '由基圆半径和有符号偏距求导杆零位长度。',
      '在实际导杆上量取当前行程，得到尖顶位置。',
      '沿输入转向的反方向旋转整条导杆，求凸轮坐标系中的轮廓点。',
      '逐点构造轮廓，分别检查 0° 和 360° 端点；同步观察行程曲线。'
    ] : item.model.plan.map(function (s) {
      if (s.op === 'rotate') return '绕固定点 ' + s.origin + ' 旋转，定位输入点 ' + s.out + '。';
      if (s.op === 'circles') return '以 ' + s.p + '、' + s.q + ' 为圆心求交，在已确认分支上定位 ' + s.out + '。';
      if (s.op === 'rigid') return '由 ' + s.origin + ' → ' + s.known + ' 的方向恢复局部坐标，定位同一刚体上的 ' + s.out + ' 点。';
      if (s.op === 'circle_line') return '以 ' + s.p + ' 为圆心，与实际直线导轨求交，定位滑块 ' + s.out + '。';
      return '按已声明的正交投影关系定位辅助点 ' + s.out + '。';
    });
    textList($('step-list'), steps);
    populateParameters(item); populateEvidence(item); buildCurve();
    try { history.replaceState(null, '', '#' + encodeURIComponent(id)); } catch (_) {}
    render();
  }
  function populateParameters(item) {
    const body = $('parameter-table'); body.replaceChildren();
    if (item.kind === 'linkage') {
      (item.model.lengths || []).forEach(function (v) { tableRow(body, [v[0] + '–' + v[1], fmt(v[2], 3) + ' mm']); });
      (item.model.guides || []).forEach(function (g) {
        tableRow(body, ['滑块 ' + g.point, '轴向范围 [' + fmt(g.lo, 1) + ', ' + fmt(g.hi, 1) + '] mm；套筒长 ' + fmt(g.sleeve_length, 1) + ' mm']);
      });
      tableRow(body, ['运动杆宽', fmt(item.model.rod_width || 8, 1) + ' mm']);
      const display = item.presentation || {};
      (display.rigid_groups || []).forEach(function (group, index) { tableRow(body, ['刚体点组 ' + (index + 1), group.join('、')]); });
      if ((display.material_points || []).length) tableRow(body, ['非铰接材料点', display.material_points.join('、')]);
    } else {
      const c = item.config, law = c.law;
      tableRow(body, ['基圆半径 r₀', fmt(c.base_radius, 1) + ' mm']);
      tableRow(body, ['有符号偏距 e', fmt(c.offset, 1) + ' mm']);
      tableRow(body, ['转向', c.direction === 'clockwise' ? '顺时针' : '逆时针']);
      if (law.type === 'harmonic') {
        tableRow(body, ['升程', fmt(law.lift, 1) + ' mm']);
        tableRow(body, ['推 / 远休 / 回 / 近休', [law.rise, law.high_dwell, law.return, law.low_dwell].join('° / ') + '°']);
      } else tableRow(body, ['行程类型', law.type === 'zero' ? '零行程' : law.type === 'sampled' ? '721 点线性插值' : '不连续跳变反例']);
    }
    $('dimension-note').textContent = item.dimension_note || '本例使用声明的示例尺寸；没有从图片恢复真实加工尺寸。';
    $('source-note').textContent = '案例来源：' + item.source;
  }
  function populateEvidence(item) {
    const r = item.report;
    $('sample-count').textContent = (r.sample_count || r.samples || 0).toLocaleString('zh-CN') + ' 个';
    $('max-residual').textContent = sci(r.maximum_residual === undefined ? r.maximum_constraint_error : r.maximum_residual) + ' mm';
    $('closure-error').textContent = sci(r.closure_error) + ' mm';
    const margin = r.minimum_sampled_axial_margin;
    $('margin-row').hidden = margin === null || margin === undefined;
    $('guide-margin').textContent = fmt(margin, 3) + ' mm';
    $('live-row').hidden = item.kind === 'cam';
    $('case-proof-badge').classList.toggle('review', item.playable === false);
    $('case-proof-badge').textContent = item.playable === false ? '几何采样通过 · 连续性不成立' : item.continuous_proof ? '采样通过 · 附连续区间证明' : '0.1° 采样通过';
    $('scope-note').textContent = item.continuous_proof ?
      '本例另有 3,600 个闭区间的连续可达性与有限导轨接合证明。该结论只适用于这里的拓扑、分支和尺寸。' :
      item.kind === 'cam' ? '核验理想尖顶的规定接触几何；未由此证明连续平稳、力封闭、无干涉或可加工。' :
      '这里的结论是整周采样运动学与已声明的导轨接合检查；连续可达性需要另行证明。';
  }
  function buildCurve() {
    const item = state.current;
    state.curve = [];
    for (let a = 0; a <= 360; a++) {
      if (item.kind === 'cam') {
        const p = CamSolver.pose(item.config, a);
        state.curve.push({ theta: a, x: p.tip[0], y: p.tip[1], value: state.component === 's' ? p.stroke : p.tip[state.component === 'x' ? 0 : 1] });
      } else {
        const p = LinkageSolver.solve(item.model, a)[state.point];
        state.curve.push({ theta: a, x: p[0], y: p[1], value: p[state.component === 'x' ? 0 : 1] });
      }
    }
    const vals = state.curve.map(function (p) { return p.value; });
    const lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    $('curve-summary').textContent = '全周期范围 ' + fmt(lo) + ' ～ ' + fmt(hi) + ' mm · 极差 ' + fmt(hi - lo) + ' mm。点击曲线可定位输入角。';
  }
  function prepareCanvas(canvas) {
    const box = canvas.getBoundingClientRect(), ratio = Math.min(window.devicePixelRatio || 1, 3);
    const width = Math.max(1, box.width), height = Math.max(1, box.height);
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio);
    }
    const ctx = canvas.getContext('2d'); ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height); ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, width, height);
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.font = '16px -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif';
    return { ctx: ctx, width: width, height: height };
  }
  function viewport(canvas, bounds, independent) {
    const view = prepareCanvas(canvas), lo = bounds.min, hi = bounds.max;
    const dx = Math.max(20, hi[0] - lo[0]), dy = Math.max(20, hi[1] - lo[1]);
    const scale = Math.min((view.width - 84) / dx, (view.height - 90) / dy) * (independent ? 1 : state.zoom);
    const cx = (lo[0] + hi[0]) / 2, cy = (lo[1] + hi[1]) / 2;
    const ox = view.width / 2 + (independent ? 0 : state.pan[0]), oy = view.height / 2 + 8 + (independent ? 0 : state.pan[1]);
    view.scale = Math.max(.001, scale);
    view.to = function (p) { return [ox + (p[0] - cx) * view.scale, oy - (p[1] - cy) * view.scale]; };
    view.from = function (x, y) { return [cx + (x - ox) / view.scale, cy - (y - oy) / view.scale]; };
    return view;
  }
  function line(view, a, b, color, width, dash) {
    const ctx = view.ctx, p = view.to(a), q = view.to(b);
    ctx.beginPath(); ctx.setLineDash(dash || []); ctx.strokeStyle = color; ctx.lineWidth = width || 1.5;
    ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke(); ctx.setLineDash([]);
  }
  function path(view, points, color, width, fill, close, dash) {
    if (!points.length) return;
    const ctx = view.ctx; ctx.beginPath(); ctx.setLineDash(dash || []);
    points.forEach(function (p, i) { const q = view.to(p); if (i) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]); });
    if (close) ctx.closePath();
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    if (color) { ctx.strokeStyle = color; ctx.lineWidth = width || 1.5; ctx.stroke(); }
    ctx.setLineDash([]);
  }
  function circle(view, p, radius, color, width, fill, dash) {
    const ctx = view.ctx, q = view.to(p); ctx.beginPath(); ctx.setLineDash(dash || []);
    ctx.arc(q[0], q[1], radius * view.scale, 0, Math.PI * 2);
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    if (color) { ctx.strokeStyle = color; ctx.lineWidth = width || 1.5; ctx.stroke(); }
    ctx.setLineDash([]);
  }
  function dot(view, p, color, radius) {
    const q = view.to(p), ctx = view.ctx; ctx.beginPath(); ctx.arc(q[0], q[1], radius || 4, 0, Math.PI * 2);
    ctx.fillStyle = '#fff'; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = color || colors.ink; ctx.stroke();
  }
  function grid(view) {
    if (!$('show-grid').checked) return;
    const a = view.from(0, view.height), b = view.from(view.width, 0);
    const desired = 65 / view.scale, power = Math.pow(10, Math.floor(Math.log10(desired)));
    const factor = desired / power, step = (factor < 2 ? 2 : factor < 5 ? 5 : 10) * power;
    for (let x = Math.ceil(a[0] / step) * step; x < b[0]; x += step) line(view, [x, a[1]], [x, b[1]], Math.abs(x) < 1e-9 ? '#d0d9e3' : '#edf0f4', 1);
    for (let y = Math.ceil(a[1] / step) * step; y < b[1]; y += step) line(view, [a[0], y], [b[0], y], Math.abs(y) < 1e-9 ? '#d0d9e3' : '#edf0f4', 1);
  }
  function pointLabels(view, points) {
    if (!$('show-labels').checked) return;
    const ctx = view.ctx, boxes = [], candidates = [[11, -12], [11, 23], [-24, -12], [-24, 23], [0, -27], [0, 40]];
    const coords = Object.values(points).map(view.to);
    Object.keys(points).forEach(function (name) {
      const q = view.to(points[name]), width = ctx.measureText(name).width;
      let best = null, bestScore = Infinity;
      candidates.forEach(function (offset) {
        const x = Math.max(8, Math.min(view.width - width - 8, q[0] + offset[0]));
        const y = Math.max(56, Math.min(view.height - 12, q[1] + offset[1]));
        const rect = [x - 3, y - 16, x + width + 3, y + 3];
        let score = 0;
        boxes.forEach(function (r) { if (rect[0] < r[2] && rect[2] > r[0] && rect[1] < r[3] && rect[3] > r[1]) score += 100; });
        coords.forEach(function (r) { if (r[0] > rect[0] - 4 && r[0] < rect[2] + 4 && r[1] > rect[1] - 4 && r[1] < rect[3] + 4) score += 20; });
        score += Math.abs(offset[0]) * .01 + Math.abs(offset[1]) * .01;
        if (score < bestScore) { bestScore = score; best = [x, y, rect]; }
      });
      boxes.push(best[2]); ctx.strokeStyle = 'rgba(255,255,255,.94)'; ctx.lineWidth = 5; ctx.strokeText(name, best[0], best[1]);
      ctx.fillStyle = name === state.point ? colors.orange : colors.ink; ctx.fillText(name, best[0], best[1]);
    });
  }
  function sceneOptions() {
    return {zoom: state.zoom, pan: state.pan, point: state.point,
      trace: $('show-trace').checked, guides: $('show-guides').checked,
      grid: $('show-grid').checked, joints: $('show-joints').checked,
      guideFrame: LinkageSolver.guideFrame, camAssembly: state.current.kind === 'cam' ? state.scene : null};
  }
  function drawLinkage() {
    const result = PlanarRenderer.drawLinkage($('motion-canvas'), state.current, state.points, state.curve, sceneOptions(), state.scene);
    const point = result.labels[state.point];
    if (point) {
      const q = result.view.to(point), ctx = result.view.ctx;
      ctx.beginPath(); ctx.arc(q[0], q[1], 10, 0, Math.PI * 2); ctx.lineWidth = 1.5; ctx.strokeStyle = '#bf873c'; ctx.stroke();
      ctx.beginPath(); ctx.arc(q[0], q[1], 2.8, 0, Math.PI * 2); ctx.fillStyle = '#bf873c'; ctx.fill();
    }
    pointLabels(result.view, result.labels);
  }
  function drawCam() {
    const item = state.current, c = item.config, pose = state.camPose;
    const radius = Math.max.apply(null, state.profile.map(function (p) { return Math.hypot(p[0], p[1]); }));
    const angle = (c.direction === 'clockwise' ? -1 : 1) * displayAngle() * Math.PI / 180;
    if ($('motion-canvas').clientWidth) {
    const result = PlanarRenderer.drawCam($('motion-canvas'), item, pose, state.profile, angle, sceneOptions());
    pointLabels(result.view, result.labels);
    }
    if (!$('inverse-canvas').clientWidth) return;
    const e = c.offset;
    const inverse = viewport($('inverse-canvas'), { min: [-radius - 12, -radius - 12], max: [radius + 12, radius + 12] }, true);
    grid(inverse);
    path(inverse, state.profile, '#d8e0e7', 1.5, null, true);
    circle(inverse, [0, 0], c.base_radius, '#90a2b0', 1.4, null, [6, 5]);
    if (Math.abs(e) > 0 && $('show-guides').checked) circle(inverse, [0, 0], Math.abs(e), '#a5c9c3', 1.3, null, [3, 4]);
    if ($('show-trace').checked) {
      const count = Math.max(1, Math.floor(displayAngle() / .1) + 1);
      const trail = state.profile.slice(0, count); trail.push(pose.profile);
      path(inverse, trail, colors.blue, 2.4);
    }
    if ($('show-guides').checked) {
      const length = radius * 1.24;
      line(inverse, pointAdd(pose.foot, pointScale(pose.axis, -length)), pointAdd(pose.foot, pointScale(pose.axis, length)), '#8bb3c9', 1.5, [5, 4]);
      line(inverse, [0, 0], pose.foot, '#7ca79f', 1.4, [3, 4]);
      line(inverse, pose.foot, pose.zero, colors.teal, 2.6);
      line(inverse, pose.zero, pose.profile, colors.orange, 3.6);
      dot(inverse, pose.zero, colors.teal, 3.8);
    }
    dot(inverse, pose.profile, colors.orange, 4.7); dot(inverse, [0, 0], colors.ink, 3.7);
    pointLabels(inverse, { O: [0, 0], Q: pose.profile });
  }
  function drawCurve() {
    const view = prepareCanvas($('curve-canvas')), ctx = view.ctx;
    const left = 48, right = 17, top = 19, bottom = 35;
    const width = view.width - left - right, height = view.height - top - bottom;
    const values = state.curve.map(function (r) { return r.value; });
    let lo = Math.min.apply(null, values), hi = Math.max.apply(null, values);
    const pad = Math.max((hi - lo) * .12, .5); lo -= pad; hi += pad;
    const to = function (x, y) { return [left + x / 360 * width, top + (hi - y) / (hi - lo) * height]; };
    ctx.font = '14px -apple-system,"Microsoft YaHei",sans-serif';
    for (let k = 0; k <= 2; k++) {
      const val = lo + (hi - lo) * k / 2, q = to(0, val);
      ctx.strokeStyle = '#edf0f4'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(left, q[1]); ctx.lineTo(left + width, q[1]); ctx.stroke();
      ctx.fillStyle = '#65656d'; ctx.textAlign = 'right'; ctx.fillText(fmt(val, Math.abs(hi - lo) < 5 ? 1 : 0), left - 7, q[1] + 5);
    }
    [0, 180, 360].forEach(function (a) { ctx.fillStyle = '#65656d'; ctx.textAlign = 'center'; ctx.fillText(a + '°', to(a, lo)[0], view.height - 10); });
    ctx.textAlign = 'left'; ctx.strokeStyle = colors.teal; ctx.lineWidth = 2; ctx.beginPath();
    state.curve.forEach(function (r, i) { const q = to(r.theta, r.value); if (i) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]); }); ctx.stroke();
    const a = displayAngle(), val = state.current.kind === 'cam' ? (state.component === 's' ? state.camPose.stroke : state.camPose.tip[state.component === 'x' ? 0 : 1]) : state.points[state.point][state.component === 'x' ? 0 : 1];
    const q = to(a, val); ctx.strokeStyle = '#9bbfe6'; ctx.setLineDash([4, 4]); ctx.beginPath(); ctx.moveTo(q[0], top); ctx.lineTo(q[0], top + height); ctx.stroke(); ctx.setLineDash([]);
    ctx.beginPath(); ctx.arc(q[0], q[1], 4.5, 0, Math.PI * 2); ctx.fillStyle = colors.blue; ctx.fill();
  }
  function render() {
    if (!state.current || $('explore-panel').hidden || $('case-body').hidden) return;
    try {
      if (state.current.kind === 'linkage') {
        state.points = LinkageSolver.solve(state.current.model, state.theta);
        const result = LinkageSolver.checkPose(state.current.model, state.points);
        if (result.maximumResidual > 1e-8) throw new Error('当前姿态约束残差超限');
        $('live-residual').textContent = sci(result.maximumResidual) + ' mm';
        $('metric-x').textContent = fmt(state.points[state.point][0]); $('metric-y').textContent = fmt(state.points[state.point][1]);
        drawLinkage();
      } else {
        state.camPose = CamSolver.pose(state.current.config, displayAngle());
        $('metric-x').textContent = fmt(state.camPose.stroke); $('metric-y').textContent = fmt(state.camPose.tip[1]);
        drawCam();
      }
      $('angle-slider').value = displayAngle(); $('angle-value').textContent = displayAngle().toFixed(1) + '°';
      if ($("curve-canvas").clientWidth) drawCurve(); state.drawCount++;
    } catch (err) { showError(err); }
  }
  function setAngle(angle) { pause(); state.theta = Number(angle); render(); }
  function pause() { state.playing = false; state.accumulator = 0; $('play').textContent = '开始运动'; $('play').setAttribute('aria-pressed', 'false'); }
  function play() {
    if (state.current.playable === false) return;
    state.playing = true; state.lastTime = performance.now(); state.accumulator = 0;
    $('play').textContent = '暂停'; $('play').setAttribute('aria-pressed', 'true');
  }
  function animate(timestamp) {
    if (state.playing && !document.hidden) {
      state.accumulator += Math.min(100, timestamp - state.lastTime) * state.speed;
      state.lastTime = timestamp;
      while (state.accumulator >= 20 && state.playing) {
        state.theta += 1.2; state.accumulator -= 20; render();
      }
    }
    requestAnimationFrame(animate);
  }
  function download(name, data, mime) {
    const blob = new Blob([data], { type: mime || 'application/json;charset=utf-8' }), href = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = href; link.download = name; document.body.appendChild(link); link.click(); link.remove(); setTimeout(function () { URL.revokeObjectURL(href); }, 1000);
  }
  function populateAudit() {
    $('stat-primary').textContent = catalog.counts.primary; $('stat-boundary').textContent = catalog.counts.diagnostics;
    $('stat-tests').textContent = tests.total; $('audit-primary').textContent = catalog.counts.primary;
    $('audit-tests').textContent = tests.passed + ' / ' + tests.total + ' 通过';
    const laws = new Set(catalog.cases.filter(function (c) { return c.primary && c.kind === 'cam'; }).map(function (c) { return JSON.stringify(c.config.law); }));
    $('coverage-summary').textContent = catalog.counts.linkages + ' 个连杆模型、' + laws.size + ' 套凸轮行程规律，共 ' + catalog.counts.cams + ' 个主要凸轮配置。方向或偏距变体分别展示，使用同一套反转算法。';
    $('coverage-table').replaceChildren();
    catalog.cases.filter(function (c) { return c.primary; }).forEach(function (c) {
      const r = c.report, row = tableRow($('coverage-table'), [c.title, c.continuous_proof ? '采样 + 连续区间证明' : '0.1° 采样', sci(r.maximum_residual === undefined ? r.maximum_constraint_error : r.maximum_residual), '']);
      const b = document.createElement('button'); b.textContent = '查看'; b.className = 'audit-switch soft'; b.addEventListener('click', function () { selectCase(c.id); setPanel('explore'); }); row.lastElementChild.appendChild(b);
    });
    $('test-summary').textContent = '本文件生成时实际执行 ' + tests.total + ' 项测试，' + tests.passed + ' 项通过。原有 21 项回归与新增浏览器坐标对照、交付边界检查分别列出。';
    $('test-table').replaceChildren();
    tests.tests.forEach(function (t) {
      const row = tableRow($('test-table'), [t.title || t.id, '']), label = document.createElement('span'), name = document.createElement('span');
      label.className = t.status === 'passed' ? 'status-pass' : 'status-fail'; label.textContent = t.status === 'passed' ? '通过' : t.status;
      row.lastElementChild.appendChild(label); name.className = 'test-id'; name.textContent = t.id; row.firstElementChild.appendChild(name);
    });
    $('boundary-list').replaceChildren();
    catalog.cases.filter(function (c) { return !c.primary; }).forEach(function (c) {
      const box = document.createElement('div'); box.className = 'boundary-item';
      const h = document.createElement('h3'), p = document.createElement('p'), b = document.createElement('button');
      h.textContent = c.title; p.textContent = c.description; b.textContent = c.playable === false ? '检查跳变位置' : '查看边界样例'; b.className = 'soft';
      b.addEventListener('click', function () { selectCase(c.id); setPanel('explore'); if (c.playable === false) setAngle(100); });
      box.append(h, p, b); $('boundary-list').appendChild(box);
    });
    const prov = catalog.provenance || {};
    const packed = ReviewData.getInfo();
    $('compression-summary').textContent = '原始案例数据 ' + packed.rawBytes.toLocaleString('zh-CN') + ' 字节，gzip 后 ' + packed.gzipBytes.toLocaleString('zh-CN') + ' 字节，Base64 内嵌后 ' + packed.base64Bytes.toLocaleString('zh-CN') + ' 字节。数据字节数与 CRC 已核对' + (packed.sha256Verified ? '，SHA-256 摘要一致。' : '。') + '本次由' + (packed.decoder === 'native-gzip' ? '浏览器原生解压器' : '内置兼容解压器') + '载入。';
    $('build-provenance').textContent = '基于仓库版本 ' + (prov.source_commit || '本地源码') + '；构建时间 ' + (prov.generated_at || '见核验记录') + '。审核稿未推送。';
  }
  function attachPanZoom() {
    const canvas = $('motion-canvas'), pointers = new Map();
    let lastDistance = null;
    canvas.addEventListener('wheel', function (e) { e.preventDefault(); state.zoom = Math.max(.5, Math.min(6, state.zoom * Math.exp(-e.deltaY * .0015))); render(); }, { passive: false });
    canvas.addEventListener('pointerdown', function (e) { pointers.set(e.pointerId, [e.clientX, e.clientY]); canvas.setPointerCapture(e.pointerId); lastDistance = null; });
    canvas.addEventListener('pointermove', function (e) {
      if (!pointers.has(e.pointerId)) return;
      const old = pointers.get(e.pointerId); pointers.set(e.pointerId, [e.clientX, e.clientY]);
      if (pointers.size === 1) { state.pan[0] += e.clientX - old[0]; state.pan[1] += e.clientY - old[1]; }
      else {
        const values = Array.from(pointers.values()), d = Math.hypot(values[0][0] - values[1][0], values[0][1] - values[1][1]);
        if (lastDistance && d > 0) state.zoom = Math.max(.5, Math.min(6, state.zoom * d / lastDistance));
        lastDistance = d;
      }
      render();
    });
    function end(e) { pointers.delete(e.pointerId); lastDistance = null; }
    canvas.addEventListener('pointerup', end); canvas.addEventListener('pointercancel', end);
  }
  $('tab-explore').addEventListener('click', function () { setPanel('explore'); });
  $('tab-audit').addEventListener('click', function () { setPanel('audit'); });
  categoryNames.forEach(function (cat) { option($('category-select'), cat, cat); });
  $('case-search').addEventListener('input', function () { filterCases(state.current && state.current.id); });
  $('category-select').addEventListener('change', function () { filterCases(state.current && state.current.id); });
  $('case-select').addEventListener('change', function () { selectCase(this.value); });
  function nextCase(delta) {
    if (!state.filtered.length) return;
    const index = state.filtered.findIndex(function (c) { return c.id === state.current.id; });
    selectCase(state.filtered[(index + delta + state.filtered.length) % state.filtered.length].id);
  }
  $('case-prev').addEventListener('click', function () { nextCase(-1); }); $('case-next').addEventListener('click', function () { nextCase(1); });
  $('play').addEventListener('click', function () { if (state.playing) pause(); else play(); });
  $('reset').addEventListener('click', function () { setAngle(0); });
  $('step-back').addEventListener('click', function () { setAngle(Math.max(0, displayAngle() - 1.2)); });
  $('step-next').addEventListener('click', function () { setAngle(Math.min(360, displayAngle() + 1.2)); });
  $('angle-slider').addEventListener('input', function () { setAngle(this.value); });
  $('speed').addEventListener('change', function () { state.speed = Number(this.value); });
  ['show-trace', 'show-labels', 'show-guides', 'show-grid', 'show-joints'].forEach(function (id) { $(id).addEventListener('change', render); });
  $('point-select').addEventListener('change', function () { state.point = this.value; buildCurve(); render(); });
  $('component-select').addEventListener('change', function () { state.component = this.value; buildCurve(); render(); });
  $('fit-view').addEventListener('click', function () { state.zoom = 1; state.pan = [0, 0]; render(); });
  $('zoom-in').addEventListener('click', function () { state.zoom = Math.min(6, state.zoom * 1.2); render(); });
  $('zoom-out').addEventListener('click', function () { state.zoom = Math.max(.5, state.zoom / 1.2); render(); });
  $('curve-canvas').addEventListener('click', function (e) { const r = this.getBoundingClientRect(); setAngle(Math.max(0, Math.min(360, (e.clientX - r.left - 48) / (r.width - 65) * 360))); });
  $('download-coordinates').addEventListener('click', function () {
    const rows = [], c = state.current;
    for (let a = 0; a <= 360; a += 10) {
      if (c.kind === 'linkage') { const p = LinkageSolver.solve(c.model, a); Object.keys(p).forEach(function (name) { rows.push({ theta_deg: a, point: name, x: p[name][0], y: p[name][1] }); }); }
      else { const p = CamSolver.pose(c.config, a); rows.push({ theta_deg: a, stroke: p.stroke, tip: p.tip, profile: p.profile }); }
    }
    download(c.id + '-coordinates-10deg.json', JSON.stringify({ case_id: c.id, units: 'mm', coordinates: rows }, null, 2));
  });
  $('download-model').addEventListener('click', function () { download(state.current.id + '-model.json', JSON.stringify(state.current.model || state.current.config, null, 2)); });
  $('download-report').addEventListener('click', function () {
    const c = state.current; download(c.id + '-verification.json', JSON.stringify({ case_id: c.id, report: c.report, animation: c.animation || null, continuous_proof: c.continuous_proof || null, source: c.source, dimension_note: c.dimension_note }, null, 2));
  });
  document.addEventListener('visibilitychange', function () { if (document.hidden) pause(); });

  const classes = document.body.classList;
  const find = selector => document.querySelector(selector);
  const details = find('.details-grid'), legend = $('legend'), tools = find('.panel-tools');
  const controls = {inspect:'toggle-inspector',options:'toggle-options',filtering:'toggle-filters',inverse:'toggle-inverse'};
  function toggle(key,on) {
    classes.toggle(key,on);
    $(controls[key]).setAttribute(key==='inverse'?'aria-pressed':'aria-expanded',String(on));
  }
  function fitLayout() {
    state.zoom=1; state.pan=[0,0]; render();
  }
  function maximize(on) {
    classes.toggle('maximized',on);
    Object.keys(controls).forEach(k=>toggle(k,false));
    $('toggle-maximize').textContent=on?'完整页面':'最大化';
    if(on){
      find('.sidebar').append(details);
      $('options-box').prepend(legend);
      find('.motion-card').prepend(tools);
    }else{
      $('case-body').append(details);
      find('.transport').before(legend);
      find('.panel-header').append(tools);
    }
    window.scrollTo(0,0); fitLayout();
  }
  $('toggle-maximize').onclick=()=>maximize(!classes.contains('maximized'));
  Object.entries(controls).forEach(([key,id])=>{
    $(id).onclick=()=>{
      const show=!classes.contains(key);
      if(key!=='inverse') ['inspect','options','filtering'].forEach(k=>toggle(k,false));
      toggle(key,show); fitLayout();
    };
  });
  $('close-inspector').onclick=()=>{toggle('inspect',false);fitLayout()};
  document.addEventListener('pointerdown',e=>{
    if(!e.target.closest('.filters,#toggle-filters')) toggle('filtering',false);
    if(!e.target.closest('#options-box,#toggle-options')) toggle('options',false);
  });
  document.addEventListener('keydown',e=>{
    if(e.key!=='Escape'||!classes.contains('maximized'))return;
    const active=Object.keys(controls).find(k=>classes.contains(k));
    if(active){toggle(active,false);fitLayout()}else maximize(false);
  });
  window.addEventListener('resize',()=>requestAnimationFrame(fitLayout));
  if(window.ResizeObserver) new ResizeObserver(()=>render()).observe($('canvas-grid'));
  maximize(true);
  attachPanZoom(); populateAudit();
  $('loading-state').hidden = true; $('explore-panel').hidden = false;
  $('tab-explore').disabled = false; $('tab-audit').disabled = false;
  window.LinkageReview = {
    catalog: catalog,
    compression: ReviewData.getInfo(),
    selectCase: function (id) { selectCase(id); setPanel('explore'); },
    setAngle: setAngle,
    play: play,
    pause: pause,
    render: render,
    getAssembly: function () { return state.scene; },
    getState: function () { return { caseId: state.current && state.current.id, theta: state.theta, playing: state.playing, point: state.point, component: state.component, points: state.points, camPose: state.camPose, zoom: state.zoom, pan: state.pan.slice(), drawCount: state.drawCount, visibleCases: state.filtered.map(function (c) { return c.id; }) }; }
  };
  let initial = decodeURIComponent(location.hash.slice(1));
  if (!catalog.cases.some(function (c) { return c.id === initial && c.primary; })) initial = catalog.cases.some(function (c) { return c.id === 'klann'; }) ? 'klann' : catalog.cases[0].id;
  filterCases(initial); requestAnimationFrame(animate);

})().catch(function (error) {
  const fatal = document.getElementById('fatal');
  fatal.textContent = '案例未能载入：' + error.message + '。请使用完整的审核 HTML 文件重新打开。';
  fatal.hidden = false;
  document.getElementById('loading-state').hidden = true;
  document.getElementById('explore-panel').hidden = true;
  document.getElementById('audit-panel').hidden = true;
});
