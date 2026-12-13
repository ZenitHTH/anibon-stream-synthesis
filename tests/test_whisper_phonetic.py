import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from process.whisper_phonetic import normalize_phonetic_thai, sliding_phonetic_match


def test_normalize_phonetic_thai_strips_tones_punct_and_collapses_homophones():
    norm = normalize_phonetic_thai("ข่าว! คณะ ซื้อ ศพ พี่ ภพ ทหาร ฑีฆา ญาติ ณ นคร รัก ฬา ABC")
    assert norm == "คาวคนะสือสพพีพพทหาลทีคายาตินนคลลักลาabc"


def test_sliding_phonetic_match_handles_tone_and_homophone_drift():
    ref = normalize_phonetic_thai("สวัสดีทุกคนครับวันนี้อาคารุยมาก")
    probe = normalize_phonetic_thai("สะหวัดดีทูกคนครับวันนี้อาคาลุย")
    match_len, ref_idx = sliding_phonetic_match(probe, ref)
    assert match_len >= 12
    assert ref_idx >= 0


def test_sliding_phonetic_match_empty_inputs():
    assert sliding_phonetic_match("", "สวัสดี") == (0, -1)
    assert sliding_phonetic_match("สวัสดี", "") == (0, -1)
