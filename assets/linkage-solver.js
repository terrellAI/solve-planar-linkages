/* Joint-derived planar forward constructions. Mirrors scripts/linkage.py.
 * No mechanism-name branches, pose interpolation, or external dependencies.
 */
(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.LinkageSolver = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  class GeometryError extends Error {
    constructor(code, message) {
      super(code + ": " + message);
      this.name = "GeometryError";
      this.code = code;
    }
  }

  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const add = (a, b) => [a[0] + b[0], a[1] + b[1]];
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1]];
  const mul = (a, t) => [a[0] * t, a[1] * t];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1];
  const norm = a => Math.hypot(a[0], a[1]);
  const perp = a => [-a[1], a[0]];
  const finiteVector = a => Array.isArray(a) && a.length === 2 && a.every(Number.isFinite);
  const value = (o, k, fallback) => own(o, k) ? o[k] : fallback;

  function unit(v) {
    const n = norm(v);
    if (!Number.isFinite(n) || n <= 1e-12) {
      throw new GeometryError("singular", "zero or invalid direction");
    }
    return mul(v, 1 / n);
  }

  function rotation(t) {
    const c = Math.cos(t), s = Math.sin(t);
    return [[c, -s], [s, c]];
  }

  function transform(matrix, point) {
    return [dot(matrix[0], point), dot(matrix[1], point)];
  }

  function branchValue(branch) {
    if (branch !== -1 && branch !== 1) {
      throw new GeometryError("branch_required", "choose +1 or -1 from initial assembly");
    }
    return branch;
  }

  function circles(p, q, r, s, branch, tol = 1e-10) {
    const b = branchValue(branch);
    if (r <= 0 || s <= 0) throw new GeometryError("invalid_model", "radii must be positive");
    const delta = sub(q, p), d = norm(delta);
    if (d <= tol) throw new GeometryError("singular", "coincident circle centers");
    if (d > r + s + tol || d < Math.abs(r - s) - tol) {
      throw new GeometryError("unreachable", "circle pair does not intersect");
    }
    const u = mul(delta, 1 / d);
    const a = (r * r - s * s + d * d) / (2 * d), h2 = r * r - a * a;
    if (h2 <= tol * Math.max(r, s, 1)) {
      throw new GeometryError("singular", "tangent or near-tangent circles; branch continuation needs analysis");
    }
    return add(add(p, mul(u, a)), mul(perp(u), b * Math.sqrt(h2)));
  }

  function circleLine(p, r, q, v, branch, tol = 1e-10) {
    const b = branchValue(branch), axis = unit(v);
    if (r <= 0) throw new GeometryError("invalid_model", "radius must be positive");
    const foot = add(q, mul(axis, dot(sub(p, q), axis)));
    const distance = norm(sub(p, foot));
    if (distance > r + tol) throw new GeometryError("unreachable", "circle does not intersect guide");
    const h2 = r * r - distance * distance;
    if (h2 <= tol * Math.max(r, 1)) {
      throw new GeometryError("singular", "tangent or near-tangent circle/guide");
    }
    return add(foot, mul(axis, b * Math.sqrt(h2)));
  }

  function frame(points, step) {
    const u = unit(sub(points[step.known], points[step.origin]));
    const u0 = unit(value(step, "known_local", [1, 0]));
    const v = perp(u), v0 = perp(u0);
    return [
      [u[0] * u0[0] + v[0] * v0[0], u[0] * u0[1] + v[0] * v0[1]],
      [u[1] * u0[0] + v[1] * v0[0], u[1] * u0[1] + v[1] * v0[1]]
    ];
  }

  function solve(model, degrees) {
    const points = Object.create(null);
    for (const [name, coordinates] of Object.entries(model.fixed)) {
      if (!finiteVector(coordinates)) {
        throw new GeometryError("invalid_model", "fixed points must be finite 2-vectors");
      }
      points[name] = coordinates.slice();
    }
    const pending = model.plan.slice();
    const dependencies = {
      rotate: ["origin"], circles: ["p", "q"], rigid: ["origin", "known"],
      circle_line: ["p"], project: ["p"]
    };
    while (pending.length) {
      let progress = false;
      for (const step of pending.slice()) {
        const op = step.op, out = step.out;
        if (own(points, out)) throw new GeometryError("invalid_model", "duplicate point " + out);
        if (!own(dependencies, op)) throw new GeometryError("unsupported", "unknown primitive " + op);
        if (dependencies[op].some(key => !own(points, step[key]))) continue;
        let result;
        if (op === "rotate") {
          const radians = (degrees * value(step, "ratio", 1) + value(step, "phase_deg", 0)) * Math.PI / 180;
          result = add(points[step.origin], transform(rotation(radians), step.local));
        } else if (op === "circles") {
          result = circles(points[step.p], points[step.q], step.r, step.s, step.branch);
        } else if (op === "rigid") {
          result = add(points[step.origin], transform(frame(points, step), step.target_local));
        } else if (op === "circle_line") {
          result = circleLine(points[step.p], step.r, step.q, step.v, step.branch);
        } else {
          const u = unit(step.v);
          result = add(step.q, mul(u, dot(sub(points[step.p], step.q), u)));
        }
        if (!finiteVector(result)) throw new GeometryError("invalid_model", "nonfinite coordinate");
        points[out] = result;
        pending.splice(pending.indexOf(step), 1);
        progress = true;
      }
      if (!progress) {
        throw new GeometryError("unresolved_dependencies", "missing inputs or a closed group outside supported constructions");
      }
    }
    return points;
  }

  function guideFrame(guide, points) {
    if (own(guide, "origin_point")) {
      return {
        origin: points[guide.origin_point],
        axis: unit(sub(points[guide.through_point], points[guide.origin_point]))
      };
    }
    return {origin: guide.origin.slice(), axis: unit(guide.axis)};
  }

  function checkPose(model, points) {
    const errors = [], margins = [];
    for (const [a, b, length] of model.lengths || []) {
      errors.push(Math.abs(norm(sub(points[a], points[b])) - length));
    }
    for (const step of model.plan) {
      if (step.op === "circle_line") {
        errors.push(Math.abs(dot(sub(points[step.out], step.q), perp(unit(step.v)))));
        errors.push(Math.abs(norm(sub(points[step.out], points[step.p])) - step.r));
      } else if (step.op === "circles") {
        errors.push(Math.abs(norm(sub(points[step.out], points[step.p])) - step.r));
        errors.push(Math.abs(norm(sub(points[step.out], points[step.q])) - step.s));
      } else if (step.op === "rigid") {
        const expected = add(points[step.origin], transform(frame(points, step), step.target_local));
        errors.push(norm(sub(expected, points[step.out])));
      }
    }
    for (const guide of model.guides || []) {
      const f = guideFrame(guide, points), d = sub(points[guide.point], f.origin), t = dot(d, f.axis);
      errors.push(Math.abs(dot(d, perp(f.axis))));
      const half = guide.sleeve_length / 2;
      const margin = Math.min(t - half - guide.lo, guide.hi - t - half);
      const gap = (guide.hole_width - guide.rod_width) / 2;
      if (margin < 0) throw new GeometryError("disengaged", guide.point + " exceeds finite guide by " + -margin);
      if (gap <= 0) throw new GeometryError("interference", "sleeve hole must exceed rod width");
      margins.push([margin, gap]);
    }
    return {maximumResidual: Math.max(0, ...errors), margins: margins};
  }

  return Object.freeze({GeometryError, solve, checkPose, guideFrame, circles, circleLine, rotation, unit});
});
