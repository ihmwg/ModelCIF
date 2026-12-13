# Design Conditioning, Range Features, and Structural Annotations (v2 ER Proposal)

**Status:** Draft extension component for ModelCIF Working Group review (released `mmcif_ma.dic` v1.4.9 is unchanged).  
**Supersedes:** `#37` (v1 per-atom column layout), incorporating feedback from the ModelCIF Working Group (Sameer Velankar) and RosettaCommons `#fair-designs` (Simon Dürr, Ajasja Ljubetic).

## Key Design Changes from v1

1. **Zero new columns on `_atom_site`:** All conditioning and dataset annotations live in normalized relational categories linked via explicit primary keys (PKs) and foreign keys (FKs) to existing PDBx/ModelCIF parent keys.
2. **Range-based feature selectors extending `ma_feature_list`:** `ma_poly_residue_range_feature` (`seq_id_begin`/`seq_id_end` + optional `atom_name_filter`, linked to `_struct_asym.id` and `_entity_poly_seq.num`) and `ma_atom_range_feature` (`atom_id_begin`/`atom_id_end`) compress chain-, domain-, motif-, and framework-level annotations by 10×–100×.
3. **Normalized metadata + sparse value tables:** `ma_ann_def` separates generative instructions (`role = 'condition'`) from observed/precomputed dataset properties (`role = 'annotation'`) and defines body order, granularity, value type, symmetry, and sparse default semantics. Values live in `ma_ann_system` (0-body), `ma_ann_feature` (1-body feature/range values, with optional `template_id` for zero-copy template pinning), `ma_ann_atom_coord` (sparse native-float 3D targets + rigid-body `frame_group_id`), `ma_ann_atom_scalar` (dense heterogeneous per-atom scalars), `ma_ann_feature_pair` / `ma_ann_atom_pair` (2-body), and optional `ma_ann_metric_link` (joining `ma_qa_metric.id` to `ma_ann_def.id`).
4. **Full reuse of ModelCIF v1.4.9:** Confidence metrics live in `ma_qa_metric*` (never overloading `_atom_site.B_iso_or_equiv`), input-to-output contig/motif numbering offsets use `ma_template_poly_segment` + `ma_target_template_poly_mapping` + `ma_target_ref_db_details`, heavy PAE matrices link via `ma_entry_associated_files` (with optional `checksum` / `checksum_algorithm`), and all null/missing tokens follow PDBx DDL2 (`?`/`.`, `UNK`, `YES`/`NO` — zero `nan` or `<M>`).

## Conceptual Entity-Relationship Summary

| Entity (`mmcif_ma-design-annotations.dic`) | Primary Key | Foreign Keys | Purpose |
| :--- | :--- | :--- | :--- |
| `ma_poly_residue_range_feature` | `ordinal_id` | `feature_id` → `ma_feature_list.feature_id`, `label_asym_id` → `struct_asym.id`, `seq_id_begin/end` → `entity_poly_seq.num` | Inclusive polymer residue range selection (+ optional `atom_name_filter`); works in sequence-only entries |
| `ma_atom_range_feature` | `ordinal_id` | `feature_id` → `ma_feature_list.feature_id`, `atom_id_begin/end` → `atom_site.id` | Contiguous `_atom_site.id` span selection |
| `ma_ann_def` | `id` | `software_group_id` → `ma_software_group.group_id`, `data_id` → `ma_data.id` | Metadata catalog for conditions and observed annotations |
| `ma_ann_system` | `ordinal_id` | `def_id` → `ma_ann_def.id`, `model_id` → `ma_model_list.ordinal_id` | 0-body system-wide values (e.g., global symmetry) |
| `ma_ann_feature` | `ordinal_id` | `def_id` → `ma_ann_def.id`, `model_id` → `ma_model_list.ordinal_id`, `feature_id` → `ma_feature_list.feature_id`, `template_id` → `ma_template_details.template_id` | Sparse 1-body scalar, enum, sequence, interval (`expandable_segment`), and template-pinning values |
| `ma_ann_atom_coord` | `ordinal_id` | `def_id` → `ma_ann_def.id`, `model_id` → `ma_model_list.ordinal_id`, `atom_site_id` → `atom_site.id` | Sparse native-float `(x, y, z)` targets with optional rigid-body `frame_group_id` |
| `ma_ann_atom_scalar` | `ordinal_id` | `def_id` → `ma_ann_def.id`, `model_id` → `ma_model_list.ordinal_id`, `atom_site_id` → `atom_site.id` | Direct per-atom scalars for heterogeneous dense atomic properties (e.g., per-atom SASA) |
| `ma_ann_feature_pair` | `ordinal_id` | `def_id` → `ma_ann_def.id`, `model_id` → `ma_model_list.ordinal_id`, `feature_id_1/2` → `ma_feature_list.feature_id` | Sparse 2-body feature-pair conditions/annotations |
| `ma_ann_atom_pair` | `ordinal_id` | `def_id` → `ma_ann_def.id`, `model_id` → `ma_model_list.ordinal_id`, `atom_site_id_1/2` → `atom_site.id` | Sparse 2-body atom-pair conditions/observations (distances, directed H-bonds) |
| `ma_ann_metric_link` | `ordinal_id` | `metric_id` → `ma_qa_metric.id`, `def_id` → `ma_ann_def.id` | Optional machine-readable link between QA metrics and the conditions they evaluate |

## Validated Conformance Profile Examples

All four examples validate with zero errors against the assembled `mmcif_ma.dic` using `ihm.dictionary`:

1. [`profile1_design_spec.cif`](profile1_design_spec.cif) — Minimal unplaced design specification (zero QA metrics required, CIF `?` coordinates, sparse sequence + coordinate conditions).
2. [`profile2_vhh_cdr_adherence.cif`](profile2_vhh_cdr_adherence.cif) — VHH CDR redesign with target hotspot, rigid-body `frame_group_id = 1`, expandable segment `[12, 21]`, PDB `5C3T` `+16` template provenance, and linked adherence metrics.
3. [`profile3_sequence_only_multi_scorer.cif`](profile3_sequence_only_multi_scorer.cif) — Sequence-only / metrics-only triage record (no `_atom_site`, AF3 + Boltz + Rosetta ddG, SHA-256 external PAE `.bcif` links).
4. [`profile4_dataset_annotations.cif`](profile4_dataset_annotations.cif) — Precomputed ML dataset annotations (`role = annotation`: DSSP secondary-structure ranges, IMGT CDRs, per-atom SASA, observed directed H-bonds).

## Local Build & Validation

```bash
cd scripts && ./BuildAll.sh && cd ..
python3 -c "
import pathlib, ihm.dictionary
d = ihm.dictionary.read(open('dist/mmcif_ma.dic'))
for p in sorted(pathlib.Path('dictionary_documentation/proposals/design_annotations').glob('*.cif')):
    d.validate(open(p))
    print('[PASS]', p)
"
```
