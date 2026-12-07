"""Mix approved pre-assembly cues with an unshifted, unity-gain source song."""
from __future__ import annotations

import math
import re
import subprocess


def mix(ffmpeg, song, stems, duration, output):
    inputs=["-i",str(song)]
    graph=["[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=N/SR/TB[bed]"]
    for i,(path,row) in enumerate(stems,1):
        inputs+=["-i",str(path)]
        graph.append(f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                     f"asetpts=N/SR/TB,volume={row['gain_db']}dB,adelay={row['start_ms']}:all=1[s{i}]")
    graph.append("[bed]"+"".join(f"[s{i}]" for i in range(1,len(stems)+1))
                 +f"amix=inputs={len(stems)+1}:duration=first:normalize=0:dropout_transition=0,"
                 f"atrim=duration={duration:.6f},astats=metadata=0:reset=0[mix]")
    cmd=[ffmpeg,"-hide_banner","-nostats","-v","info","-y",*inputs,"-filter_complex",";".join(graph),
         "-map","[mix]","-c:a","pcm_f32le",str(output)]
    done=subprocess.run(cmd,capture_output=True,text=True,timeout=1800,check=False)
    peaks=re.findall(r"Peak level dB:\s*(-?[\d.]+)",done.stderr)
    if done.returncode or not output.is_file() or not peaks:
        raise RuntimeError("specialist stem mix failed its PCM scan")
    peak=max(map(float,peaks))
    if not math.isfinite(peak) or peak>-0.1:
        raise ValueError(f"approved stems and song exceed mix headroom ({peak:.2f} dBFS)")
    return round(peak,6)
