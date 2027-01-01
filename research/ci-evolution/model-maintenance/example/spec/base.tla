---- MODULE base ----
\* The lease of lease.py. Time only grows, and every client passes the same clock.
EXTENDS Naturals

CONSTANTS Client, TTL, MaxTime, None

VARIABLES owner, until, now, held

vars == <<owner, until, now, held>>

\* held[c] is the time until which client c believes that it holds the lease, 0 if it does not.
Init == owner = None /\ until = 0 /\ now = 1 /\ held = [c \in Client |-> 0]

\* Lease.acquire. The whole call is one step.
\* shown by: lease.py, acquire takes self.lock before it reads owner and until.
Acquire(c) ==
    /\ owner = None \/ owner = c \/ now >= until
    /\ owner' = c
    /\ until' = now + TTL
    /\ held' = [held EXCEPT ![c] = now + TTL]
    /\ UNCHANGED now

\* Lease.release. The client stops using the lease before it calls.
Release(c) ==
    /\ held[c] > 0
    /\ held' = [held EXCEPT ![c] = 0]
    /\ owner' = IF owner = c THEN None ELSE owner
    /\ UNCHANGED <<until, now>>

Tick == now < MaxTime /\ now' = now + 1 /\ UNCHANGED <<owner, until, held>>

Next ==
    \/ \E c \in Client : Acquire(c)
    \/ \E c \in Client : Release(c)
    \/ Tick

Spec == Init /\ [][Next]_vars

\* At most one client believes that it holds the lease.
OneHolder == \A c, d \in Client : held[c] > now /\ held[d] > now => c = d
====
