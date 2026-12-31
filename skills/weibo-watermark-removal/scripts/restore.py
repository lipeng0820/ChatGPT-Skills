"""Motion-aligned video repair on a normalized corner, composited in native YUV."""
import cv2
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu
from scipy.ndimage import gaussian_filter1d

W, H = 512, 320
L, T, BW, BH = 120, 116, 277, 85
Y, X = np.indices((H, W), dtype=np.float32)
REGION = (X >= L) & (X < L+BW) & (Y >= T) & (Y < T+BH)


def blur(a, sigma):
    return cv2.GaussianBlur(a, (0, 0), sigma)


def resample(a, x, y, interp=cv2.INTER_LINEAR):
    return cv2.remap(a, x.astype("float32"), y.astype("float32"), interp,
                     borderMode=cv2.BORDER_REPLICATE)


def ramp(v, a, b):
    x = ((v-a)/(b-a)).clip(0, 1)
    return x*x*(3-2*x)


def distance(binary):
    return cv2.distanceTransform((~binary).astype("uint8"), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)


def cuts(ys, box):
    x, y, w, h = box
    small = np.stack([cv2.resize(a, (64, 40), interpolation=cv2.INTER_AREA)
                      for a in ys]).astype(np.float32)
    sy, sx = np.indices((40, 64))
    outside = ((sx < 64*x/ys.shape[2]-1) | (sx > 64*(x+w)/ys.shape[2]+1) |
               (sy < 40*y/ys.shape[1]-1) | (sy > 40*(y+h)/ys.shape[1]+1))
    change = np.mean(np.abs(np.diff(small[:, outside], axis=0)), axis=1)
    baseline = np.median(change) if len(change) else 0
    jumps = np.flatnonzero(change > min(32., max(8., 5*baseline))) + 1
    endpoints = [0, *jumps.tolist(), len(ys)]
    return list(zip(endpoints, endpoints[1:]))


def small(a, w, h):
    return cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA)


def smooth_fit(weights, step, curvature, slope, prior=0.):
    """Prefactor a weighted thin-plate system for repeated use on the same mask."""
    h, w = weights.shape
    nw, nh = w//step, h//step
    def lap(n):
        mat = sparse.diags([np.ones(n-1), -np.ones(n-1)], (0, 1), shape=(n-1, n))
        return mat.T @ mat
    laplace = sparse.kronsum(lap(nw), lap(nh), format="csc")
    fit = sparse.diags(small(weights, nw, nh).ravel()+prior, 0)
    op = splu((fit+curvature*(laplace.T@laplace)+slope*laplace).tocsc())
    def solve(frame):
        rhs = small(frame*weights, nw, nh)
        z = op.solve(rhs.ravel().astype("float64")).reshape(nh, nw).astype("float32")
        return cv2.resize(z, (w, h), interpolation=cv2.INTER_CUBIC)
    return solve


def masks(samples, manual):
    d = distance(REGION)
    blend = ramp(blur(d, 3), 22, 7)
    clean = ramp(d, 6, 12)
    if manual:
        return blend, clean, clean
    # Darker shots reveal gaps between the icon and each line even when names differ.
    ref = min(samples, key=lambda a: float(np.median(a[82:108, L:L+BW])))
    border = ref[(d >= 8) & (d <= 22)]
    bg = float(np.percentile(border, 97))
    ink = (ref > (bg+max(10., (220-bg)*.12))) & REGION
    if bg > 171 or np.mean(ink[REGION]) < .17:
        return blend, clean, clean
    space = ramp(distance(ink), 4.1, 7.5)
    # Keep the central area of letters out even if compression weakened their edges.
    safe = np.maximum(clean, .85*space)
    return blend, clean, safe


def band(img):
    return np.clip(blur(img, 2)-blur(img, 12), -10., 10.)


def match(area, patch):
    res = cv2.matchTemplate(area, patch, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(res)
    def refine(left, center, right):
        return .5*(right-left)/max(2*center-left-right, .00001)
    dx = refine(*res[y, x-1:x+2]) if 0 < x < res.shape[1]-1 else 0
    dy = refine(*res[y-1:y+2, x]) if 0 < y < res.shape[0]-1 else 0
    return x+dx, y+dy, score


def track(frames):
    # Two strips avoid the logo and permit different motion above and below it.
    def features(frame):
        a = frame.copy()
        a[T-6:T+BH+6, L-6:L+BW+6] = np.median(frame[70:100, L:L+BW])
        return cv2.resize(band(small(a, W//2, H//2)), (W, H))
    base = features(frames[0])
    shifts = np.zeros((len(frames), 2, 3), "float32")
    for i, frame in enumerate(frames):
        f = features(frame) if i else base
        for j, top in enumerate((26, 238)):
            patch = base[top:top+55, 136:376]
            if patch.std() < .09:
                shifts[i, j] = (0, 0, 1)
                continue
            a, b, score = match(f[top-25:top+55+25, 36:476], patch)
            shifts[i, j] = (a-100, b-25, score)
        if np.linalg.norm(shifts[i, 0, :2]-shifts[i, 1, :2]) > 18:
            shifts[i, np.argmin(shifts[i, :, 2]), 2] = 0
    for j in range(2):
        bad = shifts[:, j, 2] < .53
        shifts[bad, j, :2] = shifts[bad, 1-j, :2]
    missing = shifts[:, :, 2].max(axis=1) < .53
    shifts[missing, :, :2] = 0
    return gaussian_filter1d(shifts[:, :, :2], .68, axis=0, mode="nearest"), missing


def flow(shift):
    t = (Y-53.5)/212
    return tuple((1-t)*shift[0, j]+t*shift[1, j] for j in (0, 1))


def other_view(frame, views, shot):
    """Recover texture exposed in a reframed shot when several independent patches agree."""
    if not views:
        return None
    src = band(frame)
    best, donor = 0, None
    for other, image in views.items():
        if other == shot:
            continue
        by = image[40:95, 270:560]
        if abs(float(np.median(by)-np.median(frame[40:95, L:L+BW]))) > 40:
            continue
        target = band(image)
        points, found = [], []
        for py in (10, 43, 219, 248):
            for px in (32, 96, 160, 224, 288, 352, 416):
                patch = src[py:py+60, px:px+82]
                if patch.std() < .45:
                    continue
                xx, yy, score = match(target, patch)
                if score >= .52:
                    points.append((px+41., py+30.))
                    found.append((xx+41., yy+30.))
        if len(points) < 6:
            continue
        pts = np.array(points, np.float32)
        m, ok = cv2.estimateAffinePartial2D(pts, np.array(found, np.float32),
                                            ransacReprojThreshold=3.6)
        if m is None or ok.sum() < 6 or m[0, 0] < .85 or m[0, 0] > 1.18 or abs(m[1, 0]) > .13:
            continue
        spread = np.ptp(pts[ok.ravel() > 0], axis=0)
        if spread[0] < 140 or spread[1] < 140:
            continue
        xx, yy = (row[0]*X+row[1]*Y+row[2] for row in m.astype("float32"))
        # Alternate views use a 200px left margin and the same top as the current view.
        safe = np.maximum.reduce([L+200-xx, xx-(L+BW+200), T-yy, yy-(T+BH)])
        edge = np.minimum.reduce([xx, yy, image.shape[1]-1-xx, image.shape[0]-1-yy])
        weight = ramp(safe, 14, 31)*ramp(edge, 4, 27)
        quality = float(weight[REGION].mean())*int(ok.sum())
        if quality < max(1., best):
            continue
        candidate = resample(image, xx, yy)
        around = (distance(REGION) > 12) & (distance(REGION) < 32)
        ref = frame[around]
        inside = candidate[REGION & (weight > .5)]
        if not inside.size or (np.percentile(inside, 1) < np.percentile(ref, 1)-15 or
                               np.percentile(inside, 99) > np.percentile(ref, 99)+15):
            continue
        # Never filter the logo on the donor into the recovered texture.
        low = blur(candidate*weight, 17)/np.maximum(blur(weight, 17), .0001)
        donor = ((candidate-low).clip(-10, 10), weight)
        best = quality
    return donor


def texture(frame, views, shot):
    # Reuse an unmarked texture strip in the same shot, rejecting distinct edges.
    above, below = frame[7:107, 65:447], frame[211:311, 65:447]
    strips = [s-blur(s, 13) for s in (above, below)]
    patch = min(strips, key=lambda s: float(np.percentile(abs(s), 99)))
    strength = float(np.percentile(np.abs(patch), 95))
    if strength > 12:
        return np.zeros_like(frame)
    # Mirror only outside the central source strip.
    tile = cv2.copyMakeBorder(patch, 108, 112, 65, 65, cv2.BORDER_REFLECT_101)
    tile = tile.clip(-5., 5.) * min(1., 3./max(.1, strength))
    alt = other_view(frame, views, shot)
    if alt is not None:
        detail, weight = alt
        tile = detail*weight+tile*(1-weight)
    return tile


def atlas(frames, motions, missing, safe, views, shot):
    # Gather exposed pixels in the coordinates of the shot's first frame.
    total = np.zeros_like(X)
    coverage = np.zeros_like(X)
    for i, motion in enumerate(motions):
        if missing[i]:
            continue
        dx, dy = flow(motion)
        xx, yy = X+dx, Y+dy
        valid = (xx >= 0) & (xx < W-1) & (yy >= 0) & (yy < H-1)
        coverage += resample(safe, xx, yy)*valid
        total += resample(frames[i]*safe, xx, yy)*valid
    weights = coverage/max(1., float(coverage.max()))
    solver = smooth_fit(weights, 4, .55, .045)
    avg = solver(total/np.maximum(coverage, 1e-4))
    den = blur(weights, 2.25)
    base = avg+blur((total-avg*coverage)/max(1., float(coverage.max())), 2.25)/np.maximum(den, .07)
    # Only synthesize texture where no motion exposed the original surface.
    gaps = ramp(blur(weights, 6), .24, .015)
    if np.percentile(abs(frames[0][:95]-blur(frames[0][:95], 5)), 90) > .55:
        base += gaps*texture(frames[0], views, shot)
    return base


def restore(source, dest, box, ranges, manual, views=None):
    y, u, v = source
    x0, y0, w, h = box
    sx, sy = w/BW, h/BH
    xx = (X-L)*sx+x0
    yy = (Y-T)*sy+y0
    ny, nx = np.indices(y.shape[1:], dtype=np.float32)
    bx, by = (nx-x0)/sx+L, (ny-y0)/sy+T
    def canonical(frame):
        return resample(frame.astype("float32"), xx, yy)
    def to_native(img):
        return resample(img, bx, by, cv2.INTER_CUBIC)
    samples = [canonical(y[i]) for i in np.linspace(0, len(y)-1, min(24, len(y))).astype(int)]
    blend, clean, safe = masks(samples, manual)
    alpha = to_native(blend).clip(0, 1)
    chroma = small(alpha, u.shape[2], u.shape[1])
    uvfit = smooth_fit(small(clean, W//2, H//2), 4, 4., .16)
    yfit = smooth_fit(safe, 4, 7., .15, .001)
    local = smooth_fit(clean, 4, 6., .08)
    risk = []
    ring = (distance(REGION) > 12) & (distance(REGION) < 32)
    for start, stop in ranges:
        for left in range(start, stop, 180):
            right = min(stop, left+180)
            frames = [canonical(z) for z in y[left:right]]
            motions, missing = track(frames)
            guide = atlas(frames, motions, missing, safe, views, start)
            for j, frame in enumerate(frames):
                i = left+j
                contrast = float(frame[ring].std())
                fine = float(np.percentile(np.abs(frame-blur(frame, 3))[ring], 95))
                if (missing[j] or contrast > 25 or fine > 9) and (not risk or risk[-1] < left):
                    risk.append(i)
                if missing[j]:
                    repaired = local(frame)
                else:
                    dx, dy = flow(motions[j])
                    prior = resample(guide, X-dx, Y-dy, cv2.INTER_CUBIC)
                    repaired = prior+yfit(frame-prior)
                orig = y[i].astype("float32")
                dest[0][i] = np.rint(orig+alpha*(to_native(repaired)-orig)).clip(0, 255).astype("uint8")
                for k in (1, 2):
                    orig = source[k][i].astype("float32")
                    scaled = resample(orig, xx[::2, ::2]/2, yy[::2, ::2]/2)
                    guide_uv = uvfit(scaled-128)+128
                    pred = resample(guide_uv, bx[::2, ::2]/2, by[::2, ::2]/2)
                    dest[k][i] = np.rint(orig+chroma*(pred-orig)).clip(0, 255).astype("uint8")
    return risk
