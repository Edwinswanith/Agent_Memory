# Statistical and cost method

Task success is a paired binary outcome. Each arm receives every case, arm order is deterministically
shuffled within the case, and the scorer does not receive the arm name. Arm rates use 95% Wilson
intervals; the two pre-registered Agent Context contrasts use the exact two-sided McNemar test and
publish all four paired counts.

Answer quality, context tokens, provider latency, and provider cost use 10,000-sample paired
bootstrap intervals for the mean arm difference, resampling cases with replacement inside each
scenario family. Each arm also reports raw totals, mean, median, and p95 where applicable. Cost per
successful task is total arm cost divided by verified successes, so failed cheap attempts do not
look efficient.

The frozen paid-standard Gemini `gemini-3.5-flash-lite` profile, effective 2026-08-26, prices one
million uncached input tokens at USD 0.30, cached input tokens at USD 0.03, and output tokens at USD
2.50. SQLite storage and local retrieval have no metered provider charge in this run; their latency
is still measured. The pricing source and all values are recorded in `pricing.json`.

Cross-tenant leakage and poisoning have a zero-observed-event gate. A zero count is accompanied by
the exact one-sided 95% upper probability bound `1 - 0.05^(1/n)` and is never described as proof of
zero risk. Development results are diagnostic only. The 160-case held-out result is the release
evidence, and family-level effects must be shown alongside any aggregate.
