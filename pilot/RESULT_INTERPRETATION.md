# Interpreting pilot results

Report forecast accuracy on eligible recorded-sales or explicitly synthetic uncensored-demand labels. Report censored/missing exclusions and undefined metrics. High quantile coverage can coexist with wide intervals and expensive overstock. Forecast coverage, cycle service, immediate fill rate and backlog fulfillment are different measures.

Historical replay tests whether available dated records reconstruct stock and pipeline; it does not identify a counterfactual optimum. Counterfactual simulation uses a declared demand scenario, common initial conditions, supplier assumptions, price/cost model and terminal valuation. Its cost differences are **simulated under those assumptions**. Sales-only datasets cannot verify actual stockouts, supplier reliability or realized savings.

Keep currency totals separate. Explain whether purchase costs, lost margin, shortage penalties and terminal stock/pipeline are included and avoid charging the same loss twice. Report hard-rule violations and infeasible/blocked orders even if an aggregate cost score improves.

Compare methods on the same frozen chronological windows. Treat the 22 historical regression scenarios as development evidence. Do not choose the best method after inspecting final outcomes. A finite-candidate optimum applies only to those supplied candidates and assumptions.

Only prospective customer records and agreed shadow-operation acceptance can establish operating usefulness. Track defects, edited recommendations and adverse outcomes alongside service/cost/runtime. Record the final approved scope and unresolved limitations explicitly.
