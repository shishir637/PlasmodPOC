"""Render 'Plasmod, explained' video: TTS per scene, HTML scenes filmed by stepping a clock, ffmpeg encode."""
import base64
import json
import os
import shutil
import subprocess
import sys
import wave

from playwright.sync_api import sync_playwright

from scenes import SCENES

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = f"{ROOT}/build"
FPS = 30
LEAD = 0.5
VOICE = os.environ.get("PIPER_VOICE", f"{ROOT}/tts/en_US-lessac-medium.onnx")
only = set(sys.argv[1:])  # optional scene ids to (re)render
os.makedirs(OUT, exist_ok=True)


def b64(p):
    return "data:image/png;base64," + base64.b64encode(open(p, "rb").read()).decode()


LOGO, LOGO_BIG = b64(f"{ROOT}/logo.png"), b64(f"{ROOT}/logo_big.png")

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
html,body{width:1920px;height:1080px;overflow:hidden}
body{font-family:'Inter',sans-serif;background:linear-gradient(165deg,#F7F8FB 0%,#EEF2F8 55%,#E6ECF6 100%);color:#0B1530}
.wrap{position:absolute;left:120px;top:96px;right:120px;bottom:60px}
.logo{position:absolute;right:117px;top:16px;width:205px}
.label{font-size:26px;font-weight:700;color:#2563EB;letter-spacing:.02em}
.title{font-size:62px;font-weight:800;letter-spacing:-.015em;margin-top:18px;line-height:1.1;max-width:1600px}
.hero{font-size:118px;font-weight:800;letter-spacing:-.025em;line-height:1}
.sub{font-size:36px;color:#475569;margin-top:22px;line-height:1.3;max-width:820px}
.card{background:#fff;border-radius:16px;box-shadow:0 2px 14px rgba(15,23,42,.07);padding:28px 32px}
.side{border-left:none;box-shadow:0 2px 14px rgba(15,23,42,.07),inset 5px 0 0 #2563EB}
.k{font-size:20px;font-weight:700;color:#2563EB;letter-spacing:.03em;margin-bottom:10px}
.v{font-size:27px;color:#334155;line-height:1.38}
.tt{font-size:34px;font-weight:700;color:#0B1530;margin-bottom:10px}
.paper .meta{font-size:20px;color:#64748B;margin-bottom:16px}
.paper .ptitle{font-size:32px;font-weight:700;line-height:1.3;margin-bottom:34px}
.paper .line{height:12px;background:#E5EAF2;border-radius:6px;margin-top:14px}
.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:30px}
.grid2{display:grid;grid-template-columns:repeat(2,1fr);gap:28px}
.tile{padding:36px 36px 40px}
.tile .big{font-size:70px;font-weight:800;color:#2563EB;line-height:1;margin-bottom:22px}
.take{background:#fff;border-radius:14px;box-shadow:0 2px 14px rgba(15,23,42,.07),inset 5px 0 0 #2563EB;padding:24px 32px;font-size:28px;color:#1E293B;line-height:1.4}
.tk{font-size:20px;font-weight:700;color:#2563EB;letter-spacing:.03em;margin-right:18px}
.arrow{font-size:64px;color:#2563EB;font-weight:300}
.arrow.sm{font-size:44px}
.chip{border-radius:14px;padding:26px 30px;font-size:34px;font-weight:700;color:#fff}
.c1{background:#93B4F5;color:#0B1530}.c2{background:#2563EB}.c3{background:#1E3A8A}
.step{padding:32px}
.plane{padding:36px 38px}
.mini{flex:1;font-size:28px;font-weight:600;color:#0B1530;display:flex;align-items:center;gap:18px;padding:26px 28px}
.n{display:inline-flex;width:46px;height:46px;border-radius:23px;background:#2563EB;color:#fff;font-size:24px;font-weight:700;align-items:center;justify-content:center;flex:none}
.stat{padding:36px}
.num{font-size:76px;font-weight:800;color:#0B1530;letter-spacing:-.02em;line-height:1.05;margin:6px 0 14px}
.stat2{padding:30px 34px}.stat2 .num{font-size:66px;color:#2563EB;margin:0 0 8px}
.foot{position:absolute;bottom:0;left:0;font-size:20px;color:#94A3B8}
.row{padding:30px 34px}
.legend{font-size:22px;color:#475569;margin:6px 0 18px;display:flex;align-items:center;gap:10px}
.sw{display:inline-block;width:20px;height:20px;border-radius:4px;margin-left:14px}.sw:first-child{margin-left:0}
.sw.o{background:#F2B544}.sw.b{background:#2563EB}
.bgrp{margin-top:12px}.blab{font-size:24px;font-weight:700;color:#0B1530;margin-bottom:8px}
.brow{display:flex;align-items:center;gap:14px;margin:5px 0}
.btrack{flex:1;height:24px;position:relative}
.bar{height:24px;border-radius:5px;transform-origin:left center}
.bar.o{background:#F2B544}.bar.b{background:#2563EB}
.bval{font-size:22px;font-weight:600;color:#334155;width:110px}
.check{display:flex;gap:28px;align-items:flex-start;padding:30px 36px}
.ic{display:inline-flex;width:58px;height:58px;border-radius:29px;align-items:center;justify-content:center;font-size:32px;font-weight:800;color:#fff;flex:none;margin-top:2px}
.ic.ok{background:#16A34A}.ic.no{background:#DC2626}.ic.mid{background:#D97706}
.center{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center}
"""


def bars(groups, scale_min, scale_max, fmt):
    out = []
    for name, vals in groups:
        out.append(f'<div class="bgrp"><div class="blab">{name}</div>')
        for cls, v in vals:
            w = max(0.0, (v - scale_min) / (scale_max - scale_min)) * 100
            out.append(f'<div class="brow"><div class="btrack"><div class="bar {cls} g" style="width:{w:.2f}%"></div></div>'
                       f'<div class="bval">{fmt(v)}</div></div>')
        out.append("</div>")
    return "".join(out)


BARS_RECALL = bars([("IVF-FLAT", [("o", .950), ("b", .947)]), ("IVF-PQ", [("o", .911), ("b", .874)]),
                    ("IVF-SQ8", [("o", .946), ("b", .943)]), ("HNSW", [("o", .982), ("b", .986)])],
                   0.80, 1.0, lambda v: f"{v:.3f}")
BARS_DEEP = bars([("Batch QPS", [("o", 23367), ("b", 15674)]), ("Serial QPS", [("o", 4661), ("b", 2130)])],
                 0, 25000, lambda v: f"{v:,.0f}")

JS = """
window.setT = function(t){
  const els=[...document.querySelectorAll('.r')];
  els.forEach((e,i)=>{
    const t0=window.REV[i]; let p=Math.min(1,Math.max(0,(t-t0)/0.5)); p=1-Math.pow(1-p,3);
    e.style.opacity=p; e.style.transform='translateY('+((1-p)*18)+'px)';
  });
  document.querySelectorAll('.g').forEach(g=>{
    const host=g.closest('.r'); const i=els.indexOf(host); const t0=(window.REV[i]||0)+0.25;
    let p=Math.min(1,Math.max(0,(t-t0)/0.9)); p=1-Math.pow(1-p,3); g.style.transform='scaleX('+p+')';
  });
}
"""


def page_html(sc, rev):
    body = sc["html"].replace("BARS_RECALL", BARS_RECALL).replace("BARS_DEEP", BARS_DEEP).replace("LOGO_BIG", LOGO_BIG)
    logo = "" if sc["id"] == "s10_outro" else f'<img class="logo" src="{LOGO}">'
    return (f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>"
            f"{logo}<div class='wrap'>{body}</div><script>window.REV={json.dumps(rev)};{JS}</script></body></html>")


def tts(sc):
    wav = f"{OUT}/{sc['id']}.wav"
    if not os.path.exists(wav):
        subprocess.run([sys.executable, "-m", "piper", "-m", VOICE, "-f", wav, "--sentence-silence", "0.35"],
                       input=sc["narration"].encode(), check=True, capture_output=True)
    with wave.open(wav) as w:
        return wav, w.getnframes() / w.getframerate()


def render(pw_page, sc):
    wav, d = tts(sc)
    dur = round(LEAD + d + sc.get("tail", 1.1), 2)
    n_el = sc["html"].count('class="r') + sc["html"].count("class='r") + sc["html"].count(' r"') + sc["html"].count(" r'")
    pw_page.set_content(page_html(sc, [0] * 200))
    n_el = pw_page.evaluate("document.querySelectorAll('.r').length")
    span = min(0.55 * d, 1.1 * n_el)
    step = span / max(1, n_el)
    rev = [round(0.2 + i * step, 3) for i in range(n_el)]
    pw_page.set_content(page_html(sc, rev))
    pw_page.wait_for_timeout(150)
    fdir = f"{OUT}/frames_{sc['id']}"
    shutil.rmtree(fdir, ignore_errors=True)
    os.makedirs(fdir)
    last_change = max(rev) + 0.25 + 0.9 + 0.05
    nf = int(round(dur * FPS))
    prev = None
    for f in range(nf):
        t = f / FPS
        path = f"{fdir}/{f:05d}.jpg"
        if prev is None or t <= last_change:
            pw_page.evaluate(f"setT({t})")
            pw_page.screenshot(path=path, type="jpeg", quality=92)
            prev = path
        else:
            os.link(prev, path)
    tmp = f"{OUT}/{sc['id']}.tmp.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", f"{fdir}/%05d.jpg",
                    "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", tmp], check=True)
    os.replace(tmp, f"{OUT}/{sc['id']}.mp4")
    shutil.rmtree(fdir)
    # audio: lead silence + narration, padded to the scene length
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-af", f"adelay={int(LEAD*1000)},apad,atrim=0:{nf/FPS},aresample=48000",
                    "-ac", "1", f"{OUT}/{sc['id']}.a.wav"], check=True)
    print(f"{sc['id']}: {nf/FPS:.1f}s, {n_el} elements", flush=True)


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1920, "height": 1080})
    for sc in SCENES:
        if only and sc["id"] not in only:
            continue
        render(pg, sc)
    b.close()

with open(f"{OUT}/v.txt", "w") as fv, open(f"{OUT}/a.txt", "w") as fa:
    for sc in SCENES:
        fv.write(f"file '{OUT}/{sc['id']}.mp4'\n")
        fa.write(f"file '{OUT}/{sc['id']}.a.wav'\n")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", f"{OUT}/v.txt", "-c", "copy", f"{OUT}/video.mp4"], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", f"{OUT}/a.txt", "-c", "copy", f"{OUT}/audio.wav"], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f"{OUT}/video.mp4", "-i", f"{OUT}/audio.wav", "-map", "0:v", "-map", "1:a",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", f"{ROOT}/Plasmod_Explained_POC.mp4"], check=True)
print("done")
