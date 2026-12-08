"""Tests for closed-world knowledge gate prompt rule and Turn-2 follow-up formatter."""

from process.prompts import CLOSED_WORLD_GATE_RULE, format_resolved_knowledge_followup


def test_closed_world_rule_and_followup_formatting():
    assert "rejected_unknown" in CLOSED_WORLD_GATE_RULE
    assert "Coherence check" in CLOSED_WORLD_GATE_RULE
    assert "GLOSSARY" in CLOSED_WORLD_GATE_RULE
    assert "WORLD_IDENTITY" in CLOSED_WORLD_GATE_RULE
    assert "HEADLINE-BLOCKING" in CLOSED_WORLD_GATE_RULE
    assert "ASR SPELLING DRIFT" in CLOSED_WORLD_GATE_RULE
    assert "multi-word Thai clauses" in CLOSED_WORLD_GATE_RULE
    msg = format_resolved_knowledge_followup(
        [{"word": "ชีชุน", "meaning": "เจียซีชุน (Jia Xichun)"}],
        ["# Limbus Company\nเจียซีชุน (Jia Xichun)"],
    )
    assert "ชีชุน" in msg
    assert "เจียซีชุน (Jia Xichun)" in msg
    assert "# Limbus Company" in msg
    assert "Coherence check" in msg
    assert "status='ok'" in msg


def test_followup_formatting_multiple_items_and_empty_snippets():
    msg = format_resolved_knowledge_followup(
        [
            {"word": "คำ1", "meaning": "ความหมาย1"},
            {"word": "คำ2", "meaning": "ความหมาย2"},
        ],
        [],
    )
    assert "คำ1: ความหมาย1" in msg
    assert "คำ2: ความหมาย2" in msg
    assert "All terms are now known. Output status='ok'." in msg


def test_closed_world_gate_rule_avoids_ok_collapse_and_requires_do_not_guess():
    assert 'Default to status="ok"' not in CLOSED_WORLD_GATE_RULE
    assert "Default to status='ok'" not in CLOSED_WORLD_GATE_RULE
    assert 'set status="ok"' not in CLOSED_WORLD_GATE_RULE
    assert "well-known global brands" not in CLOSED_WORLD_GATE_RULE
    assert "your own reliable knowledge" not in CLOSED_WORLD_GATE_RULE
    assert "DO NOT guess" in CLOSED_WORLD_GATE_RULE
    assert "headline" in CLOSED_WORLD_GATE_RULE.lower()
