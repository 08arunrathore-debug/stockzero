# Advanced intake validation

The original 72 exposed cases contained 36 abstentions and zero wrong assignments. All 36 were exact quantity aliases rejected by default-locale type checks; every instance is recorded in mapping_abstentions_baseline.json. Explicit customer-confirmed formats now participate in suggestion validation.

The separate 200-case synthetic final corpus exercised ten target contracts, ten structural layouts, CSV and XLSX, regional numbers, merged headers, typed dates and leading-zero identifiers. The protocol was saved before outcomes. All 660 required fields were selected correctly with zero wrong assignments or abstentions; exact source reconciliation passed in all 200. This result is conditional on supplied target, locale rules and header depth, not unrestricted customer automation accuracy.

The initial final run selected the correct header in 184/200 cases: second tables contaminated the type sample. The fix restricts suggestions to an explicitly confirmed A1 range and preserves original column offsets. Reusing the now-exposed 200 cases then selected 200/200 headers with the same 660/660 fields and reconciliation. Both result summaries are retained. The rerun is a regression, not a new independent holdout.

CSV padding is explicit opt-in, retains overflow cells, and checks padded cell limits. Ambiguous dates, duplicate aliases and unconfirmed locale rules continue to abstain. No source SKU fuzzy merging or currency conversion was added. UI exposure and independent customer acceptance remain separate work.
