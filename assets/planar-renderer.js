/* Pure XY mechanism drawing. Topology comes only from declared bodies/joints.
 * Colored outlines are planar display geometry, not a collision envelope. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.PlanarRenderer = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const DRIVE = '#0071e3', STEEL = '#778491', JOINT = '#318667';
  const PALETTE = ['#218579', '#ae763a', '#8170ac', '#5d8d63', '#ad6e60', '#527da0'];
  const add = (a, b) => [a[0] + b[0], a[1] + b[1]];
  const mul = (a, s) => [a[0] * s, a[1] * s];
  function tint(hex, amount) {
    const rgb = hex.match(/[a-f\d]{2}/gi).map(s => parseInt(s, 16));
    return '#' + rgb.map(c => Math.round(c + (255 - c) * amount).toString(16).padStart(2, '0')).join('');
  }
  function circlePoints(p, r, count) {
    return Array.from({length: count || 32}, (_, i) => {
      const a = i * Math.PI * 2 / (count || 32);
      return [p[0] + r * Math.cos(a), p[1] + r * Math.sin(a)];
    });
  }
  function hull(points) {
    const sorted = points.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    const lo = [], hi = [];
    sorted.forEach(p => { while (lo.length > 1 && cross(lo[lo.length - 2], lo[lo.length - 1], p) <= 0) lo.pop(); lo.push(p); });
    sorted.reverse().forEach(p => { while (hi.length > 1 && cross(hi[hi.length - 2], hi[hi.length - 1], p) <= 0) hi.pop(); hi.push(p); });
    lo.pop(); hi.pop(); return lo.concat(hi);
  }
  function outline(points, width) { return hull(points.flatMap(p => circlePoints(p, width / 2, 24))); }
  function rect(c, u, half, low, high) {
    const n = [-u[1], u[0]];
    return [[-half, low], [half, low], [half, high], [-half, high]].map(p => add(c, add(mul(u, p[0]), mul(n, p[1]))));
  }
  function makeView(canvas, bounds, options) {
    const box = canvas.getBoundingClientRect(), ratio = Math.min(globalThis.devicePixelRatio || 1, 3);
    const width = Math.max(1, box.width), height = Math.max(1, box.height);
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio);
    }
    const ctx = canvas.getContext('2d'); ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height); ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, width, height);
    ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    ctx.font = '16px -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif';
    const scale = Math.max(.001, Math.min((width - (document.body.classList.contains("maximized") ? 44 : 76)) / Math.max(20, bounds.max[0] - bounds.min[0]),
      (height - (document.body.classList.contains("maximized") ? 86 : 106)) / Math.max(20, bounds.max[1] - bounds.min[1])) * (options.zoom || 1));
    const center = mul(add(bounds.min, bounds.max), .5), pan = options.pan || [0, 0];
    const ox = width / 2 + pan[0], oy = height / 2 + 8 + pan[1];
    const view = {ctx, width, height, scale,
      to(p) { return [ox + (p[0] - center[0]) * scale, oy - (p[1] - center[1]) * scale]; },
      from(x, y) { return [center[0] + (x - ox) / scale, center[1] - (y - oy) / scale]; }
    };
    if (options.grid) grid(view);
    return view;
  }
  function screenPath(ctx, points, close) {
    ctx.beginPath(); points.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]));
    if (close) ctx.closePath();
  }
  function stroke(view, points, color, width, dash) {
    if (!points.length) return;
    const ctx = view.ctx; screenPath(ctx, points.map(view.to), false);
    ctx.strokeStyle = color; ctx.lineWidth = width || 1; ctx.setLineDash(dash || []); ctx.stroke(); ctx.setLineDash([]);
  }
  function fill(view, points, color, edge, width) {
    const ctx = view.ctx; screenPath(ctx, points.map(view.to), true);
    ctx.fillStyle = color; ctx.fill();
    if (edge) { ctx.strokeStyle = edge; ctx.lineWidth = width || 1.5; ctx.stroke(); }
  }
  function arrow(view, a, b, color, width) {
    const p = view.to(a), q = view.to(b), ctx = view.ctx, v = [q[0] - p[0], q[1] - p[1]], len = Math.hypot(...v);
    if (len < 1) return;
    const u = v.map(x => x / len), n = [-u[1], u[0]], h = Math.min(6, len * .28);
    screenPath(ctx, [p, q], false); ctx.lineWidth = width || 1.3; ctx.strokeStyle = color; ctx.stroke();
    screenPath(ctx, [[q[0] - u[0] * h + n[0] * h * .5, q[1] - u[1] * h + n[1] * h * .5], q,
      [q[0] - u[0] * h - n[0] * h * .5, q[1] - u[1] * h - n[1] * h * .5]], false); ctx.stroke();
  }
  function ground(view, p, size) {
    const r = Math.max(size, 10 / view.scale);
    fill(view, [p, add(p, [-r * .8, -r * 1.25]), add(p, [r * .8, -r * 1.25])], '#f0f0f3', STEEL, 1.5);
    const a = add(p, [-r, -r * 1.42]), b = add(p, [r, -r * 1.42]);
    stroke(view, [a, b], STEEL, 1.5);
    for (let i = 0; i < 5; i++) {
      const q = add(a, [i * r * .45, 0]); stroke(view, [q, add(q, [-r * .3, -r * .3])], '#9da6af', 1);
    }
  }
  function pin(view, p, radius) {
    const q = view.to(p), ctx = view.ctx, r = Math.max(3.8, radius * view.scale);
    ctx.beginPath(); ctx.arc(q[0], q[1], r, 0, Math.PI * 2); ctx.fillStyle = '#fff'; ctx.fill();
    ctx.strokeStyle = '#425260'; ctx.lineWidth = 1.6; ctx.stroke();
    ctx.beginPath(); ctx.arc(q[0], q[1], Math.max(1.3, r * .28), 0, Math.PI * 2); ctx.fillStyle = '#425260'; ctx.fill();
  }
  function revolute(view, p, radius) {
    const r = Math.max(radius, 10 / view.scale), arc = [];
    for (let i = 0; i <= 24; i++) { const t = -.18 + i * Math.PI * 1.58 / 24; arc.push(add(p, [r * Math.cos(t), r * Math.sin(t)])); }
    stroke(view, arc, JOINT, 1.1); arrow(view, arc[arc.length - 3], arc[arc.length - 1], JOINT, 1.1);
  }
  function prismatic(view, c, u, half, across) {
    const n = [-u[1], u[0]], o = add(c, mul(n, -across - Math.max(4, 7 / view.scale)));
    const a = add(o, mul(u, -half)), b = add(o, mul(u, half));
    arrow(view, a, b, JOINT, 1.3); arrow(view, b, a, JOINT, 1.3);
  }
  function rail(view, g, frame) {
    const a = add(frame.origin, mul(frame.axis, g.lo)), b = add(frame.origin, mul(frame.axis, g.hi));
    const w = g.rod_width || 8, n = [-frame.axis[1], frame.axis[0]];
    fill(view, rect(mul(add(a, b), .5), frame.axis, (g.hi - g.lo) / 2, -w / 2, w / 2), '#edf0f3', STEEL);
    [a, b].forEach(p => {
      stroke(view, [add(p, mul(n, -w)), add(p, mul(n, w))], STEEL, 1.4);
      for (let i = -1; i <= 1; i++) {
        const q = add(p, mul(n, i * w * .6));
        stroke(view, [q, add(q, add(mul(n, -w * .25), mul(frame.axis, -w * .45)))], '#9da6af', 1);
      }
    });
  }
  function sleeve(view, g, frame, center) {
    const half = g.sleeve_length / 2, hole = g.hole_width / 2, wall = 3;
    // Two sidewalls leave the complete axial channel visibly open. The center
    // pin denotes the separate rod-to-slider R joint, never a fixed guide hole.
    fill(view, rect(center, frame.axis, half, -hole - wall, -hole), '#dce3e9', '#687b8d');
    fill(view, rect(center, frame.axis, half, hole, hole + wall), '#dce3e9', '#687b8d');
  }
  function assembly(item) {
    const m = item.model, groups = (item.presentation || {}).rigid_groups || [];
    const materials = new Set((item.presentation || {}).material_points || []);
    const drivePairs = m.plan.filter(s => s.op === 'rotate').map(s => [s.origin, s.out]);
    const bodies = groups.map((members, i) => ({id: 'rigid-' + i, members: members.slice(), rigid: true}));
    (m.rods || []).forEach((edge, i) => {
      if (!groups.some(group => edge.every(k => group.includes(k)))) bodies.push({id: 'rod-' + i, members: edge.slice(), rigid: false});
    });
    bodies.sort((a, b) => Number(!drivePairs.some(pair => pair.every(p => a.members.includes(p)))) - Number(!drivePairs.some(pair => pair.every(p => b.members.includes(p)))));
    bodies.forEach((body, i) => {
      body.drive = drivePairs.some(pair => pair.every(p => body.members.includes(p)));
      body.color = body.drive ? DRIVE : PALETTE[(i - (bodies[0].drive ? 1 : 0) + PALETTE.length) % PALETTE.length];
    });
    const guides = (m.guides || []).map((g, i) => {
      const host = g.origin_point ? bodies.find(b => b.members.includes(g.origin_point) && b.members.includes(g.through_point)) : null;
      if (g.origin_point && !host) throw new Error('运动导轨必须属于已确认的刚体');
      if (host && host.members.includes(g.point)) throw new Error('滑块中心不能固定到导杆刚体');
      return {id: 'slider-' + i, model: g, host: host ? host.id : 'ground'};
    });
    const names = new Set([...Object.keys(m.fixed), ...m.plan.map(s => s.out)]);
    const joints = [...names].filter(name => !materials.has(name)).map(name => ({
      name, bodies: bodies.filter(b => b.members.includes(name)).map(b => b.id).concat(guides.filter(g => g.model.point === name).map(g => g.id)), fixed: name in m.fixed
    })).filter(j => j.bodies.length > 0);
    return {bodies, guides, joints, materials: [...materials]};
  }
  function grid(view) {
    const low = view.from(0, view.height), high = view.from(view.width, 0);
    const desired = 65 / view.scale, power = Math.pow(10, Math.floor(Math.log10(desired)));
    const step = power * (desired / power < 2 ? 2 : desired / power < 5 ? 5 : 10);
    for (let x = Math.ceil(low[0] / step) * step; x < high[0]; x += step) stroke(view, [[x, low[1]], [x, high[1]]], '#eaeef2', 1);
    for (let y = Math.ceil(low[1] / step) * step; y < high[1]; y += step) stroke(view, [[low[0], y], [high[0], y]], '#eaeef2', 1);
  }
  function axes(view) {
    const ctx = view.ctx, o = [24, view.height - 24];
    ctx.font = '14px -apple-system,"Segoe UI",sans-serif';
    ctx.strokeStyle = '#778491'; ctx.lineWidth = 1.3;
    screenPath(ctx, [[o[0], o[1] - 25], o, [o[0] + 25, o[1]]], false); ctx.stroke();
    ctx.fillStyle = '#65656d'; ctx.fillText('x', o[0] + 30, o[1] + 4); ctx.fillText('y', o[0] - 4, o[1] - 32);
    const nominal = 60 / view.scale, magnitude = Math.pow(10, Math.floor(Math.log10(nominal)));
    const unit = (nominal / magnitude >= 5 ? 5 : nominal / magnitude >= 2 ? 2 : 1) * magnitude, px = unit * view.scale;
    const x = view.width - 23, y = view.height - 24;
    screenPath(ctx, [[x - px, y - 3], [x - px, y], [x, y], [x, y - 3]], false); ctx.stroke();
    ctx.textAlign = 'right'; ctx.fillText(unit.toLocaleString('zh-CN', {maximumFractionDigits: 4}) + ' mm', x, y - 9); ctx.textAlign = 'left';
    ctx.font = '16px -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif';
  }
  function drawLinkage(canvas, item, points, trace, options, plan) {
    plan = plan || assembly(item);
    const m = item.model, width = m.rod_width || 8, view = makeView(canvas, item.bounds, options);
    plan.joints.filter(j => j.fixed).forEach(j => ground(view, points[j.name], width));
    plan.guides.filter(g => g.host === 'ground').forEach(g => rail(view, g.model, options.guideFrame(g.model, points)));
    if (options.trace) stroke(view, trace.map(p => [p.x, p.y]), '#b96d24', 1.6, [4, 4]);
    // Keep the input visible at exactly collinear poses without changing XY.
    plan.bodies.slice().sort((a, b) => Number(a.drive) - Number(b.drive)).forEach(body => {
      fill(view, outline(body.members.map(name => points[name]), width), tint(body.color, .79), body.color, 1.8);
    });
    plan.guides.forEach(g => {
      const frame = options.guideFrame(g.model, points), center = points[g.model.point];
      sleeve(view, g.model, frame, center);
      if (options.guides) stroke(view, [add(frame.origin, mul(frame.axis, g.model.lo)), add(frame.origin, mul(frame.axis, g.model.hi))], '#8094a5', 1, [8, 3, 2, 3]);
      if (options.joints) prismatic(view, center, frame.axis, g.model.sleeve_length * .65, g.model.hole_width / 2 + 3);
    });
    plan.joints.forEach(j => {
      pin(view, points[j.name], width * .27);
      if (options.joints) revolute(view, points[j.name], width * .8);
    });
    plan.materials.forEach(name => {
      const q = view.to(points[name]), ctx = view.ctx;
      ctx.beginPath(); ctx.arc(q[0], q[1], 2.8, 0, Math.PI * 2); ctx.fillStyle = '#374655'; ctx.fill();
    });
    axes(view);
    return {view, labels: points, plan};
  }
  function camAssembly(config, profile) {
    const radial = profile.map(p => Math.hypot(p[0], p[1])), radius = Math.max(...radial), offset = config.offset;
    const tipMin = Math.sqrt(Math.max(0, Math.min(...radial) ** 2 - offset ** 2));
    const tipMax = Math.sqrt(Math.max(0, radius ** 2 - offset ** 2));
    const low = tipMax + 14, high = low + 31, rodEnd = high - tipMin + 12;
    return {radius, tipMin, tipMax, low, high, rodEnd, maxY: tipMax + rodEnd + 10};
  }
  function drawCam(canvas, item, pose, profile, angle, options) {
    const c = item.config, model = options.camAssembly || camAssembly(c, profile), radius = model.radius, e = c.offset, y = pose.tip[1];
    const bounds = {min: [-radius - 12, -radius - 9], max: [radius + 12, model.maxY]};
    const view = makeView(canvas, bounds, options), cs = Math.cos(angle), sn = Math.sin(angle);
    const world = profile.map(p => [cs * p[0] - sn * p[1], sn * p[0] + cs * p[1]]);
    fill(view, world, '#e8f3ff', DRIVE, 1.8);
    ground(view, [0, 0], 10);
    if (options.guides) stroke(view, circlePoints([0, 0], c.base_radius, 120).concat([[c.base_radius, 0]]), '#7f9dbd', 1, [8, 3, 2, 3]);
    stroke(view, [[Math.cos(angle) * c.base_radius * .23, Math.sin(angle) * c.base_radius * .23], [Math.cos(angle) * c.base_radius * .85, Math.sin(angle) * c.base_radius * .85]], DRIVE, 1.5);
    pin(view, [0, 0], c.base_radius * .085);
    const guide = {sleeve_length: model.high - model.low, hole_width: 8}, center = [e, (model.high + model.low) / 2];
    // A pointed follower makes a higher-pair contact. No revolute/roller symbol
    // is placed at P. Its full stroke remains engaged in the fixed guide.
    fill(view, [[e, y], [e + 3, y + 8], [e + 3, y + model.rodEnd], [e - 3, y + model.rodEnd], [e - 3, y + 8]], '#edf0f3', STEEL, 1.5);
    sleeve(view, guide, {axis: [0, 1]}, center);
    [-1, 1].forEach(side => {
      const x = e + side * 7;
      for (let i = 0; i < 5; i++) stroke(view, [[x, model.low + 3 + i * 6], [x + side * 5, model.low + 7 + i * 6]], '#9da6af', 1);
    });
    if (options.joints) { revolute(view, [0, 0], c.base_radius * .23); prismatic(view, center, [0, 1], 19, 7); }
    if (options.guides) {
      stroke(view, [[e, -radius - 3], [e, model.maxY - 6]], '#8da0b1', 1, [8, 3, 2, 3]);
      const zero = Math.sqrt((c.base_radius - e) * (c.base_radius + e));
      stroke(view, [[e + 15, zero], [e + 15, y]], '#b96d24', 1.8);
      [zero, y].forEach(v => stroke(view, [[e + 12, v], [e + 18, v]], '#b96d24', 1.2));
    }
    const q = view.to(pose.tip), ctx = view.ctx;
    ctx.beginPath(); ctx.arc(q[0], q[1], 3.1, 0, Math.PI * 2); ctx.fillStyle = '#b96d24'; ctx.fill();
    axes(view);
    return {view, labels: {O: [0, 0], P: pose.tip}, plan: model};
  }
  return {assembly, camAssembly, drawLinkage, drawCam};
});
