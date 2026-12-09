# Scene 02 native camera/FX workprint — 2026-12-08

Status: technically verified workprint; human creative review pending. No user acceptance asserted.

- Native camera/FX workflow: 48178365444 (all 12 shots successful).
- FLUX/WAN/RIFE workflow: 48175539661. All 14 stock and motion archives downloaded and SHA-256 matched GitHub artifact digests; all decoded motion candidates rejected after visual inspection. WAN 256x256, 9 frames at 8 fps, severe color/geometry corruption after conditioning frame; RIFE propagates corruption. S12-depart FLUX adds an extra silhouette. No defective motion integrated and no identical-profile rerun launched.
- Native shots concatenated without video reencoding for full workprint, with original mixed audio and subtitle streams copied from Drive file 1IJUAh8WTNabiivse5yknuo3k6ylJ1ag3. 1600x900, 96.000 s, 2304 frames, 24 fps; complete decode exit 0.
- Original native workprint SHA-256: 28501dd031284defad72da651cdeb165b5a3e09da3b49cadca85dfbd2bff0810 (142089821 bytes).
- Drive review copy: https://drive.google.com/file/d/12PJ6MCqm2jjUVGJIg4UJYndW2__tnkMd/view (92638782 bytes; video-only reencode to fit transfer limit, same audio/subtitle packets; complete decode exit 0; Drive SHA-256 readback matched d2910e7736d0bff17fad47967133649caa50b2445cf01c18b8e30ef16b2377aa; private).
- Original and both outputs audio packet SHA-256 93edc044f860a087a140bb238b3011c967ff71567af54498c1a8248229cfbfdd; subtitle packet SHA-256 a987c279e903d76126a3188a5b4d2c77cff84e47ada2875c59272b4233da6a9a.
- Full QC receipt: https://drive.google.com/file/d/1ZQCZlnxsNNg8hqBW_mw0MlRFGnPNlnFv/view. Contact sheets and all 12 native shot archives, 14 stock archives, 14 motion archives in private project folder https://drive.google.com/drive/folders/1jlyoRt_qQXIq-_ndmROCmHEsQnmkdKV_. Newly archived 9 motion zips and 1 stock zip each had matching Drive SHA-256 readback.
- Character-motion limitation remains: no defensible WAN candidate under current CPU profile. Native workprint delivered for review instead; no claim of character-motion pass. Do not automatically proceed to Scene 03 or merge main.
