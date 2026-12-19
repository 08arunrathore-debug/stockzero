# Bounded supplier alternatives

Optional selection enumerates integer allocations across at most six confirmed suppliers and 100 explicit joint scenarios, with at most 100,000 allocation combinations. Every proposed allocation is independently rechecked against existing pack/unit/MOQ/line/total rules, capacity, budget, minimum spend, calendar eligibility and emergency authorization. Exact quantity-discount prices and fixed freight are included. Alternatives are inspectable; no order is transmitted.

Dated selection reuses the existing cutoff, holiday, order-day and receiving-day calendars. Explicit joint lead/partial/disruption scenarios determine usable arrivals inside the protection horizon; late arrivals cannot cover earlier demand. Sparse supplier histories do not create probabilities. Existing completion-selected and censored supplier diagnostics retain their limitations.

The objective is procurement plus fixed freight plus explicitly assumed expected shortage/overage cost within a bounded horizon. Late pipeline is charged without terminal asset credit, which can disadvantage slow supply. This is not global multi-period optimality, customer-calibrated reliability or a claim of savings. The matched rolling synthetic study is a separate integration validation.

Research reviewed: [official SciPy mixed-integer optimization documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html). Finite enumeration was retained here because the deliberately small integer problem can be checked exactly, including nonmonotone all-units discounts, without an added solver requirement. Larger instances fail explicitly rather than silently truncate options.

Whole-quantum receipt regression: each supplier partial receipt rounds down independently to a complete base quantum. The final supplier-only suite passed 397 tests; see [report](suppliers_quantum_full_suite.json).
