"""Validate ModelCIF design annotation entries against dictionary, profile, and semantic rules."""

from __future__ import annotations

import copy
import itertools
import math
import re
import sys
from collections.abc import Mapping
from pathlib import Path

import gemmi
import ihm.dictionary

__all__ = ["ValidationError", "companion_dictionary", "validate_entry"]


class ValidationError(ValueError):
    """Raised when a ModelCIF design entry violates profile or semantic rules."""


_POS_TYPES = frozenset({"coordinate", "internal_coordinate", "centroid"})
_PAIR_TYPES = frozenset({"distance", "covalent_bond", "base_pair", "hbond_pair"})
_RESTRAINT_TYPES = _POS_TYPES | _PAIR_TYPES
_ALLOWED_FEATURES: dict[str, frozenset[str]] = {
    **dict.fromkeys(
        (
            "sequence", "sequence_allow", "sequence_disallow", "sequence_probability",
            "n_terminus", "c_terminus", "five_prime_end", "three_prime_end",
            "secondary_structure", "na_secondary_structure",
            "expandable_segment", "coordinate_source", "base_pair",
        ),
        frozenset({"residue"}),
    ),
    **dict.fromkeys(
        (
            "hotspot", "hbond_role", "pi_stacking", "pi_cation", "salt_bridge",
            "hydrophobic", "metal_coordination", "covalent_bond", "hbond_pair",
        ),
        frozenset({"atom", "residue"}),
    ),
    "coordinate": frozenset({"atom"}),
    "internal_coordinate": frozenset({"atom"}),
    "centroid": frozenset({"atom", "residue", "entity instance"}),
    "distance": frozenset({"atom", "residue", "entity instance"}),
    "symmetry": frozenset({"entity instance"}),
    "other": frozenset({"atom", "residue", "entity instance"}),
}
_INT_RANGE_RE = re.compile(r"^(\d+)-(\d+)$")


def _present(v: object) -> bool:
    return v is not None and not isinstance(v, bool) and v not in ("", ".", "?")


def _int(v: object, ctx: str, *, min_val: int | None = None) -> int:
    if not _present(v):
        raise ValidationError(f"{ctx}: missing integer")
    try:
        out = int(str(v))
    except ValueError as exc:
        raise ValidationError(f"{ctx}: invalid integer {v!r}") from exc
    if min_val is not None and out < min_val:
        raise ValidationError(f"{ctx}: must be >= {min_val}, got {out}")
    return out


def _float(v: object, ctx: str, *, min_val: float | None = None) -> float:
    if not _present(v):
        raise ValidationError(f"{ctx}: missing float")
    try:
        out = float(str(v))
    except ValueError as exc:
        raise ValidationError(f"{ctx}: invalid float {v!r}") from exc
    if not math.isfinite(out) or (min_val is not None and out < min_val):
        raise ValidationError(f"{ctx}: out-of-range float {v!r}")
    return out


def _rows(tables: Mapping[str, dict[str, list]], cat: str) -> list[dict]:
    cols = tables.get(cat)
    return [dict(zip(cols, row)) for row in zip(*cols.values())] if cols else []


def _parse_oper_expr(expr: str, ctx: str) -> tuple[set[str], int]:
    text = str(expr).strip()
    if not text:
        raise ValidationError(f"{ctx}: empty oper_expression")
    if "(" in text or ")" in text:
        groups_raw = re.findall(r"\(([^()]+)\)", text)
        if not groups_raw or "".join(f"({g})" for g in groups_raw) != re.sub(r"\s+", "", text):
            raise ValidationError(f"{ctx}: malformed oper_expression {expr!r}")
    else:
        groups_raw = [text]
    refs: set[str] = set()
    combos = 1
    for grp in groups_raw:
        expanded: list[str] = []
        for tok in (t.strip() for t in grp.split(",")):
            if not tok:
                raise ValidationError(f"{ctx}: empty token in {expr!r}")
            m = _INT_RANGE_RE.match(tok)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if a > b:
                    raise ValidationError(f"{ctx}: inverted range {tok!r}")
                expanded.extend(str(i) for i in range(a, b + 1))
            else:
                expanded.append(tok)
        refs.update(expanded)
        combos *= len(expanded)
    return refs, combos


def _check_proper_oper(row: Mapping[str, object], ctx: str, tol: float = 1e-3) -> None:
    keys = [f"matrix[{i}][{j}]" for i in (1, 2, 3) for j in (1, 2, 3)] + [f"vector[{i}]" for i in (1, 2, 3)]
    present = [k for k in keys if _present(row.get(k))]
    if not present:
        return
    if len(present) != len(keys):
        raise ValidationError(f"{ctx}: incomplete rigid operator")
    r = [[_float(row[f"matrix[{i}][{j}]"], f"{ctx}.matrix[{i}][{j}]") for j in (1, 2, 3)] for i in (1, 2, 3)]
    for i in (1, 2, 3):
        _float(row[f"vector[{i}]"], f"{ctx}.vector[{i}]")
    for i, j in itertools.product(range(3), repeat=2):
        dot = sum(r[k][i] * r[k][j] for k in range(3))
        if abs(dot - (1.0 if i == j else 0.0)) > tol:
            raise ValidationError(f"{ctx}: rotation matrix is not orthonormal")
    det = (
        r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1])
        - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0])
        + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0])
    )
    if abs(det - 1.0) > tol:
        raise ValidationError(f"{ctx}: rotation matrix must be proper (det=+1), got {det:.4f}")


def companion_dictionary(full: ihm.dictionary.Dictionary) -> ihm.dictionary.Dictionary:
    """Return a copy of the dictionary relaxing deposition-only categories for companions."""
    draft = copy.copy(full)
    draft.categories = full.categories.copy()
    for name in ("ma_model_list", "ma_protocol_step"):
        draft.categories[name] = copy.copy(full.categories[name])
        draft.categories[name].mandatory = False
    return draft


def validate_entry(
    path: str | Path,
    full_dict: ihm.dictionary.Dictionary,
    companion_dict: ihm.dictionary.Dictionary | None = None,
    *,
    profile: str = "auto",
) -> gemmi.cif.Block:
    """Validate a ModelCIF design entry against dictionary, profile, and semantic rules."""
    if profile not in ("auto", "full", "companion"):
        raise ValueError(f"Unsupported profile {profile!r}")
    cif_path = Path(path)
    doc = gemmi.cif.read_file(str(cif_path))
    if not len(doc):
        raise ValidationError(f"{cif_path.name}: no data blocks")
    blocks = list(doc)
    tables_list = [{n[1:-1]: b.get_mmcif_category(n) for n in b.get_mmcif_category_names()} for b in blocks]

    is_comp = [
        ("atom_site" not in t and "ma_model_list" not in t) if profile == "auto" else profile == "companion"
        for t in tables_list
    ]
    if any(is_comp) and not all(is_comp):
        raise ValidationError(f"{cif_path.name}: mixed companion and full data blocks")
    if all(is_comp):
        for b, t in zip(blocks, tables_list):
            forbidden = [k for k in t if k in ("atom_site", "ma_model_list") or k.startswith(("ma_qa_metric", "ma_energy_estimates"))]
            if forbidden:
                raise ValidationError(f"{cif_path.name} ({b.name}): companion forbids {', '.join(sorted(forbidden))}")
        active = companion_dict or companion_dictionary(full_dict)
    else:
        active = full_dict

    with cif_path.open() as fh:
        active.validate(fh)
    for tables in tables_list:
        _validate_block_semantics(tables)
    return blocks[0]


def _validate_block_semantics(tables: dict[str, dict[str, list]]) -> None:
    for name, cols in tables.items():
        if "ordinal_id" in cols and len(cols["ordinal_id"]) != len(set(cols["ordinal_id"])):
            raise ValidationError(f"{name}: duplicate ordinal_id")

    chains = {r["id"]: r["entity_id"] for r in _rows(tables, "struct_asym")}
    entity_types = {str(r["id"]): str(r["type"]) for r in _rows(tables, "entity") if _present(r.get("id"))}
    nonpoly_comps = {str(r["entity_id"]): str(r["comp_id"]) for r in _rows(tables, "pdbx_entity_nonpoly")}
    branch_mons = {
        (str(r["entity_id"]), _int(r["num"], "pdbx_entity_branch_list.num", min_val=1)): str(r["comp_id"])
        for r in _rows(tables, "pdbx_entity_branch_list")
    }
    residues: set[tuple[str, int, str]] = set()
    seq_nums: dict[str, set[int]] = {}
    for r in _rows(tables, "entity_poly_seq"):
        n = _int(r["num"], "entity_poly_seq.num", min_val=1)
        residues.add((r["entity_id"], n, r["mon_id"]))
        seq_nums.setdefault(r["entity_id"], set()).add(n)
    cc_atoms: dict[str, set[str]] = {}
    for r in _rows(tables, "chem_comp_atom"):
        cc_atoms.setdefault(r["comp_id"], set()).add(r["atom_id"])
    model_ids = {str(r["ordinal_id"]) for r in _rows(tables, "ma_model_list")}

    features: dict[str, str] = {}
    for r in _rows(tables, "ma_feature_list"):
        fid = str(r["feature_id"])
        if fid in features:
            raise ValidationError(f"ma_feature_list: duplicate feature_id {fid!r}")
        features[fid] = r["feature_type"]

    res_pos: dict[str, set[tuple[str, int]]] = {}
    inst_asyms: dict[str, set[str]] = {}
    seen_fids: set[str] = set()

    def _req_feat(fid: str, kind: str, cat: str) -> None:
        seen_fids.add(fid)
        if fid not in features or features[fid] != kind:
            raise ValidationError(f"{cat} (feature_id={fid}): expected feature_type {kind!r}")

    def _req_chain(asym: object, eid: object | None, cat: str) -> str:
        if asym not in chains:
            raise ValidationError(f"{cat}: unknown asym_id {asym!r}")
        actual = chains[asym]
        if eid is not None and _present(eid) and actual != eid:
            raise ValidationError(f"{cat}: asym {asym!r} belongs to entity {actual!r}, got {eid!r}")
        return actual

    for r in _rows(tables, "ma_poly_residue_range_feature"):
        fid = str(r["feature_id"])
        _req_feat(fid, "residue", "ma_poly_residue_range_feature")
        eid = _req_chain(r["asym_id"], r["entity_id"], "ma_poly_residue_range_feature")
        a, b = _int(r["seq_id_begin"], "seq_id_begin", min_val=1), _int(r["seq_id_end"], "seq_id_end", min_val=1)
        if a > b or not set(range(a, b + 1)).issubset(seq_nums.get(eid, set())):
            raise ValidationError(f"ma_poly_residue_range_feature (feature_id={fid}): invalid range {a}..{b}")
        res_pos.setdefault(fid, set()).update((r["asym_id"], n) for n in range(a, b + 1))

    for r in _rows(tables, "ma_poly_residue_feature"):
        fid = str(r["feature_id"])
        _req_feat(fid, "residue", "ma_poly_residue_feature")
        eid = _req_chain(r["label_asym_id"], r.get("label_entity_id"), "ma_poly_residue_feature")
        seq = _int(r["label_seq_id"], "label_seq_id", min_val=1)
        if (eid, seq, r["label_comp_id"]) not in residues:
            raise ValidationError(f"ma_poly_residue_feature (feature_id={fid}): residue not in entity_poly_seq")
        res_pos.setdefault(fid, set()).add((r["label_asym_id"], seq))

    for r in _rows(tables, "ma_poly_atom_feature"):
        fid = str(r["feature_id"])
        _req_feat(fid, "atom", "ma_poly_atom_feature")
        eid = _req_chain(r["asym_id"], r["entity_id"], "ma_poly_atom_feature")
        seq = _int(r["seq_id"], "seq_id", min_val=1)
        if (eid, seq, r["comp_id"]) not in residues:
            raise ValidationError(f"ma_poly_atom_feature (feature_id={fid}): residue not in entity_poly_seq")
        if r["comp_id"] in cc_atoms and r["atom_id"] not in cc_atoms[r["comp_id"]]:
            raise ValidationError(f"ma_poly_atom_feature (feature_id={fid}): unknown atom {r['atom_id']!r} for {r['comp_id']!r}")

    for r in _rows(tables, "ma_non_poly_atom_feature"):
        fid = str(r["feature_id"])
        _req_feat(fid, "atom", "ma_non_poly_atom_feature")
        eid = _req_chain(r["asym_id"], r["entity_id"], "ma_non_poly_atom_feature")
        if entity_types.get(str(eid)) == "polymer" or nonpoly_comps.get(str(eid)) != r["comp_id"]:
            raise ValidationError(f"ma_non_poly_atom_feature (feature_id={fid}): entity/comp mismatch with pdbx_entity_nonpoly")
        if r["comp_id"] in cc_atoms and r["atom_id"] not in cc_atoms[r["comp_id"]]:
            raise ValidationError(f"ma_non_poly_atom_feature (feature_id={fid}): unknown atom {r['atom_id']!r} for {r['comp_id']!r}")

    for r in _rows(tables, "ma_branched_atom_feature"):
        fid = str(r["feature_id"])
        _req_feat(fid, "atom", "ma_branched_atom_feature")
        eid = _req_chain(r["asym_id"], r["entity_id"], "ma_branched_atom_feature")
        num = _int(r["num"], "ma_branched_atom_feature.num", min_val=1)
        if entity_types.get(str(eid)) != "branched" or branch_mons.get((str(eid), num)) != r["comp_id"]:
            raise ValidationError(f"ma_branched_atom_feature (feature_id={fid}): entity/num/comp mismatch with pdbx_entity_branch_list")
        if r["comp_id"] in cc_atoms and r["atom_id"] not in cc_atoms[r["comp_id"]]:
            raise ValidationError(f"ma_branched_atom_feature (feature_id={fid}): unknown atom {r['atom_id']!r} for {r['comp_id']!r}")

    for r in _rows(tables, "ma_atom_feature"):
        _req_feat(str(r["feature_id"]), "atom", "ma_atom_feature")
    for r in _rows(tables, "ma_entity_instance_feature"):
        fid = str(r["feature_id"])
        _req_feat(fid, "entity instance", "ma_entity_instance_feature")
        _req_chain(r["label_asym_id"], None, "ma_entity_instance_feature")
        inst_asyms.setdefault(fid, set()).add(r["label_asym_id"])

    if set(features) - seen_fids:
        raise ValidationError(f"ma_feature_list: unpopulated feature_id(s): {sorted(set(features) - seen_fids)}")

    conds: dict[str, tuple[str, bool, str | None]] = {}
    for r in _rows(tables, "ma_design_condition"):
        cid, ctype = str(r["id"]), r["type"]
        if cid in conds:
            raise ValidationError(f"ma_design_condition: duplicate id {cid!r}")
        if (ctype == "other") != _present(r.get("type_other_details")):
            raise ValidationError(f"ma_design_condition ({cid}): type_other_details required iff type == 'other'")
        has_d, has_r = _present(r.get("data_id")), _present(r.get("restraint_id"))
        if has_d == has_r or (ctype != "other" and has_r != (ctype in _RESTRAINT_TYPES)):
            raise ValidationError(f"ma_design_condition ({cid}): invalid data_id/restraint_id pairing for {ctype!r}")
        if _present(r.get("weight")):
            _float(r.get("weight"), f"ma_design_condition ({cid}).weight", min_val=0.0)
        conds[cid] = (ctype, has_r, str(r["model_id"]) if _present(r.get("model_id")) else None)

    def _req_cond(cid: str, fid: str, cat: str) -> tuple[str, bool, str | None]:
        if cid not in conds or fid not in features:
            raise ValidationError(f"{cat}: unknown condition_id {cid!r} or feature_id {fid!r}")
        ctype = conds[cid][0]
        if features[fid] not in _ALLOWED_FEATURES.get(ctype, set()):
            raise ValidationError(f"{cat} ({cid}): feature_type {features[fid]!r} incompatible with {ctype!r}")
        return conds[cid]

    for r in _rows(tables, "ma_design_position_restraint"):
        cid, fid = str(r["condition_id"]), str(r["feature_id"])
        ctype, is_rest, _ = _req_cond(cid, fid, "ma_design_position_restraint")
        if ctype not in _POS_TYPES and not (ctype == "other" and is_rest):
            raise ValidationError(f"ma_design_position_restraint ({cid}): invalid condition type {ctype!r}")
        for axis in ("Cartn_x", "Cartn_y", "Cartn_z"):
            _float(r.get(axis), f"ma_design_position_restraint.{axis}")
        if _present(r.get("tolerance")):
            _float(r.get("tolerance"), "ma_design_position_restraint.tolerance", min_val=0.0)
        has_fg = _present(r.get("frame_group_id"))
        if ctype == "internal_coordinate":
            _int(r.get("frame_group_id"), "frame_group_id", min_val=1)
        elif has_fg:
            if ctype != "other":
                raise ValidationError(f"ma_design_position_restraint ({cid}): frame_group_id only for internal_coordinate")
            _int(r.get("frame_group_id"), "frame_group_id", min_val=1)

    tpl_maps = {
        str(r["id"]): (r["target_asym_id"], _int(r["target_seq_id_begin"], "target_seq_id_begin", min_val=1), _int(r["target_seq_id_end"], "target_seq_id_end", min_val=1))
        for r in _rows(tables, "ma_target_template_poly_mapping")
    }
    shared_p: dict[tuple[str, int], float] = {}
    model_p: dict[tuple[str, tuple[str, int]], float] = {}
    seen_p: set[tuple[str, tuple[str, int], str]] = set()
    p_models = set(model_ids)
    for r in _rows(tables, "ma_design_feature_condition"):
        cid, fid = str(r["condition_id"]), str(r["feature_id"])
        ctype, is_rest, c_model = _req_cond(cid, fid, "ma_design_feature_condition")
        if ctype in _RESTRAINT_TYPES or ctype == "symmetry" or (ctype == "other" and is_rest):
            raise ValidationError(f"ma_design_feature_condition ({cid}): invalid type {ctype!r}")
        if ctype in ("sequence", "sequence_allow", "sequence_disallow", "sequence_probability") and not _present(r.get("comp_id")):
            raise ValidationError(f"ma_design_feature_condition ({cid}): {ctype} requires comp_id")
        if _present(r.get("probability")) != (ctype == "sequence_probability"):
            raise ValidationError(f"ma_design_feature_condition ({cid}): probability allowed/required iff sequence_probability")
        if ctype == "sequence_probability":
            p = _float(r.get("probability"), "probability", min_val=0.0)
            if p > 1.0:
                raise ValidationError(f"ma_design_feature_condition ({cid}): probability {p} > 1")
            for pos in res_pos.get(fid, ()):
                key = (cid, pos, str(r["comp_id"]))
                if key in seen_p:
                    raise ValidationError(f"ma_design_feature_condition ({cid}): duplicate probability {key}")
                seen_p.add(key)
                if c_model is None:
                    shared_p[pos] = shared_p.get(pos, 0.0) + p
                else:
                    p_models.add(c_model)
                    model_p[(c_model, pos)] = model_p.get((c_model, pos), 0.0) + p
        hlmin, hlmax = _present(r.get("length_min")), _present(r.get("length_max"))
        if ctype == "expandable_segment" and not (hlmin and hlmax):
            raise ValidationError(f"ma_design_feature_condition ({cid}): expandable_segment requires length_min/max")
        lmin = _int(r.get("length_min"), "length_min", min_val=0) if hlmin else None
        lmax = _int(r.get("length_max"), "length_max", min_val=0) if hlmax else None
        if lmin is not None and lmax is not None and lmin > lmax:
            raise ValidationError(f"ma_design_feature_condition ({cid}): length_min > length_max")
        if _present(r.get("segment_anchor_mode")):
            mode = str(r["segment_anchor_mode"])
            if ctype != "expandable_segment":
                raise ValidationError(f"ma_design_feature_condition ({cid}): segment_anchor_mode only valid for expandable_segment")
            if mode in ("insert_before", "insert_after") and len(res_pos.get(fid, ())) != 1:
                raise ValidationError(f"ma_design_feature_condition ({cid}): {mode!r} requires a single-residue anchor")
        if ctype == "coordinate_source" or _present(r.get("template_mapping_id")):
            mid = str(r.get("template_mapping_id"))
            if mid not in tpl_maps or not res_pos.get(fid):
                raise ValidationError(f"ma_design_feature_condition ({cid}): invalid template_mapping_id {mid!r}")
            ta, tb, te = tpl_maps[mid]
            if any(a != ta or not (tb <= s <= te) for a, s in res_pos[fid]):
                raise ValidationError(f"ma_design_feature_condition ({cid}): selection outside template mapping {mid}")

    for pos in set(shared_p) | {p for _, p in model_p}:
        st = shared_p.get(pos, 0.0)
        if st > 1.0 + 1e-6 or any(st + model_p.get((m, pos), 0.0) > 1.0 + 1e-6 for m in p_models):
            raise ValidationError(f"sequence_probability at {pos}: sum exceeds 1.0")

    for r in _rows(tables, "ma_design_pair_restraint"):
        cid, f1, f2 = str(r["condition_id"]), str(r["feature_id_1"]), str(r["feature_id_2"])
        ctype, is_rest, _ = _req_cond(cid, f1, "ma_design_pair_restraint")
        _req_cond(cid, f2, "ma_design_pair_restraint")
        if f1 == f2 or (ctype not in _PAIR_TYPES and not (ctype == "other" and is_rest)):
            raise ValidationError(f"ma_design_pair_restraint ({cid}): invalid endpoints or type {ctype!r}")
        ht, hl, hu = _present(r.get("target_distance")), _present(r.get("distance_lower_limit")), _present(r.get("distance_upper_limit"))
        if ht:
            _float(r.get("target_distance"), "target_distance", min_val=0.0)
        lo = _float(r.get("distance_lower_limit"), "distance_lower_limit", min_val=0.0) if hl else None
        hi = _float(r.get("distance_upper_limit"), "distance_upper_limit", min_val=0.0) if hu else None
        if lo is not None and hi is not None and lo > hi:
            raise ValidationError(f"ma_design_pair_restraint ({cid}): lower_limit > upper_limit")
        if ctype == "distance" and ht == (hl or hu):
            raise ValidationError(f"ma_design_pair_restraint ({cid}): set target_distance XOR bounds")
        if _present(r.get("distance_reduction")) and ctype not in ("distance", "other"):
            raise ValidationError(f"ma_design_pair_restraint ({cid}): distance_reduction only valid for distance/other")

    links = [(str(r["metric_id"]), str(r["condition_id"]), str(r["relation_type"])) for r in _rows(tables, "ma_design_metric_link")]
    if len(links) != len(set(links)):
        raise ValidationError("ma_design_metric_link: duplicate (metric_id, condition_id, relation_type)")

    oper_rows = {str(r["id"]): r for r in _rows(tables, "pdbx_struct_oper_list")}
    for oid, row in oper_rows.items():
        _check_proper_oper(row, f"pdbx_struct_oper_list ({oid})")
    asm_gens: dict[str, list[tuple[set[str], int]]] = {}
    for r in _rows(tables, "pdbx_struct_assembly_gen"):
        aid = str(r["assembly_id"])
        refs, n_ops = _parse_oper_expr(r["oper_expression"], f"pdbx_struct_assembly_gen ({aid})")
        if refs - oper_rows.keys():
            raise ValidationError(f"pdbx_struct_assembly_gen ({aid}): unknown oper_id(s) {sorted(refs - oper_rows.keys())}")
        asm_gens.setdefault(aid, []).append(({a.strip() for a in str(r["asym_id_list"]).split(",") if a.strip()}, n_ops))

    seen_sym: set[str] = set()
    for r in _rows(tables, "ma_design_symmetry"):
        cid, fid, sym = str(r["condition_id"]), str(r["feature_id"]), str(r["symbol"])
        ctype, _, _ = _req_cond(cid, fid, "ma_design_symmetry")
        if ctype != "symmetry" or cid in seen_sym or not inst_asyms.get(fid):
            raise ValidationError(f"ma_design_symmetry ({cid}): invalid symmetry condition or reference unit")
        seen_sym.add(cid)
        if sym == "C":
            expected = _int(r.get("circular_symmetry"), "circular_symmetry", min_val=1)
        elif sym == "D":
            expected = 2 * _int(r.get("circular_symmetry"), "circular_symmetry", min_val=2)
        elif sym in ("T", "O", "I"):
            expected = {"T": 12, "O": 24, "I": 60}[sym]
        elif sym == "H":
            expected = _int(r.get("number_of_operations"), "number_of_operations", min_val=1)
            _float(r.get("rotation_per_n_subunits"), "rotation_per_n_subunits")
            _float(r.get("rise_per_n_subunits"), "rise_per_n_subunits")
        else:
            raise ValidationError(f"ma_design_symmetry ({cid}): unsupported symbol {sym!r}")
        if asm_gens:
            ref = inst_asyms[fid]
            if not any(any(asyms & ref for asyms, _ in gens) for gens in asm_gens.values()):
                raise ValidationError(f"ma_design_symmetry ({cid}): no assembly references {sorted(ref)}")
            if all(sum(n for asyms, n in gens if asyms & ref) < expected and sum(len(asyms) * n for asyms, n in gens) < expected * len(ref) for gens in asm_gens.values()):
                raise ValidationError(f"ma_design_symmetry ({cid}): assembly has fewer copies than {expected}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        raise SystemExit("Usage: python validate.py <path/to/mmcif_ma.dic>")
    with open(args[0]) as fh:
        full = ihm.dictionary.read(fh)
    companion = companion_dictionary(full)
    examples = sorted(Path(__file__).parent.glob("example*.cif"))
    if not examples:
        raise ValidationError("No example*.cif files found")
    for ex in examples:
        validate_entry(ex, full, companion)
        print("PASS", ex.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
