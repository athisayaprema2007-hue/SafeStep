#!/usr/bin/env python3
"""v7.9 DEV: class-independent obstacle PROPOSALS from the depth map + floor map (log / overlay only).

Nothing here depends on YOLO naming an object, or on the floor model calling the object "not floor".

Floor geometry
  For a flat floor seen by a pinhole camera, INVERSE planar depth is linear in image coordinates:
      1/z = a*u + b*v + c          (u, v = pixel column/row in the depth grid)
  We fit (a, b, c) robustly to pixels the floor model labels "floor" (lower part of the image only).
  For ANY pixel with depth z, r = z * (a*u + b*v + c) is the fraction of the camera height between that
  3D point and the camera, measured along the floor normal:  floor -> r = 1,  camera height -> r = 0.
      h = 1 - r   = height above the floor, as a fraction of the camera's height above the floor.
  A GLOBAL scale error in the depth model cancels out, because the floor is fitted with the same model's
  depths. A depth error that varies across the image does NOT cancel and shifts h directly; the tape check
  (1.36-1.65x spread) suggests such variation exists. The camera height is not measured either.
  => h and h_min are ESTIMATED fractions, not verified physical heights. "h >= 0.10" is NOT "10 cm".

Why near floor pixels are not obstacles: a floor pixel close to the camera has a small depth but h ~ 0.
Only points whose estimated h >= h_min are kept. In the saved scenes rug and cables stayed below h_min; that
says nothing about whether small trip hazards (cable loops, shoes, low edges) are covered - untested.

Proposals
  obstacle pixels = valid depth, h_min <= h <= h_max, below the horizon line of the fitted floor.
  Depth discontinuities (|d log z| > edge) split touching objects at different distances (a bag in front of
  a stool) before connected components are taken. Each component -> one proposal with its box (frame
  pixels), median depth (model units, relative only), max/median height fraction, pixel count, and the
  share of its lowest rows lying inside the walking corridor.
  A proposal is reported "in path" when its base (lowest rows) lies inside the corridor region.

Guards (no proposals, reason logged): too few floor pixels, floor fit residual too large, implausible
geometry (horizon below the image centre, i.e. floor not seen as a floor).
Nothing here is spoken or affects warnings."""
import os
import sys

import numpy as np

try:
    import cv2
except ImportError:      # pure-numpy tests
    cv2 = None

FLOOR = 1


class Proposals:
    def __init__(self, h_min=0.10, h_max=1.6, min_px=60, edge=0.08, min_floor_px=400, max_fit_res=0.04,
                 fit_rows=(0.45, 1.0), base_rows=4, corridor_share=0.5, min_size=3000.0):
        self.h_min, self.h_max, self.min_px, self.edge = h_min, h_max, min_px, edge
        # min_size: pixels x z^2 (depth-grid pixels, model units). No physical size is claimed (the metric scale
        # failed the tape check). TENTATIVE, set on the 2026-11-14 bag/stool footage.
        self.min_size = min_size
        # max_slope: proposals whose inverse depth still rises with the row at >= 65 % of the floor's own rate are
        # floor-like (the depth model bending a floor patch), not upright. TENTATIVE, set on 2026-11-14 footage:
        # real objects 0.00-0.79 (bag p95 0.53, pillow 0.52), bent floor 1.06-1.11.
        self.max_slope = 0.65
        self.max_fit_px = 6000
        self._g = None
        self.min_floor_px, self.max_fit_res = min_floor_px, max_fit_res
        self.fit_rows, self.base_rows, self.corridor_share = fit_rows, base_rows, corridor_share

    # ---- floor geometry --------------------------------------------------------------------------
    def fit_floor(self, depth, floor_mask):
        """Robust least-squares fit of 1/z = a u + b v + c on floor pixels -> (coef, info) or (None, info)."""
        dh, dw = depth.shape
        vv, uu = self._grid(dh, dw)
        r0, r1 = int(self.fit_rows[0] * dh), int(self.fit_rows[1] * dh)
        m = floor_mask.copy()
        m[:r0] = False
        m[r1:] = False
        m &= np.isfinite(depth) & (depth > 0.05)
        n = int(m.sum())
        if n < self.min_floor_px:
            return None, {"why": f"too few floor pixels ({n})"}
        ys, xs = np.nonzero(m)
        if n > self.max_fit_px:                            # evenly thinned: the fit needs a few thousand points
            k = np.linspace(0, n - 1, self.max_fit_px).astype(int)
            ys, xs = ys[k], xs[k]
        zf = depth[ys, xs].astype(np.float64)
        u, v, iz = xs.astype(np.float64), ys.astype(np.float64), 1.0 / zf
        A = np.stack([u, v, np.ones_like(u)], 1)
        keep = np.ones(len(u), bool)
        coef = None
        for _ in range(3):                                   # trimmed least squares
            coef, *_ = np.linalg.lstsq(A[keep], iz[keep], rcond=None)
            res = np.abs(zf * (A @ coef) - 1.0)               # = |h| on floor pixels
            th = max(0.03, float(np.percentile(res[keep], 80)))
            keep = res <= th
            if keep.sum() < self.min_floor_px // 2:
                return None, {"why": "floor fit unstable"}
        res_med = float(np.median(np.abs(zf[keep] * (A[keep] @ coef) - 1.0)))
        a, b, c = coef
        info = {"n_floor": n, "res_med": round(res_med, 4), "coef": [float(a), float(b), float(c)]}
        if b <= 0:
            return None, dict(info, why="floor fit not a floor (inverse depth does not grow downwards)")
        v_hor = -(a * dw / 2 + c) / b                       # horizon row at the image centre column
        info["horizon_row_frac"] = round(float(v_hor / dh), 3)
        if v_hor > 0.5 * dh:
            return None, dict(info, why="horizon below image centre (implausible floor)")
        if res_med > self.max_fit_res:
            return None, dict(info, why=f"floor fit residual {res_med:.3f} > {self.max_fit_res}")
        return coef, info

    def _steady_floor(self, coef, info, shift, keep_s=3.0, moved_px=8.0, better=0.75):
        """v9.12 F: while the camera stands still, use the best floor fit of the last keep_s seconds instead of the
        current one, if it is clearly better. shift = camera position of this depth map (None: no history, the
        current fit is used, exactly as before). Never invents a floor: only fits that passed fit_floor are kept."""
        import time as _t
        now = _t.monotonic()
        hist = getattr(self, "_fits", [])
        if shift is None:
            self._fits = []
            return coef, info
        hist = [f for f in hist if now - f[0] <= keep_s
                and abs(f[3][0] - shift[0]) + abs(f[3][1] - shift[1]) <= moved_px]
        hist.append((now, info["res_med"], [float(c) for c in coef], (float(shift[0]), float(shift[1])),
                     info.get("horizon_row_frac")))
        self._fits = hist[-40:]
        best = min(hist, key=lambda f: f[1])
        if best is not hist[-1] and best[1] < better * info["res_med"]:
            info = dict(info, floor_from=f"best of {len(hist)} fits in {keep_s:.0f} s", res_med_now=info["res_med"],
                        horizon_now=info.get("horizon_row_frac"), res_med=best[1], horizon_row_frac=best[4],
                        coef=best[2])
            import numpy as _np
            return _np.array(best[2], dtype=_np.float64), info
        return coef, info

    def _grid(self, dh, dw):
        if self._g is None or self._g[0].shape != (dh, dw):
            self._g = np.mgrid[0:dh, 0:dw].astype(np.float32)
        return self._g

    def height_map(self, depth, coef):
        vv, uu = self._grid(*depth.shape)
        plane = coef[0] * uu + coef[1] * vv + coef[2]       # 1/z of the floor along each pixel's ray
        h = 1.0 - depth * plane
        h[~(plane > 1e-6)] = np.nan                          # above the horizon: the ray never meets the floor
        h[~np.isfinite(depth)] = np.nan
        return h

    # ---- proposals -------------------------------------------------------------------------------
    def propose(self, depth, floor_mask, region, frame_w, frame_h, shift=None):
        """depth: HxW (depth grid). floor_mask/region: bool on the depth grid (region = walking corridor).
        Returns (proposals, info). Each proposal: dict(box, z, h_max, h_med, n, in_path, base_in_path)."""
        coef, info = self.fit_floor(depth, floor_mask)
        if coef is None:
            return [], info
        coef, info = self._steady_floor(coef, info, shift)                                # v9.12 F
        h = self.height_map(depth, coef)
        obst = np.isfinite(h) & (h >= self.h_min) & (h <= self.h_max)
        lz = np.log(np.where(np.isfinite(depth) & (depth > 0.05), depth, np.nan))
        gx = np.abs(np.diff(lz, axis=1, append=lz[:, -1:]))
        gy = np.abs(np.diff(lz, axis=0, append=lz[-1:, :]))
        cut = ~(gx <= self.edge) | ~(gy <= self.edge)        # NaN counts as an edge
        # Per-pixel foot point: the floor row where an upright surface at this pixel's depth meets the floor.
        # Only raised pixels STANDING ON the corridor floor are kept: a wall or door behind an object has its
        # foot far beyond the corridor and drops out even where the depth model blurs the edge between them.
        dh, dw = depth.shape
        vv, uu = self._grid(dh, dw)
        uu_i = uu.astype(np.int32)
        with np.errstate(divide="ignore", invalid="ignore"):
            vf = (1.0 / depth - coef[0] * uu - coef[2]) / coef[1]
        vf = np.where(np.isfinite(vf), vf, -1.0)
        vf = np.clip(vf, -1, dh - 1)
        foot_ok = (vf >= 0) & region[np.clip(vf, 0, dh - 1).astype(np.int32), uu_i]
        info["n_obst_px_all"] = int(obst.sum())
        obst &= foot_ok
        mask = (obst & ~cut).astype(np.uint8)
        n, comp, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
        sx, sy = frame_w / dw, frame_h / dh
        out = []
        info["n_obst_px"] = int(obst.sum())
        for i in range(1, n):
            x, y, bw, bh, area = (int(v) for v in stats[i])
            if area < self.min_px:
                continue
            sel0 = comp[y:y + bh, x:x + bw] == i
            for px0, py0, sel in self._split_depth(sel0, lz[y:y + bh, x:x + bw]):
                p = self._proposal(sel, x + px0, y + py0, depth, h, region, coef, sx, sy, info)
                if p is not None:
                    out.append(p)
        out.sort(key=lambda p: p["z"])
        return out, info

    def _proposal(self, sel, x0, y0, depth, h, region, coef, sx, sy, info):
        """sel: bool crop (one connected piece) whose top-left is (x0, y0) on the depth grid."""
        dh = depth.shape[0]
        area = int(sel.sum())
        if area < self.min_px:
            return None
        ch, cw = sel.shape
        dz = depth[y0:y0 + ch, x0:x0 + cw][sel]
        hs = h[y0:y0 + ch, x0:x0 + cw][sel]
        z = float(np.median(dz))
        if area * z * z < self.min_size:              # apparent area x depth^2 ~ physical frontal area
            info["small"] = info.get("small", 0) + 1
            return None
        vs, us = np.nonzero(sel)
        vs, us = vs + y0, us + x0
        rows = np.unique(vs)
        low = rows[-self.base_rows:]
        bm = np.isin(vs, low)
        base_in = float(region[vs[bm], us[bm]].mean())
        # Upright or floor-like? Inside an upright face the depth hardly changes with the row; on a floor patch that
        # the depth model bent upwards, inverse depth still grows with the row at the floor's own rate b.
        # slope = d(1/z)/dv inside the piece, divided by b: ~0 upright, ~1 floor-like.
        if len(rows) >= 3:
            A2 = np.stack([us.astype(np.float64), vs.astype(np.float64), np.ones(len(us))], 1)
            cf, *_ = np.linalg.lstsq(A2, 1.0 / dz.astype(np.float64), rcond=None)
            slope = float(cf[1] / coef[1])
        else:
            slope = 0.0
        # Foot point: where an upright object at depth z meets the fitted floor. The lowest few cm of any object are
        # below h_min, so its lowest DETECTED pixels sit above its real base; the foot row comes from the floor
        # geometry instead (row whose floor depth equals the object's depth).
        cols = np.unique(us)
        foot = []
        for u in (cols[len(cols) // 4], cols[len(cols) // 2], cols[(3 * len(cols)) // 4]):
            vf = (1.0 / z - coef[0] * u - coef[2]) / coef[1]
            foot.append((int(u), int(round(min(dh - 1, max(rows[-1], vf))))))
        foot_in = sum(bool(region[v, u]) for u, v in foot) / 3.0
        v_foot = int(np.median([v for _, v in foot]))
        upright = slope <= self.max_slope
        return {"box": [int(x0 * sx), int(y0 * sy), int((x0 + cw) * sx), int((v_foot + 1) * sy)],
                "detected_bottom": int((rows[-1] + 1) * sy), "z": round(z, 3),
                "h_max": round(float(np.percentile(hs, 95)), 3), "h_med": round(float(np.median(hs)), 3),
                "n": area, "slope": round(slope, 3), "base_in_path": round(base_in, 2),
                "foot_in_path": round(foot_in, 2), "upright": upright,
                "in_path": (foot_in >= 0.5 or base_in >= self.corridor_share) and upright}

    def _split_depth(self, sel, lz, min_gap=0.15, depth_left=2):
        """Yield (x, y, bool crop) connected pieces. A piece whose log-depths form two clusters (Otsu split, cluster
        means >= min_gap apart in log z, ~16 %) is split into near and far parts (recursively, depth_left levels).
        Separates an object from the wall/door behind it where the depth model blurs the edge between them."""
        v = lz[sel]
        if depth_left > 0 and v.size >= 2 * self.min_px:
            vs = np.sort(v)
            cs = np.cumsum(vs)
            m = len(vs)
            idx = np.arange(1, m)
            mu0, mu1 = cs[:-1] / idx, (cs[-1] - cs[:-1]) / (m - idx)
            j = int(np.argmax((idx / m) * (1 - idx / m) * (mu0 - mu1) ** 2))
            if mu1[j] - mu0[j] >= min_gap and min(j + 1, m - j - 1) >= self.min_px:
                for part in (sel & (lz <= vs[j]), sel & (lz > vs[j])):
                    nn, cc, st, _ = cv2.connectedComponentsWithStats(part.astype(np.uint8), connectivity=4)
                    for q in range(1, nn):
                        x, y, bw, bh, a = (int(t) for t in st[q])
                        if a < self.min_px:
                            continue
                        sub = cc[y:y + bh, x:x + bw] == q
                        for px, py, s in self._split_depth(sub, lz[y:y + bh, x:x + bw], min_gap, depth_left - 1):
                            yield x + px, y + py, s
                return
        yield 0, 0, sel


def region_on_grid(corridor_poly, frame_w, frame_h, dw, dh):
    m = np.zeros((dh, dw), np.uint8)
    pts = (np.asarray(corridor_poly, np.float32) * [dw / frame_w, dh / frame_h]).round().astype(np.int32)
    cv2.fillPoly(m, [pts], 1)
    return m.astype(bool)


class ProposalWorker:
    """Runs Proposals in its own thread on the newest depth map (+ the floor map current at that time), so the
    warning loop never waits for it. The main loop calls offer() when a new depth map arrives and reads latest().
    Any exception disables the worker (logged once); warnings are unaffected either way. Log/overlay only."""

    def __init__(self, frame_w, frame_h, corridor_poly, floor_mask_fn, log_path=None, log=print, process=False,
                 **kw):
        """process=True (v8.0): the numpy work runs in a separate, lower-priority Python process fed over a pipe,
        so it cannot hold the warning loop's interpreter lock (in v7.9 the in-process thread cost ~2-3 fps live)."""
        import json
        import pickle
        import subprocess
        import threading
        import time as _t
        self._json, self._time, self._pickle = json, _t, pickle
        self.P = Proposals(**kw)
        self.proc = None
        if process:
            # ONE thread in the child: numpy/OpenBLAS and OpenCV otherwise start a thread per core and the child took
            # ~194 % CPU live (2026-11-14 23:01), starving the warning loop (15.0 -> 13.3 fps).
            env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
                       NUMEXPR_NUM_THREADS="1")
            self.proc = subprocess.Popen([sys.executable, "-u", os.path.abspath(__file__), "--serve", json.dumps(kw)],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        self.W, self.H, self.poly, self.floor_mask_fn = frame_w, frame_h, corridor_poly, floor_mask_fn
        self.logf = open(log_path, "w", buffering=1) if log_path else None
        self.say = log
        self._lock, self._ev = threading.Lock(), threading.Event()
        self._job, self._latest, self.region = None, None, None
        self.failed, self.n_done, self.ms = None, 0, []
        self.n_inpath = 0
        self._stop = False
        self._th = threading.Thread(target=self._run, name="proposals", daemon=True)
        self._th.start()

    def offer(self, dframe, lab, cum_shift, tracks_snapshot=None):
        if self.failed:
            return
        with self._lock:
            self._job = (dframe, lab, cum_shift, tracks_snapshot)
        self._ev.set()

    def latest(self):
        return self._latest

    def close(self):
        self._stop = True
        self._ev.set()
        if self.proc is not None:
            try:
                self.proc.stdin.close()
                self.proc.terminate()
            except Exception:  # noqa: BLE001
                pass
        if self.logf:
            self.logf.close()

    def summary(self):
        ms = sorted(self.ms)
        med = ms[len(ms) // 2] if ms else 0.0
        return (f"proposals: {self.n_done} depth maps, {self.n_inpath} in-path proposals, median {med:.0f} ms"
                + (f", FAILED: {self.failed}" if self.failed else ""))

    def _run(self):
        while not self._stop:
            self._ev.wait(1.0)
            self._ev.clear()
            with self._lock:
                job, self._job = self._job, None
            if job is None:
                continue
            df, lab, cum, tracks = job
            try:
                t0 = self._time.perf_counter()
                dep = df.depth
                dh, dw = dep.shape
                if self.region is None or self.region.shape != (dh, dw):
                    self.region = region_on_grid(self.poly, self.W, self.H, dw, dh)
                fm = self.floor_mask_fn(lab, dw, dh)
                if fm is None:
                    props, info = [], {"why": "no floor map"}
                elif self.proc is not None:            # v8.0: computed in a separate process (no GIL contention)
                    self._pickle.dump((dep, fm, self.region, self.W, self.H, df.shift), self.proc.stdin, protocol=4)
                    self.proc.stdin.flush()
                    ok, res = self._pickle.load(self.proc.stdout)
                    if not ok:
                        raise RuntimeError("proposal process: " + res)
                    props, info = res
                else:
                    props, info = self.P.propose(dep, fm, self.region, self.W, self.H, df.shift)
                ms = (self._time.perf_counter() - t0) * 1000
                self.ms.append(ms)
                self.ms = self.ms[-500:]
                self.n_done += 1
                inp = [p for p in props if p["in_path"]]
                self.n_inpath += len(inp)
                # proposal boxes are in the coordinates of the frame the depth map came from (shift df.shift)
                self._latest = {"seq": df.seq, "t_cap": df.t_cap, "shift": df.shift, "props": props, "info": info}
                if self.logf:
                    cov = []
                    for p in inp:
                        best = None
                        for t in (tracks or []):
                            o = _overlap(p["box"], t["box"])
                            if o >= 0.3 and (best is None or o > best[0]):
                                best = (round(o, 2), t["id"], t["label"], t["decision"])
                        cov.append(best)
                        p["track"] = best
                    self.logf.write(self._json.dumps({
                        "wall": self._time.strftime("%H:%M:%S"), "t_cap": round(df.t_cap, 3), "seq": df.seq,
                        "ms": round(ms, 1), "info": {k: v for k, v in info.items() if k != "coef"},
                        "in_path": inp, "n_other": len(props) - len(inp)}) + "\n")
            except Exception as e:  # noqa: BLE001  - never let proposals touch warnings
                self.failed = f"{e.__class__.__name__}: {e}"
                self._latest = None
                self.say(f"PROPOSALS FAILED: {self.failed}; proposals off, warnings unaffected")
                return


def _overlap(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    aa = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    ab = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return max(inter / (aa + ab - inter), inter / aa, inter / ab)


def _serve():
    """Child process: read (depth, floor_mask, region, W, H) pickles on stdin, write (ok, result) on stdout."""
    import json
    import pickle
    try:
        os.nice(5)                       # below the warning loop
    except OSError:
        pass
    if cv2 is not None:
        cv2.setNumThreads(1)
    P = Proposals(**json.loads(sys.argv[2]))
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    while True:
        try:
            job = pickle.load(inp)
        except EOFError:
            return
        try:
            res = (True, P.propose(*job))
        except Exception as e:  # noqa: BLE001
            res = (False, f"{e.__class__.__name__}: {e}")
        pickle.dump(res, out, protocol=4)
        out.flush()


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--serve":
    _serve()
