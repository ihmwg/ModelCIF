# Design conditions and adherence in ModelCIF

Working Group draft against ModelCIF 1.4.9 adding ten optional categories (four shared feature selectors including `_ma_branched_atom_feature` and six design categories), composite `_pdbx_item_linked_group` tuples (`mmcif_ma-design-annotations-ilg.dic`), `_ma_data.content_type = 'design conditions'`, and one backward-compatible parent-link update (`_ma_entity_instance_feature.label_asym_id` → `_struct_asym.id`). The two local generators include it for review. Release dictionaries, model types, and `_atom_site` remain unchanged.

A condition records what was requested, a ModelCIF feature identifies the selection, and existing ModelCIF QA tables record what a model achieved.

## Categories

| Category | Role |
| --- | --- |
| `_ma_poly_residue_range_feature` | Inclusive polymer residue range (`entity_id`, `asym_id`, `seq_id_begin..end`). |
| `_ma_poly_atom_feature` | Named polymer atom independent of `_atom_site` rows (works across models and before coordinates exist). |
| `_ma_non_poly_atom_feature` | Named non-polymer (ligand/ion) atom backed by `_pdbx_entity_nonpoly`. |
| `_ma_branched_atom_feature` | Named branched-entity (oligosaccharide/glycan) atom backed by `_pdbx_entity_branch_list`. |
| `_ma_design_condition` | Request definition (`type` including `five_prime_end`/`three_prime_end` + `'other'`/`type_other_details`, `enforcement`, optional `weight`, optional `model_id`, and exactly one of `data_id` or `restraint_id`). |
| `_ma_design_feature_condition` | Feature-level request: sequence identity/allow/disallow/probability (`0.0` explicitly excludes), class/group `value`, `expandable_segment` `length_min..max` + `segment_anchor_mode`, or `template_mapping_id`. |
| `_ma_design_position_restraint` | Cartesian target `(Cartn_x, Cartn_y, Cartn_z)` in Å (`cartesian_coordinate` subcategory), absolute or grouped in a movable `frame_group_id`, with optional flat-bottom `tolerance`. |
| `_ma_design_pair_restraint` | Two-feature restraint: `target_distance` or IHM-aligned `distance_lower_limit`/`distance_upper_limit`, optional `distance_reduction`, `covalent_bond`, or non-covalent interaction state, with `ANY`/`ALL` set semantics. |
| `_ma_design_symmetry` | Requested point (`C`, `D`, `T`, `O`, `I`) or finite helical (`H`) symmetry on a repeating-unit chain feature. Realized assemblies use standard PDBx `_pdbx_struct_assembly_gen` and `_pdbx_struct_oper_list`. |
| `_ma_design_metric_link` | Links a `_ma_qa_metric` to a condition as `adherence`, `violation`, or `coverage`. |

## Examples and validation

| File | Coverage |
| --- | --- |
| [`example1_companion.cif`](example1_companion.cif) | Coordinate-free companion input: polymer ranges, polymer and ligand (`ZN`) atoms, explicit zero probability (`LEU = 0.0`), position targets. |
| [`example2_design_adherence.cif`](example2_design_adherence.cif) | Two-model design + refold: template mapping (`+16` offset), movable frame, 4–6 Å pair bounds, global and pairwise QA adherence/violation. |
| [`example3_symmetry.cif`](example3_symmetry.cif) | C3 partial-copy assembly (5 explicit chains → 7 expanded chains) using `_ma_entity_instance_feature` and PDBx assembly operators. |
| [`example4_future_proofing.cif`](example4_future_proofing.cif) | Branched glycan atom selector, `design conditions` content type, `five_prime_end`/`three_prime_end`, `weight`, `segment_anchor_mode`, `tolerance`, and `distance_reduction`. |

```sh
git submodule update --init --recursive
out=$(mktemp -d)
for name in mmcif_ma mmcif_ma_ext; do
    build_dict_cli --op build --input_dict_path "$PWD/base/$name-generator-local.dic" \
        --output_dict_path "$out/$name.dic" --cleanup
done
python dictionary_documentation/proposals/design_annotations/validate.py "$out/mmcif_ma.dic"
python dictionary_documentation/proposals/design_annotations/test_validate.py "$out/mmcif_ma.dic"
```

## Open questions for the Working Group

1. **Shared feature naming and composite links**: Should the three new feature selectors live in the shared ModelCIF feature component, use `label_*` or IHM unprefixed column names, and add composite `_pdbx_item_linked_group` definitions?
2. **Companion input profile**: Should coordinate-free design specifications be formalized as an official ModelCIF companion profile relaxing `ma_model_list` and `ma_protocol_step` while forbidding coordinates and model-linked QA/energy tables?
3. **Core reparenting**: Should `_ma_entity_instance_feature.label_asym_id` be re-parented to `_struct_asym.id` (backward-compatible) or replaced by a separate `_struct_asym`-backed category?
4. **Condition vocabulary and probability scoping**: Should sequence subtypes remain distinct, and how should overlapping `sequence_probability` conditions combine across shared and model-specific scopes?
5. **Pair-restraint naming**: Should `_ma_design_pair_restraint` keep IHM `distance_lower_limit`/`distance_upper_limit` or align with `_ma_distance_restraints` (`lower_limit`/`upper_limit`)?
