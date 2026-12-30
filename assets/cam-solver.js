/* Ideal translating knife-edge cam inversion, matching scripts/cam.py.
 * All stroke laws are explicit data; no Python evaluation or network access.
 */
(function (root, factory) {
  "use strict";
  var api = factory(root && root.LinkageSolver);
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.CamSolver = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (linkage) {
  "use strict";

  class ValueError extends Error {
    constructor(message) { super(message); this.name = "ValueError"; }
  }
  const GeometryError = linkage ? linkage.GeometryError : class GeometryError extends Error {
    constructor(code, message) {
      super(code + ": " + message);
      this.name = "GeometryError";
      this.code = code;
    }
  };

  function angleValue(angle) {
    if (typeof angle !== "number" || !Number.isFinite(angle) || angle < 0 || angle > 360) {
      throw new ValueError("theta_deg must be in [0,360]");
    }
    return angle;
  }

  function stroke(law, angle) {
    const a = angleValue(angle);
    if (!law || typeof law !== "object") throw new ValueError("stroke law is required");
    if (law.type === "zero") return 0;
    if (law.type === "jump-test") return a > 100 && a < 200 ? 10 : 0;
    if (law.type === "harmonic") {
      const lift = law.lift, rise = law.rise, high = law.high_dwell, fall = law.return, low = law.low_dwell;
      if (typeof lift !== "number" || ![rise, high, fall, low].every(Number.isFinite) ||
          rise <= 0 || fall <= 0 || high < 0 || low < 0 || Math.abs(rise + high + fall + low - 360) > 1e-9) {
        throw new ValueError("harmonic phases must total 360 degrees with positive rise/return and nonnegative dwells");
      }
      if (a < rise) return lift / 2 * (1 - Math.cos(Math.PI * a / rise));
      if (a < rise + high) return lift;
      if (a < rise + high + fall) return lift / 2 * (1 + Math.cos(Math.PI * (a - rise - high) / fall));
      return 0;
    }
    if (law.type === "sampled") {
      const angles = law.angles, values = law.values;
      if (!Array.isArray(angles) || !Array.isArray(values) || angles.length !== values.length || angles.length < 1 ||
          !angles.every(Number.isFinite) || !values.every(v => typeof v === "number") ||
          angles.some((v, i) => i > 0 && v <= angles[i - 1])) {
        throw new ValueError("sampled angles must increase strictly and match numeric values");
      }
      // np.interp's default left/right values are the first/last sampled value.
      if (a <= angles[0]) return values[0];
      const last = angles.length - 1;
      if (a >= angles[last]) return values[last];
      let lo = 0, hi = last;
      while (hi - lo > 1) {
        const mid = (lo + hi) >>> 1;
        if (angles[mid] <= a) lo = mid; else hi = mid;
      }
      if (a === angles[lo]) return values[lo];
      return values[lo] + (a - angles[lo]) / (angles[hi] - angles[lo]) * (values[hi] - values[lo]);
    }
    throw new ValueError("unsupported stroke law " + law.type);
  }

  function parameters(config) {
    if (!config || typeof config !== "object") throw new ValueError("cam configuration is required");
    const radius = config.base_radius;
    const offset = config.offset === undefined ? 0 : config.offset;
    const direction = config.direction === undefined ? "clockwise" : config.direction;
    if (!Number.isFinite(radius) || !Number.isFinite(offset) || radius <= Math.abs(offset)) {
      throw new ValueError("finite base_radius > abs(offset) required");
    }
    if (direction !== "clockwise" && direction !== "counterclockwise") throw new ValueError("invalid direction");
    return {radius, offset, sign: direction === "clockwise" ? -1 : 1,
      zeroHeight: Math.sqrt((radius - offset) * (radius + offset))};
  }

  function pose(config, angle) {
    const p = parameters(config), a = angleValue(angle), s = stroke(config.law, a);
    if (!Number.isFinite(s) || s < 0) {
      throw new GeometryError("invalid_stroke", "finite nonnegative stroke required at " + a + " degrees");
    }
    const beta = -p.sign * (a * Math.PI / 180), c = Math.cos(beta), sn = Math.sin(beta);
    const tip = [p.offset, p.zeroHeight + s];
    const foot = [c * p.offset, sn * p.offset], axis = [-sn, c];
    return {
      theta_deg: a, stroke: s, beta: beta, tip: tip,
      profile: [c * tip[0] - sn * tip[1], sn * tip[0] + c * tip[1]],
      foot: foot, axis: axis,
      zero: [foot[0] + p.zeroHeight * axis[0], foot[1] + p.zeroHeight * axis[1]]
    };
  }

  function profile(config, step = 0.5) {
    if (!Number.isFinite(step) || step <= 0 || step > 360) throw new ValueError("profile step must be in (0,360]");
    parameters(config);
    const intervals = Math.ceil(360 / step), points = [];
    for (let i = 0; i <= intervals; i++) points.push(pose(config, 360 * i / intervals).profile);
    return points;
  }

  return Object.freeze({stroke, pose, profile, GeometryError, ValueError});
});
