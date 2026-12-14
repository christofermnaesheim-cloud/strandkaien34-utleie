"""Norske helligdager (offentlige høytidsdager) – brukes for helligdagstillegg i timelisten."""
import datetime
from functools import lru_cache


def _paske(aar):
    a, b, c = aar % 19, aar // 100, aar % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25; g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mnd = (h + l - 7 * m + 114) // 31; dag = (h + l - 7 * m + 114) % 31 + 1
    return datetime.date(aar, mnd, dag)


@lru_cache(maxsize=None)
def helligdager(aar):
    p = _paske(aar); d = datetime.timedelta
    return {
        datetime.date(aar, 1, 1): "1. nyttårsdag", p - d(3): "Skjærtorsdag", p - d(2): "Langfredag", p: "1. påskedag",
        p + d(1): "2. påskedag", datetime.date(aar, 5, 1): "Arbeidernes dag", datetime.date(aar, 5, 17): "Grunnlovsdag",
        p + d(39): "Kristi himmelfartsdag", p + d(49): "1. pinsedag", p + d(50): "2. pinsedag",
        datetime.date(aar, 12, 25): "1. juledag", datetime.date(aar, 12, 26): "2. juledag",
    }


def er_helligdag(dato):
    return helligdager(dato.year).get(dato)
