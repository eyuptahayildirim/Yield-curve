"""TimesFM 2.5 ile getiri serisi tahmini — AYRI Python ortamında çalışır (Python 3.10+, timesfm 2.0.2).

Ana program (Python 3.9) bu dosyayı timesfm_env içindeki python.exe ile çağırır:
    python tahmin_timesfm.py girdi.json cikti.json
girdi:  {"seriler": [[değer|null, ...], ...], "ufuk": 60, "model": "<klasör ya da HF kimliği>",
         "max_context": 512}
çıktı:  {"nokta": [[ufuk değer], ...], "kantiller": [[[%10..%90] x ufuk], ...], "surum": ..., "sure_sn": ...}

Kurulum/yardım:
    python tahmin_timesfm.py --indir [klasör]   model ağırlıklarını Hugging Face'ten indirir
    python tahmin_timesfm.py --test             küçük bir deneme tahmini yapar

Model: google/timesfm-2.5-200m-pytorch (Apache-2.0). TimesFM 3.0 ağırlıkları ticari kullanıma kapalı
olduğu için kullanılmaz; paket timesfm==2.0.2'ye sabitlenir.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = "google/timesfm-2.5-200m-pytorch"
LOCAL = HERE / "modeller" / "timesfm-2.5-200m-pytorch"


def load_model(model_id: str, max_context: int, horizon: int):
    import numpy as np  # noqa: F401
    import timesfm

    try:
        import torch

        torch.set_float32_matmul_precision("high")
    except Exception:
        pass
    # Windows/CPU'da torch.compile derleyici ister; kapalı tutulur
    model = timesfm.TimesFM_2p5_200M_torch.from_pretrained(model_id, torch_compile=False)
    ctx = max(32, int(-(-max_context // 32) * 32))
    hz = max(128, int(-(-horizon // 128) * 128))
    model.compile(timesfm.ForecastConfig(
        max_context=ctx, max_horizon=hz, normalize_inputs=True, use_continuous_quantile_head=True,
        force_flip_invariance=True, infer_is_positive=True, fix_quantile_crossing=True,
        per_core_batch_size=32))
    return model


def forecast(model, series: list, horizon: int):
    import numpy as np

    inputs = []
    for s in series:
        a = np.array([np.nan if v is None else float(v) for v in s], dtype=float)
        # sondaki boşlukları son değerle doldur (model baştaki boşlukları atar, aradakileri doğrusal doldurur)
        ok = np.where(np.isfinite(a))[0]
        if len(ok) == 0:
            a = np.array([0.0, 0.0, 0.0])
        else:
            a = a[: ok[-1] + 1]
        inputs.append(a)
    point, quant = model.forecast(horizon=horizon, inputs=list(inputs))
    point = np.asarray(point)[:, :horizon]
    quant = np.asarray(quant)[:, :horizon, 1:]  # 0: ortalama, 1..9: %10..%90
    return point, quant


def main(argv: list[str]) -> int:
    if len(argv) >= 1 and argv[0] == "--indir":
        target = Path(argv[1]) if len(argv) > 1 else LOCAL
        target.mkdir(parents=True, exist_ok=True)
        from huggingface_hub import snapshot_download

        print(f"{REPO} indiriliyor -> {target} (yaklaşık 1 GB) ...", flush=True)
        snapshot_download(REPO, local_dir=str(target), allow_patterns=["model.safetensors", "config.json"])
        ok = (target / "model.safetensors").exists()
        print("tamam" if ok else "model.safetensors bulunamadı", flush=True)
        return 0 if ok else 1
    if len(argv) >= 1 and argv[0] == "--test":
        import math

        model_id = str(LOCAL) if (LOCAL / "model.safetensors").exists() else REPO
        t0 = time.time()
        m = load_model(model_id, 256, 20)
        s = [40 + 2 * math.sin(k / 9.0) + 0.01 * k for k in range(250)]
        p, q = forecast(m, [s], 20)
        print(f"TimesFM çalışıyor: model {model_id}, {time.time() - t0:.0f} sn; son değer {s[-1]:.2f}, "
              f"20 gün sonrası {p[0, -1]:.2f} (%10-%90: {q[0, -1, 0]:.2f}-{q[0, -1, -1]:.2f})", flush=True)
        return 0
    if len(argv) != 2:
        print(__doc__)
        return 2
    fin, fout = Path(argv[0]), Path(argv[1])
    d = json.loads(fin.read_text(encoding="utf-8"))
    t0 = time.time()
    H = int(d.get("ufuk", 60))
    model_id = d.get("model") or (str(LOCAL) if (LOCAL / "model.safetensors").exists() else REPO)
    m = load_model(model_id, int(d.get("max_context", 512)), H)
    point, quant = forecast(m, d["seriler"], H)
    try:
        from importlib.metadata import version

        ver = version("timesfm")
    except Exception:
        ver = "?"
    fout.write_text(json.dumps({"nokta": point.round(6).tolist(), "kantiller": quant.round(6).tolist(),
                                "surum": ver, "model": model_id, "sure_sn": round(time.time() - t0, 1)}),
                    encoding="utf-8")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    sys.exit(main(sys.argv[1:]))
