# Customer compatibility — Phase3 continuation

Original requirement: improve configurable customer spreadsheet intake without guessing identities, units, money, dates or relationships. Previous state already included CSV/XLS/XLSX, multi-file/multi-table mappings, merged/multiple headers, confirmed ranges, profiles, exact crosswalks, wide calendars, returns and source reconciliation. This phase fixes a reproduced numeric-format gap; it does not replace those readers.

## Changes

Branch `feat/universal-spreadsheet-ingestion`, base fetched main`2dc4980`. `parse_number('1,23,456.75', {'thousands_separator': ',', 'number_grouping': 'indian'})` previously failed. Explicit `number_grouping: indian` now accepts valid lakh/crore grouping and rejects incorrectly grouped values. Default international grouping remains strict. Optional `negative_parentheses: true` parses accounting parentheses as a signed number; it does not independently declare a return. Sales still require `negative_quantity: RETURN`. Decimal/fraction grouping and conflicting signs are checked. Neither symbols nor currencies are stripped or inferred.

Both rules are bound into profile semantic fingerprints, so changed interpretation requires review. Existing `sku_crosswalk` preserves exact source ID in`sku_raw`; no fuzzy identity merge is added.

Changed: `stockzero/ingestion/pipeline.py`, `stockzero/ingestion/profiles.py`, `tests/test_locale_ingestion.py`, `tools/benchmark_customer_compatibility.py`. Three new independent tests check valid/invalid number groups, explicit signs and actual imported row/quantity/alias reconciliation. Full branch suite: **356 passed in89.842s**, zero failures/skips.

## Corpus results

[Aggregate](validation/implementation_20261212/compatibility.json):36 generated CSV cases (four numeric families ×three header offsets ×three alias sets),72 accepted rows,0 rejected rows,36/36 correct suggested header positions,90/108 correctly preselected fields,**0 incorrect preselected fields**, all quantity/record balances reconciled. Five malformed/unconfirmed numeric cases were correctly rejected. Runtime0.311s; process peak RSS818.949MiB under concurrent validation load, not an isolated hardware benchmark. Files use synthetic values only.

The18 non-preselected mappings require human confirmation; sampled numeric typing lacks the later explicit locale rules at suggestion time. The corpus is not a probability estimate or evidence for arbitrary customer files. CSV preambles are rectangular; ragged CSV remains explicitly unsupported by the safe reader. This corpus does not newly test every XLS/XLSX variation: the full existing suite separately exercises real BIFF XLS, merged/hidden/multilevel headers, selected ranges, wide data, duplicates and formula caches.

No paid services, external customer records or model defaults changed. PR/CI are pending publication. Completion: the reproduced Indian-number/accounting-sign gap is locally accepted; universal compatibility is neither achieved nor claimed. Genuine customer-source mapping acceptance remains external.
