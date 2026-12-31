"""Romaji readings of Japanese titles for the JP / EN switch (core/romaji.py)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from core import romaji


def test_kana():
    assert romaji.kana("くまがいけんたろう") == "kumagaikentarou"
    assert romaji.kana("パーティー") == "paatii" and romaji.kana("ファン") == "fan" and romaji.kana("ちょっと") == "chotto"
    assert romaji.kana("しんいち") == "shin'ichi" and romaji.kana("熊") is None


def test_no_japanese():
    assert romaji.title("DIABOLIK LOVERS Vol.3") is None and romaji.title("") is None


@pytest.mark.skipif(romaji._tag("") is None, reason="fugashi + UniDic Lite not installed")
def test_titles():
    assert romaji.title("DIABOLIK LOVERS DAYLIGHT Vol.5 逆巻カナト") == "DIABOLIK LOVERS DAYLIGHT Vol.5 Sakamaki Kanato"
    assert romaji.title("BLOODY BOUQUET 下弦の章") == "BLOODY BOUQUET Kagen no Shou"     # Latin text is left alone
    assert romaji.title("ちょっと待って") == "Chotto Matte"
    assert romaji.title("後輩ちゃんを眠らせて") == "Kouhai-chan wo Nemurasete"
    assert romaji.title("あやかし奇譚～酒呑童子は「美酒」を嗜む～") == "Ayakashi Kitan ~ Shuten Douji wa “Bishu” wo Tashinamu ~"
    assert romaji.title("〈配信限定・特典付き〉") == "<Haishin Gentei Tokutentsuki>"
    # the CD's cast are spelled as the cast list has them, not as the dictionary guesses
    assert romaji.title("Vol.7 無神ユーマ CV.鈴木達央", (("鈴木達央", "Suzuki Tatsuhisa"),)).endswith("CV. Suzuki Tatsuhisa")
    assert romaji.title("[简体中文版] 诈骗师的陷阱") is None        # Chinese: no kana, unreadable words
