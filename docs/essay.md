# Learning from experience, in context

In-context learning lets a frozen policy adapt to a task from examples in its input, without updating model weights at deployment. For a robot acting in closed loop, experience is not a static prompt: multi-view images, proprioceptive state, actions, and controller feedback accumulate faster than any model's context window can hold.

Every decision step therefore faces a hard context budget. Including everything is infeasible, and including the wrong examples wastes tokens or misleads the policy. Experience retrieval for in-context robot control asks a narrow question: given a frozen policy and a fixed context budget, which pieces of prior experience belong in the prompt right now?

## Two kinds of experience

Robot execution produces two distinct kinds of experience with different lifespans and roles.

The first is transferable past experience: demonstrations and verified historical trajectories collected offline. They show how a task is typically performed, but they come from other episodes with different object placements and camera calibrations. Treating them as current history invites blind replay.

The second is live episodic experience: what has just happened in this episode. Observed actions, execution receipts, slips, and failed grasps reveal the scene in front of the robot right now. On longer tasks, an earlier grasp posture or failed approach can fall outside a short recency window while remaining directly relevant.

Keeping these two memories separate matches their semantics. Long-term memory stays read-only and versioned during evaluation so test rollouts never leak into the reference bank. Short-term memory starts empty for each episode, exposes only completed transitions up to the current step, and closes when the episode ends.

## What the implementation actually does

The repository was recently renamed from `RoboRAG` to `RoboExperience` (the Python package stays `roborag`). The system belongs to the retrieval-augmented in-context learning family, but retrieval is only the mechanism; experience is the subject, and "RAG" can imply large-corpus document search that does not match this implementation.

In the real visual controller (`scene-phase-transition-v3`), long-term memory is a small, read-only local JSON snapshot built strictly from `train`-split demonstrations. Trajectories are chunked into short transitions encoded with a frozen three-view ResNet-18 and paired with proprioceptive state. In the multi-episode setup, the controller selects one training trajectory per episode by initial head-camera similarity (an ordered 2×2 spatial grid), then selects chunks within it by exact scan using visual and proprioceptive distance plus an observation-driven phase cursor. The first and last chunks stay fixed as anchors, with temporal spacing to reduce adjacent duplicates. In practice, this is demonstration selection plus temporal alignment, not open-corpus search.

Short-term memory is episode-local and closer to episodic memory or context selection. The latest completed interaction is always included, even on failure, so immediate feedback never depends on similarity. Remaining slots are chosen from earlier completed intervals by similarity with temporal diversity, while omitted intervals retain compressed execution summaries.

The policy is frozen with no parameter updates, and retrieval uses only RGB frames and robot proprioception—no scene object poses or rewards. Unlike text RAG, the visual path uses small libraries, exact scan, and no validated rejection threshold yet.

## What the pilot shows and does not show

Current evidence comes from small RoboDojo pilots with one rollout per condition and layout; 23 software regression tests check memory boundaries separately from robot skill.

On `stack_blocks` (3 training episodes, 58 valid chunks, up to 8 training and 4 live chunks per decision, 550-step limit), dual-memory retrieval scored 100/100 (`success=true`) on development layout 0 in 195 steps and 20 calls (1,289,773 observed tokens). The matched fixed-context control also scored 100/100, using 240 steps and 24 calls (1,506,661 tokens).

With code and bank frozen beforehand, both methods also succeeded on predeclared validation layout 1: retrieval scored 100/100 in 302 steps and 31 calls (2,048,690 tokens), while fixed context scored 100/100 in 237 steps and 24 calls (1,509,991 tokens). On layout 1, an unstable placement occurred around steps 110–130 before recovery; at step 160, short-term retrieval surfaced interval 110–120 (outside a latest-four window) alongside 150–160, confirming non-recent recall without proving causal impact. Retrieval used fewer steps and calls on layout 0 and more on layout 1—showing neither a success-rate gain nor a stable efficiency advantage.

Earlier `deposit_coin` development runs gave negative evidence. On layout 0 (1 demonstration source, 6 training and 4 live chunks, 300-step limit), fixed context scored 20/100 (lifting threshold only, no full success) while the initial dual-memory selector scored 0/100. The source episode placed the coin and bank on opposite sides relative to the live scene, absolute end-effector similarity repeatedly retrieved the late insertion phase during grasps, and omitted live intervals had dropped their execution summaries. A later revised `deposit_coin` run was deliberately stopped after 110 observed steps following repeated failed grasps, with no final score.

## What experiments would settle the question

Whether experience selection helps frozen in-context control remains open. Settling it requires multi-seed evaluations under identical models, prompts, action interfaces, and measured token and image budgets—matched chunk quotas do not guarantee matched token cost.

First, fixed-budget ablations across `zero`, `fixed`, `long_only`, and `dual` modes, alongside fixed-long plus short-term retrieval, random retrieval, and a merged single-store baseline. Second, harder regimes where static prompts break down: new layouts (separated from new objects or tasks), long-horizon tasks, and controlled failure recovery on matched induced failures. Third, scaling the long-term bank under a fixed budget to separate helpful demonstrations from distractors, adding a rejection threshold, and testing whether labeled failure-recovery trajectories help or confuse a frozen policy.

## Closing

The current system establishes a clean boundary between transferable demonstrations and live episodic history, and runs end to end in simulation. It does not yet prove that retrieving experience beats well-chosen fixed context. The next step is controlled evidence on when—and whether—selecting experience earns its place in the prompt.

[Back to README](../README.md)
