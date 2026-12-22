---- MODULE Update ----
EXTENDS base

\* broadcast.rs:863-902, 924-937, 1545-1558. Check the stored flag and
\* the actual poll separately. A notification grants no right to return
\* after another receiver has subscribed. No drop is needed at startup.
SenderCloseReady ==
    numTx > 0 =>
        /\ closed = (rxCnt = 0)
        /\ (ENABLED SenderClosed) = (AliveReceivers = {})

\* A receiver-less channel can still acquire its first subscriber.
\* A surviving receiver can resubscribe even after sender shutdown.
\* broadcast.rs:669-694, 924-941, 1391-1393.
SubscriptionAvailable ==
    \A r \in Receiver \ AliveReceivers :
        (ENABLED Subscribe(r)) = (numTx > 0 \/ AliveReceivers /= {})

\* broadcast.rs:580-603, 631-665. Send models successful publication.
SendAvailable ==
    \A v \in Value :
        (ENABLED Send(v)) = (numTx > 0 /\ AliveReceivers /= {})

\* Check publication debt and the subscription cursor against the
\* pre-step handles and tail, including reuse of a dropped receiver ID.
PublicationAndJoin ==
    /\ (tailPos' /= tailPos =>
          /\ numTx > 0
          /\ AliveReceivers /= {}
          /\ slotRem'[Idx(tailPos)] = Cardinality(AliveReceivers))
    /\ \A r \in (AliveReceivers' \ AliveReceivers) :
          /\ numTx > 0 \/ AliveReceivers /= {}
          /\ rxNext'[r] = tailPos
          /\ UNCHANGED <<tailPos, slotVars>>

PublicationAndJoinSafety == [][PublicationAndJoin]_vars

\* broadcast.rs:51-55, 1252-1264. At the tail, a fresh receive can
\* wait while senders exist and must report Closed after shutdown.
\* The last Sender::drop may still be in flight (1067-1073).
AtTailReceive ==
    \A r \in AliveReceivers \ waiters :
        rxNext[r] = tailPos =>
            /\ (numTx > 0 => ENABLED RecvEmpty(r))
            /\ ((numTx = 0 /\ ~closePending) => ENABLED RecvClosed(r))
            /\ ((ENABLED RecvClosed(r)) => numTx = 0)
            /\ ((ENABLED RecvEmpty(r)) => (numTx > 0 \/ closePending))

====
