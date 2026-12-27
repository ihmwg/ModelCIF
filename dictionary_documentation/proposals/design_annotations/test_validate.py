"""Positive and negative regression tests for ModelCIF design annotations."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import gemmi
import ihm.dictionary

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from validate import ValidationError, companion_dictionary, validate_entry


def _write_and_validate(text: str, full: ihm.dictionary.Dictionary, comp: ihm.dictionary.Dictionary) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "case.cif"
        p.write_text(text)
        validate_entry(p, full, comp)


def _assert_fails(text: str, full: ihm.dictionary.Dictionary, comp: ihm.dictionary.Dictionary, label: str) -> None:
    try:
        _write_and_validate(text, full, comp)
    except (ValidationError, ihm.dictionary.ValidatorError, ValueError):
        return
    raise AssertionError(f"Expected validation failure for {label}")


def run_all(dict_path: str | Path) -> int:
    with open(dict_path) as fh:
        full = ihm.dictionary.read(fh)
    comp = companion_dictionary(full)

    examples = sorted(HERE.glob("example*.cif"))
    assert len(examples) == 4, f"Expected 4 examples, got {len(examples)}"
    for ex in examples:
        block = validate_entry(ex, full, comp)
        if ex.name == "example3_symmetry.cif":
            st = gemmi.make_structure_from_block(block)
            asm = gemmi.make_assembly(st.assemblies[0], st[0], gemmi.HowToNameCopiedChain.AddNumber)
            assert len(asm) == 7

    ex1 = (HERE / "example1_companion.cif").read_text()
    ex2 = (HERE / "example2_design_adherence.cif").read_text()
    ex3 = (HERE / "example3_symmetry.cif").read_text()
    ex4 = (HERE / "example4_future_proofing.cif").read_text()

    # Positive: 'other' condition with type_other_details and finite helical symmetry H
    _write_and_validate(
        ex1.replace("1 sequence 1 . hard", "1 other 1 . hard")
        .replace("_ma_design_condition.enforcement\n", "_ma_design_condition.enforcement\n_ma_design_condition.type_other_details\n")
        .replace("1 other 1 . hard", "1 other 1 . hard custom_tag")
        .replace("2 sequence_probability 1 . soft", "2 sequence_probability 1 . soft .")
        .replace("3 coordinate . 1 soft", "3 coordinate . 1 soft ."),
        full, comp,
    )
    helical = (
        ex3.replace("_ma_design_symmetry.circular_symmetry\n1 1 1 C 3", "_ma_design_symmetry.rotation_per_n_subunits\n_ma_design_symmetry.rise_per_n_subunits\n_ma_design_symmetry.number_of_operations\n1 1 1 H 90.0 2.0 3")
        .replace("loop_\n_pdbx_point_symmetry.entry_id\n_pdbx_point_symmetry.Schoenflies_symbol\n_pdbx_point_symmetry.circular_symmetry\ncyclic_assembly C 3\n#\n", "")
    )
    _write_and_validate(helical, full, comp)

    # Negative regression cases across companion, selectors, conditions, restraints, and symmetry
    negatives = [
        ("companion_forbids_qa", ex1 + "\nloop_\n_ma_qa_metric.id\n_ma_qa_metric.name\n_ma_qa_metric.type\n_ma_qa_metric.mode\n1 m other global\n#\n"),
        ("bad_poly_atom", ex1.replace("1 3 1 A 1 SER CA", "1 3 1 A 1 SER ZZZ")),
        ("bad_nonpoly_comp", ex1.replace("1 5 2 B ZN ZN", "1 5 2 B MG ZN")),
        ("unpopulated_feature", ex1.replace("5 atom non-polymer 'Catalytic Zn'", "5 atom non-polymer 'Catalytic Zn'\n6 residue polymer 'Unpopulated'")),
        ("prob_sum_gt_1", ex1.replace("3 2 2 LEU 0.0", "3 2 2 LEU 0.5")),
        ("other_missing_details", ex1.replace("1 sequence 1 . hard", "1 other 1 . hard")),
        ("both_data_and_restraint", ex1.replace("1 sequence 1 . hard", "1 sequence 1 1 hard")),
        ("template_range_outside", ex2.replace("1 1 1 A 1 2", "1 1 1 A 1 1\n2 1 2 H 1 1")),
        ("pair_same_feature", ex2.replace("1 5 6 7 4 6", "1 5 6 6 4 6")),
        ("pair_inverted_bounds", ex2.replace("1 5 6 7 4 6", "1 5 6 7 8 4")),
        ("duplicate_metric_link", ex2.replace("2 2 5 violation", "2 1 4 adherence")),
        ("improper_reflection_oper", ex3.replace("1 'identity operation'       1.0", "1 'identity operation'      -1.0")),
        ("unknown_oper_in_asm", ex3.replace("1 '3' A,B", "1 '9' A,B")),
        ("missing_helical_rise", helical.replace("1 1 1 H 90.0 2.0 3", "1 1 1 H 90.0 . 3")),
        ("bad_branched_monomer", ex4.replace("1 3 3 C 1 NAG C1", "1 3 3 C 9 NAG C1")),
        ("bad_branched_atom", ex4.replace("1 3 3 C 1 NAG C1", "1 3 3 C 1 NAG ZZZ")),
        ("negative_weight", ex4.replace("2 distance . 1 soft 2.5", "2 distance . 1 soft -1.0")),
        ("negative_tolerance", ex4.replace("1 3 2 1.0 2.0 3.0 0.5", "1 3 2 1.0 2.0 3.0 -0.2")),
        ("insert_after_multi_res", ex4.replace("1 1 1 A 1 1", "1 1 1 A 1 2")),
        ("reduction_on_non_distance", ex4.replace("2 distance . 1 soft 2.5", "2 covalent_bond . 1 soft 2.5")),
    ]
    for label, text in negatives:
        _assert_fails(text, full, comp, label)
    print(f"PASS {len(examples)} examples + 2 positive + {len(negatives)} negative cases")
    return 0


def test_design_annotations_suite() -> None:
    dict_path = os.environ.get("MODELCIF_DICT")
    assert dict_path, "Set MODELCIF_DICT to an assembled mmcif_ma.dic path"
    assert run_all(dict_path) == 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python test_validate.py <path/to/mmcif_ma.dic>")
    raise SystemExit(run_all(sys.argv[1]))
