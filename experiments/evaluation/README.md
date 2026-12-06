# Evaluation — planned

M2-EVL01 provides early isolated RQ1 raw-stream scoring, without detector/depth/memory/VLM/fleet prerequisites. M5-EVL01 later qualifies full scoring against the frozen M5-PRO01 protocol before repeated trials.

Ground-truth access is evaluator-only. Report causal online results separately from final optimized results, preserve coverage/failures and record simulation/wall timing and shared-resource measurements. Follow [the experiment plan](../../docs/experiment-plan.md). The implemented pieces are the M2-DET01 (#87) `detection_score.py`, which scores detector runs against hand-checked reference labels, and the M2-DPT01 (#88) `depth_score.py` with `depth_reference.py`, which score the common stereo-depth procedure against analytic scene surfaces and evaluator-only person envelopes. No SLAM or memory evaluator is implemented here.
