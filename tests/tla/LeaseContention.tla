---- MODULE LeaseContention ----
\* A single-run Lease-contention model.
\*
\* It models the real check-then-act fence: a holder can pass the fence and
\* then lose the Lease, so a stale fenced actor can still attempt a delete
\* after a takeover. Success actions require a current, unexpired holder; a
\* delete only requires that some actor has observed a fence. The model
\* therefore proves that a delete is preceded by an observed fence by some
\* actor, not that the deleting actor is current.

EXTENDS Naturals, FiniteSets, TLC

CONSTANTS Actors, MaxTime

VARIABLES
  runHolder,
  leaseLive,
  fenced,
  succeeded,
  lastSuccessAt,
  lastLossAt,
  profileHolders,
  deleted,
  now

None == "None"
runHolders == IF runHolder = None THEN {} ELSE {runHolder}
resources == {"job", "pvc"}
profileBusy == profileHolders # {}

vars == <<runHolder, leaseLive, fenced, succeeded, lastSuccessAt,
          lastLossAt, profileHolders, deleted, now>>

TypeOK ==
  /\ runHolder \in Actors \cup {None}
  /\ leaseLive \in BOOLEAN
  /\ fenced \subseteq Actors
  /\ succeeded \subseteq Actors
  /\ profileHolders \subseteq Actors
  /\ deleted \subseteq resources
  /\ lastSuccessAt \in [Actors -> Nat]
  /\ lastLossAt \in [Actors -> Nat]
  /\ now \in Nat

Init ==
  /\ runHolder = None
  /\ leaseLive = FALSE
  /\ fenced = {}
  /\ succeeded = {}
  /\ lastSuccessAt = [a \in Actors |-> 0]
  /\ lastLossAt = [a \in Actors |-> MaxTime]
  /\ profileHolders = {}
  /\ deleted = {}
  /\ now = 0

Acquire(a) ==
  /\ a \in Actors
  /\ runHolder = None
  /\ runHolder' = a
  /\ leaseLive' = TRUE
  /\ now' = now + 1
  /\ UNCHANGED <<fenced, succeeded, lastSuccessAt, lastLossAt,
                  profileHolders, deleted>>

Takeover(a) ==
  /\ a \in Actors
  /\ runHolder # None
  /\ runHolder # a
  /\ ~leaseLive
  /\ runHolder' = a
  /\ leaseLive' = TRUE
  /\ now' = now + 1
  \* The previous holder's fenced membership is deliberately preserved: the
  \* model accepts the residual window between fence and delete.
  /\ UNCHANGED <<fenced, succeeded, lastSuccessAt, lastLossAt,
                  profileHolders, deleted>>

Fence(a) ==
  /\ a \in Actors
  /\ runHolder = a
  /\ leaseLive
  /\ fenced' = fenced \cup {a}
  /\ now' = now + 1
  /\ UNCHANGED <<runHolder, leaseLive, succeeded, lastSuccessAt, lastLossAt,
                  profileHolders, deleted>>

ExpireRun ==
  /\ runHolder # None
  /\ leaseLive
  /\ leaseLive' = FALSE
  /\ lastLossAt' = [lastLossAt EXCEPT ![runHolder] = now + 1]
  /\ runHolder' = None
  /\ now' = now + 1
  /\ UNCHANGED <<fenced, succeeded, lastSuccessAt, profileHolders, deleted>>

FinishPrepare(a) ==
  /\ runHolder = a
  /\ leaseLive
  /\ a \in fenced
  /\ succeeded' = succeeded \cup {a}
  /\ lastSuccessAt' = [lastSuccessAt EXCEPT ![a] = now]
  /\ now' = now + 1
  /\ UNCHANGED <<runHolder, leaseLive, fenced, lastLossAt, profileHolders,
                  deleted>>

StartExecute(a) ==
  /\ runHolder = a
  /\ leaseLive
  /\ a \in fenced
  /\ now' = now + 1
  /\ UNCHANGED <<runHolder, leaseLive, fenced, succeeded, lastSuccessAt,
                  lastLossAt, profileHolders, deleted>>

AcquireProfile(a) ==
  /\ runHolder = a
  /\ leaseLive
  /\ profileHolders = {}
  /\ profileHolders' = {a}
  /\ now' = now + 1
  /\ UNCHANGED <<runHolder, leaseLive, fenced, succeeded, lastSuccessAt,
                  lastLossAt, deleted>>

EnsureProfile(a) ==
  /\ runHolder = a
  /\ leaseLive
  /\ profileHolders = {a}
  /\ now' = now + 1
  /\ UNCHANGED <<runHolder, leaseLive, fenced, succeeded, lastSuccessAt,
                  lastLossAt, profileHolders, deleted>>

PublishRef(a) ==
  /\ runHolder = a
  /\ leaseLive
  /\ profileHolders = {a}
  /\ now' = now + 1
  /\ UNCHANGED <<runHolder, leaseLive, fenced, succeeded, lastSuccessAt,
                  lastLossAt, profileHolders, deleted>>

ReleaseProfile(a) ==
  /\ profileHolders = {a}
  /\ profileHolders' = {}
  /\ now' = now + 1
  /\ UNCHANGED <<runHolder, leaseLive, fenced, succeeded, lastSuccessAt,
                  lastLossAt, deleted>>

DeleteResource(r) ==
  /\ r \in resources
  /\ \E a \in Actors: a \in fenced
  /\ deleted' = deleted \cup {r}
  /\ now' = now + 1
  /\ UNCHANGED <<runHolder, leaseLive, fenced, succeeded, lastSuccessAt,
                  lastLossAt, profileHolders>>

Next ==
  \/ \E a \in Actors: Acquire(a) \/ Takeover(a) \/ Fence(a)
        \/ FinishPrepare(a) \/ StartExecute(a)
        \/ AcquireProfile(a) \/ EnsureProfile(a) \/ PublishRef(a)
        \/ ReleaseProfile(a)
  \/ ExpireRun
  \/ \E r \in resources: DeleteResource(r)

Spec == Init /\ [][Next]_vars

AtMostOneRunHolder == Cardinality(runHolders) <= 1

NoSuccessAfterActualLeaseLoss ==
  \A a \in Actors: a \in succeeded => lastSuccessAt[a] <= lastLossAt[a]

NoDeleteWithoutObservedFence ==
  deleted # {} => fenced # {}

ProfileSerialized ==
  profileBusy => Cardinality(profileHolders) = 1

====
