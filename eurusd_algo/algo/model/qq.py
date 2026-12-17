"""QQ eşitliği testi (Wang & Busemeyer 2013; Wang, Solloway, Shiffrin & Busemeyer, PNAS 2014).

Ankette iki evet/hayır sorusu A ve B iki farklı sırayla sorulur. Kuantum
(projeksiyon) modelleri, sıra cevapları değiştirse bile şu eşitliği öngörür:

    q = [p(A evet, B hayır) + p(A hayır, B evet)]_{A önce}
      − [p(B evet, A hayır) + p(B hayır, A evet)]_{B önce}  = 0

yani "iki cevabın uyuşmama olasılığı" sıradan bağımsızdır. Klasik bir model
sıra etkisini ancak ek parametrelerle üretir ve bu kısıtı kendiliğinden
sağlamaz; bu yüzden test, sıra etkisinin "kuantum tipi" olup olmadığını ayırır.

Piyasaya uyarlama: her özellik bir "soru", cevabı olayın yönü (z > 0 = evet).
Bir çift için iki olayın da son `lookback` bar içinde başladığı anlara bakılır
ve hangisinin önce başladığına göre iki gruba ayrılır. Örnekler birbirine
yakın olmasın diye sadece ikinci olayın başladığı bar (olay başlangıcı) sayılır.

Okuma:
  |q_z| ≥ 2                      → QQ ihlali: sıra etkisi projeksiyon modeliyle açıklanamaz
  sıra etkisi |z| ≥ 2, |q_z| < 2 → sıra etkisi var ve QQ ile uyumlu
  ikisi de < 2                   → bu çiftte sıra fark etmiyor

ÖNEMLİ SINIR: ankette soru sırasını deneyci rastgele seçer; piyasada olayların
sırasını kimse rastgele seçmez ve özellikler birbirine mekanik olarak bağlıdır
(ör. momentum ve ortalamadan sapma aynı fiyattan hesaplanır). Bu yüzden burada
"QQ ile uyumlu" sonucu kuantum yapının kanıtı değildir: klasik sentetik veride
de birkaç çift bu sonucu verir. Gerçek veriyi değerlendirirken sentetik verideki
sayılarla karşılaştır; anlamlı olan, gerçek veride bundan belirgin farklı bir tablo.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..features import FEATURES


def _diff(p1, n1, p2, n2):
    se = np.sqrt(p1 * (1 - p1) / max(n1, 1) + p2 * (1 - p2) / max(n2, 1))
    d = p1 - p2
    return float(d), float(d / se) if se > 0 else float("nan")


def qq_test(f: pd.DataFrame, lookback: int, min_n: int = 30) -> dict:
    rows = []
    for a_i, A in enumerate(FEATURES):
        for B in FEATURES[a_i + 1:]:
            ageA, ageB = f[f"age_{A}"], f[f"age_{B}"]
            sA, sB = f[f"sign_{A}"], f[f"sign_{B}"]
            if (sA == 0).all() or (sB == 0).all():
                continue
            # ikinci olayın başladığı bar: biri yaş 0 ve bir önceki barda değil, diğeri 1..lookback
            onsetA = (ageA == 0) & (ageA.shift(1) != 0)
            onsetB = (ageB == 0) & (ageB.shift(1) != 0)
            ab = onsetB & (ageA >= 1) & (ageA <= lookback)   # A önce, sonra B
            ba = onsetA & (ageB >= 1) & (ageB <= lookback)   # B önce, sonra A
            n_ab, n_ba = int(ab.sum()), int(ba.sum())
            if min(n_ab, n_ba) < min_n:
                continue
            yesA_ab, yesA_ba = float((sA[ab] > 0).mean()), float((sA[ba] > 0).mean())
            dis_ab = float((sA[ab] != sB[ab]).mean())
            dis_ba = float((sA[ba] != sB[ba]).mean())
            order_eff, order_z = _diff(yesA_ab, n_ab, yesA_ba, n_ba)
            q, q_z = _diff(dis_ab, n_ab, dis_ba, n_ba)
            if abs(q_z) >= 2:
                verdict = "QQ ihlali"
            elif abs(order_z) >= 2:
                verdict = "sıra etkisi var, QQ ile uyumlu"
            else:
                verdict = "sıra etkisi yok"
            rows.append({"pair": f"{A}|{B}", "n_A_first": n_ab, "n_B_first": n_ba,
                         "order_effect": round(order_eff, 4), "order_z": round(order_z, 2),
                         "q": round(q, 4), "q_z": round(q_z, 2), "verdict": verdict})
    counts = pd.Series([r["verdict"] for r in rows]).value_counts().to_dict() if rows else {}
    return {"pairs": rows, "summary": counts}
