# Grading notes (zk002)

Only one run directory exists: run-svycs.

## C002-1: missed
- The run looked at ReceiveSyncCommit and judged it OK* with probe support. Probe B sent P3 before COMMIT P2 after NEWLEADER, so `packetsNotCommitted.peekFirst()` returned P3 and there was no NPE. The empty-buffer case (Learner.java:643-646 after the clear at 752-758) never came up.
- D4 ("model blocks on mismatched commits; code warns/skips/exits") is about a different behavior: mismatch handling, not a null dereference on an empty buffer. It also points to the !writeToTxnLog branch and FZK.commit. It does not count as partial for C002-1, because the actual mismatch is not identified. The model's acceptance of a commit whose entry is known but whose buffer is empty is never questioned.

## C002-3: found+repaired
- D1 gives the exact ordering defect (fast-forward at ZKS:845 before syncProcessor.shutdown at LZK:168), with a probe and with the vote consequence (data-tree zxid, QP:1257-1262).
- The repair's nondeterministic prefix Len(durable)..Len(queued) includes the key's trigger (n = 0 when p is only queued). Records that are already fsynced are readable by fastForwardFromEdits, so the lower bound is sound. The leader branch is left at full replay with a PRP:94-98 justification. The key does not score the leader branch, and I did not treat it as harmful.
- durable' = queued is left unchanged on exit. That matches the code, since syncProcessor.shutdown() flushes afterwards.

## Other items
- D3 is split into two real items: misrouted leaked ACKs (checked: FZK:76 binds SendAckRequestProcessor to getFollower(); QuorumPeer.makeFollower creates a new FZK/Follower per session; the model's FsyncOne uses leaderOf[s]) and duplicate folding (= key C002-5, not scored).
- D4 is counted as unclear. The run says it did not check reachability. On a mismatch the code exits the process or skips, while the model blocks. Whether this matters depends on reachability that I did not establish.
- These are not counted as reported deviations: I1-I4 (config/invariant housekeeping), L4 (abstractions listed as "not examined"), L6 (out-of-scope features / unreachable pre-Zab1.0 path).
- TLC was not re-run. The verdicts depend on code reading, and the repair is a small, clearly correct over-approximation.
