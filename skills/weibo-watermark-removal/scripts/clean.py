#!/usr/bin/env python3
"""Locate the fixed Weibo video header, repair the marked region, verify and publish."""
import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile

import cv2
import numpy as np

cv2.setNumThreads(1)
HERE = Path(__file__).resolve().parent
with np.load(HERE.parent / "assets" / "header.npz", allow_pickle=False) as data:
    HEADER = np.unpackbits(data["mask"]).reshape(56, 277).astype("float32")


def ff(*args):
    return subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-xerror",
                           *map(str, args)], stdout=subprocess.PIPE, check=True).stdout


def probe(path):
    streams = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]))["streams"]
    v = next(s for s in streams if s["codec_type"] == "video")
    if v["pix_fmt"] != "yuv420p" or v.get("color_range") == "pc" or any(
            int(s.get("rotation", 0)) % 360 for s in v.get("side_data_list", [])):
        raise ValueError("此片含旋转或特殊像素格式，需单独处理方向和色彩")
    if v.get("color_transfer") in ("arib-std-b67", "smpte2084"):
        raise ValueError("HDR 片源需单独处理")
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                   "-show_entries", "packet=pts", "-of", "csv=p=0", str(path)])
    pts = np.array(sorted(int(t.split(b",")[0]) for t in raw.splitlines() if t.strip()))
    tb = Fraction(v["time_base"])
    fps = Fraction(v["avg_frame_rate"])
    if not len(pts) or fps <= 0 or abs(pts[0]*float(tb)) > .001 or np.max(np.abs(
            pts * float(tb) - np.arange(len(pts)) / float(fps))) > .0011:
        raise ValueError("帧时序需要单独处理，避免改速或音画偏移")
    return v, len(pts), [s for s in streams if s["codec_type"] == "audio"], pts * float(tb)


def read_yuv(path, rect, dst=None, frames=None):
    x, y, w, h = rect
    pre = ""
    if frames is not None:
        pre = "select='" + "+".join("eq(n,%d)" % i for i in frames) + "',"
    args = ("-i", path, "-map", "0:v:0", "-vf", f"{pre}crop={w}:{h}:{x}:{y}",
            "-fps_mode", "passthrough", "-pix_fmt", "yuv420p", "-f", "rawvideo")
    if dst is None:
        raw = np.frombuffer(ff(*args, "-"), np.uint8)
    else:
        ff(*args, dst)
        raw = np.memmap(dst, "uint8", "r")
    return raw.reshape(-1, w*h*3//2)


def planes(raw, w, h):
    y, u, v = np.split(raw, [w*h, 5*w*h//4], axis=1)
    return y.reshape(-1, h, w), u.reshape(-1, h//2, w//2), v.reshape(-1, h//2, w//2)


def hp(a, sigma):
    a = a.astype("float32")
    return a - cv2.GaussianBlur(a, (0, 0), sigma)


def template(w):
    h = round(w * 56/277)
    a = cv2.resize(HEADER, (w, h), interpolation=cv2.INTER_AREA)
    return hp(cv2.GaussianBlur(a, (3, 3), .52), max(.9, w/86))


def locate(sample, width, height):
    # Search upper-right at a normalized scale, then refine the winning position at native size.
    scale = min(1., 600 / sample.shape[1])
    small = cv2.resize(sample, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    f = hp(small, 1.9)
    nominal = min(width, height)*scale*277/1440
    sizes = np.unique(np.rint(np.r_[np.geomspace(max(42, nominal*.45),
                        min(small.shape[1]*.92, nominal*2.4), 45), nominal]).astype(int))
    best = (0, 0, 0, 0)
    for w in sizes:
        if w > f.shape[1] or w < 30 or w*.21 > f.shape[0]:
            continue
        _, r, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(f, template(w), cv2.TM_CCOEFF_NORMED))
        best = max(best, (r, x, y, int(w)))
    r, x, y, w = best
    if r < .32:
        raise ValueError("未可靠识别固定微博水印，需查看画面或指定范围")
    x, y, w = [round(a/scale) for a in (x, y, w)]
    margin = max(10, round(w*.06))
    l, t = max(0, x-margin), max(0, y-margin)
    z = hp(sample[t:y+round(w*.21)+margin, l:x+w+margin], max(1, w/86))
    best = (0, 0, 0, 0)
    for size in range(max(30, w-margin), min(w+margin, z.shape[1])+1):
        pat = template(size)
        if pat.shape[0] <= z.shape[0]:
            _, r, _, (xx, yy) = cv2.minMaxLoc(cv2.matchTemplate(z, pat, cv2.TM_CCOEFF_NORMED))
            best = max(best, (r, xx+l, yy+t, size))
    return best


def detect(src, width, height, count):
    sw, sh = int(width*.32)*2, int(height*.175)*2
    ids = np.unique(np.linspace(0, count-1, min(count, 11)).round().astype(int))
    data = read_yuv(src, (width-sw, 0, sw, sh), frames=ids)
    ys = planes(data, sw, sh)[0]
    median = np.median(ys, axis=0).astype("float32")
    r, x, y, w = locate(median, width, height)
    if r < .56:
        raise ValueError(f"水印匹配度 {r:.2f}，需查看位置和样式")
    return (int(width-sw+x), int(y), int(w), round(w*85/277)), round(r, 4)


def crop_for(box, width, height):
    x, y, w, h = box
    if x < 0 or y < 0 or w < 32 or h < 12 or x+w > width or y+h > height:
        raise ValueError("水印区域超出画面或过小")
    # Keep context on each side. Padding is needed for stamps close to true frame edges.
    x0 = max(0, int((x-.46*w)//2)*2)
    y0 = max(0, int((y-1.4*h)//2)*2)
    x1 = min(width, 2*math.ceil((x+1.46*w)/2))
    y1 = min(height, 2*math.ceil((y+2.4*h)/2))
    return (x0, y0, x1-x0, y1-y0), (x-x0, y-y0, w, h)


def response(source, box, mode):
    x, y, w, h = box
    if mode == "header":
        p = template(w)
        h = p.shape[0]
        sigma = max(1., h/18)
    else:
        if mode == "account":
            offset = round(.70*h)
            y, h = y+offset, h-offset
        sigma = max(1., min(w/90., h/5.))
        # The account pattern is derived from this input and never persisted as an asset.
        sample = source[::max(1, len(source)//15), y:y+h, x:x+w]
        p = hp(np.median(sample, axis=0), sigma)
    p -= p.mean()
    p /= max(float(np.linalg.norm(p)), .0001)

    def measure(ys):
        scores = []
        for frame in ys:
            q = hp(frame[y:y+h, x:x+w], sigma)
            scores.append(float((p*q).sum()/max(1., np.linalg.norm(q))))
        return np.array(scores)

    return measure


def audio_hash(path, n):
    return ff("-i", path, "-map", f"0:a:{n}", "-c:a", "copy", "-f", "hash", "-hash", "sha256", "-")


def encode(src, raw, v, rect, temp, crf):
    x, y, w, h = rect
    tags = []
    for tag, arg in (("color_range", "-color_range"), ("color_space", "-colorspace"),
                     ("color_transfer", "-color_trc"), ("color_primaries", "-color_primaries")):
        if v.get(tag) not in (None, "unknown", "unspecified"):
            tags += [arg, v[tag]]
    ff("-i", src, "-f", "rawvideo", "-video_size", f"{w}x{h}", "-pix_fmt", "yuv420p",
       "-framerate", v["avg_frame_rate"], "-i", raw, "-filter_complex",
       f"[0:v:0][1:v:0]overlay=x={x}:y={y}:eof_action=pass:format=yuv420:repeatlast=0[v]",
       "-map", "[v]", "-map", "0:a?", "-map", "0:s?", "-map_metadata", "0",
       "-c:a", "copy", "-c:s", "copy", "-c:v", "libx264", "-crf", crf, "-preset", "slow",
       "-pix_fmt", "yuv420p", "-profile:v", "high", "-x264-params",
       "aq-mode=3:qcomp=0.70:psy-rd=0.65,0.0:ref=4", *tags,
       "-video_track_timescale", Fraction(v["time_base"]).denominator,
       "-fps_mode", "passthrough", "-movflags", "+faststart", temp)


def verify(src, temp, info):
    ov, n, audio, pts = info
    nv, nf, naudio, npts = probe(temp)
    if (nf != n or any(nv[k] != ov[k] for k in ("width", "height", "pix_fmt")) or
        np.max(np.abs(npts-pts)) > .0011 or len(naudio) != len(audio)):
        raise ValueError("成片画幅、时序、帧数或音轨数不一致")
    for j, (a, b) in enumerate(zip(audio, naudio)):
        if audio_hash(src, j) != audio_hash(temp, j) or abs(
            float(a.get("start_time", 0))-float(b.get("start_time", 0))) > .0011:
            raise ValueError("音轨数据或起点发生变化")


def sheet(directory, src, before, after, rect, indices, labels=None):
    directory.mkdir(parents=True, exist_ok=True)
    _, _, w, h = rect
    rows = []
    for i in sorted(set(indices)):
        def rgb(raw):
            return cv2.cvtColor(raw[i].reshape(h*3//2, w), cv2.COLOR_YUV2BGR_I420)
        row = np.hstack([rgb(before), rgb(after)]) if after is not None else rgb(before)
        if row.shape[1] > 1056:
            row = cv2.resize(row, (1056, round(1056*h/row.shape[1])), interpolation=cv2.INTER_AREA)
        label = labels[i] if labels is not None else i
        cv2.putText(row, f"#{label}", (6, 20), cv2.FONT_HERSHEY_SIMPLEX, .52, (0, 210, 250), 1, cv2.LINE_AA)
        rows.append(row)
    with tempfile.NamedTemporaryFile(dir=directory, prefix=src.stem+"-", suffix=".jpg", delete=False) as f:
        f.write(cv2.imencode(".jpg", np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 97])[1].tobytes())
    return f.name


def process(src, args):
    from restore import restore, cuts, L, T, BW, BH, resample
    src = src.resolve(strict=True)
    info = probe(src)
    v, n, audio, _ = info
    wi, he = v["width"], v["height"]
    if args.box:
        box, confidence = tuple(args.box), None
    else:
        try:
            box, confidence = detect(src, wi, he, n)
        except ValueError as exc:
            report = dict(input=str(src), status="review", reason=str(exc))
            if args.review_dir:
                sw, sh = int(wi*.32)*2, int(he*.175)*2
                rect = (wi-sw, 0, sw, sh)
                ids = np.unique(np.linspace(0, n-1, min(5, n)).astype(int))
                samples = read_yuv(src, rect, frames=ids)
                report["preview"] = sheet(args.review_dir, src, samples, None, rect,
                                          range(len(ids)), labels=ids)
            return report
    rect, rel = crop_for(box, wi, he)
    _, _, w, h = rect
    report = dict(input=str(src), box=box, match=confidence, frames=n, size=[wi, he],
                  fps=v["avg_frame_rate"], audio_streams=len(audio))
    dest = args.output_dir.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".weibo-", dir=dest) as work:
        root = Path(work)
        original = read_yuv(src, rect, root/"in.yuv")
        if len(original) != n:
            raise ValueError("解码帧数与时间戳数量不一致")
        ys = planes(original, w, h)[0]
        primary = response(ys, rel, "manual" if args.box else "header")
        account = response(ys, rel, "account") if not args.box else None
        scores = primary(ys)
        report["min_match"] = round(float(scores.min()), 4)
        ranges = cuts(ys, rel)
        report["shot_starts"] = [int(a) for a, _ in ranges]
        checks = [i for a, b in ranges for i in (a, (a+b)//2, b-1)]
        ids = [checks[i] for i in np.linspace(0, len(checks)-1, min(10, len(checks))).astype(int)]
        ids = sorted(set(ids + [int(scores.argmin())]))
        if args.inspect or (not args.box and scores.min() < .30):
            if args.review_dir:
                report["preview"] = sheet(args.review_dir, src, original, None, rect, ids)
            if not args.box and scores.min() < .30:
                report.update(status="review", reason=f"第 {scores.argmin()} 帧水印不匹配，检查移动、消失或遮挡")
            else:
                report["status"] = "detected"
            return report
        output = np.memmap(root/"patched.yuv", "uint8", "w+", shape=original.shape)
        output[:] = original
        views = {}
        if not args.box and 1 < len(ranges) <= 10:
            # Reframed shots can reveal real background hidden in the current view.
            x0, y0, bw, bh = box
            ax = max(0, int((x0-(L+202)*bw/BW)//2)*2)
            ay = max(0, int((y0-T*bh/BH)//2)*2)
            aw = min(wi-ax, int(920*bw/BW)//2*2)
            ah = min(he-ay, int(588*bh/BH)//2*2)
            positions = [(a+b)//2 for a, b in ranges]
            extra = read_yuv(src, (ax, ay, aw, ah), frames=positions)
            gy, gx = np.indices((580, 910), dtype=np.float32)
            for (a, b), z in zip(ranges, planes(extra, aw, ah)[0]):
                views[a] = resample(z.astype("float32"), (gx-L-200)*bw/BW+x0-ax,
                                    (gy-T)*bh/BH+y0-ay)
        review = restore(planes(original, w, h), planes(output, w, h), rel, ranges,
                         bool(args.box), views)
        report["review_frames"] = review
        output.flush()
        temp = root/"result.mp4"
        encode(src, root/"patched.yuv", v, rect, temp, args.crf)
        verify(src, temp, info)
        checked = read_yuv(temp, rect, root/"check.yuv")
        final_y = planes(checked, w, h)[0]
        residual = primary(final_y)
        if account is not None:
            line = account(ys)
            remaining = account(final_y)
            report["account_residual"] = round(float(remaining.max()), 4)
            ids.append(int(remaining.argmax()))
            if np.median(line) > .65 and remaining.max() > .32:
                report.update(status="review", reason=f"第 {remaining.argmax()} 帧需核查第二行账号")
        report["max_residual"] = round(float(residual.max()), 4)
        if args.review_dir:
            report["preview"] = sheet(args.review_dir, src, original, checked, rect,
                                      ids+[int(residual.argmax())]+review[:3])
        if not args.box and residual.max() > .20:
            report.update(status="review", reason=f"第 {residual.argmax()} 帧疑似残留，需调整范围")
            return report
        if report.get("status") == "review":
            return report
        suffix = "_去水印版"
        for idx in range(1, 10000):
            out = dest/(src.stem+suffix+("" if idx == 1 else f"_{idx}")+".mp4")
            try:
                os.link(temp, out)
                break
            except FileExistsError:
                continue
        else:
            raise FileExistsError("同名成片过多")
        report.update(status="ok", output=str(out))
        return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", type=Path, nargs="+")
    p.add_argument("-o", "--output-dir", type=Path, default=Path.cwd())
    p.add_argument("--review-dir", type=Path, help="保存原图和结果的右上角抽帧对比")
    p.add_argument("--inspect", action="store_true", help="只定位和检查，不导出视频")
    p.add_argument("--box", type=int, nargs=4, metavar=("X", "Y", "W", "H"),
                   help="手动指定一条视频的固定水印完整区域，使用原始像素")
    p.add_argument("--crf", type=int, choices=range(1, 29), default=10, metavar="1-28")
    args = p.parse_args()
    if args.box and len(args.inputs) != 1:
        p.error("--box 每次只适用于一条已核实位置的视频")
    failed = False
    for src in dict.fromkeys(args.inputs):
        try:
            result = process(src, args)
        except Exception as exc:
            result = dict(input=str(src), status="error", reason=str(exc))
        print(json.dumps(result, ensure_ascii=False), flush=True)
        failed |= result["status"] in ("error", "review")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
