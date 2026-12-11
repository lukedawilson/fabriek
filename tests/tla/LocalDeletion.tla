---- MODULE LocalDeletion ----
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS A, B
Contenders == {A, B}

MaxTime == 4
Seeded == "Seeded"
Edited == "Edited"
ObservedSeeded == "ObservedSeeded"
NotObserved == "NotObserved"

VARIABLES
    runHolders,      \* the set of contenders holding the run Lease
    now,             \* the modelled clock
    lossAt,          \* the time the completing holder observed a loss
    exportCompleted, \* a success was recorded
    completionAt,    \* the time the success was recorded
    fenced,          \* contender -> it has passed a fence
    observed,        \* contender -> it has observed a seeded file
    deletedBy,       \* contender -> it has issued a delete
    userEdited,      \* contender -> a local edit happened before the delete
    deletedContent   \* the content of the last deleted object

vars == <<runHolders, now, lossAt, exportCompleted, completionAt,
          fenced, observed, deletedBy, userEdited, deletedContent>>

TypeOK ==
    /\ runHolders \subseteq Contenders
    /\ now \in 0..MaxTime
    /\ lossAt \in 0..MaxTime
    /\ exportCompleted \in BOOLEAN
    /\ completionAt \in 0..MaxTime
    /\ fenced \in [Contenders -> BOOLEAN]
    /\ observed \in [Contenders -> {NotObserved, ObservedSeeded}]
    /\ deletedBy \in [Contenders -> BOOLEAN]
    /\ userEdited \in [Contenders -> BOOLEAN]
    /\ deletedContent \in {Seeded, Edited, "None"}

Init ==
    /\ runHolders = {}
    /\ now = 0
    /\ lossAt = MaxTime
    /\ exportCompleted = FALSE
    /\ completionAt = 0
    /\ fenced = [c \in Contenders |-> FALSE]
    /\ observed = [c \in Contenders |-> NotObserved]
    /\ deletedBy = [c \in Contenders |-> FALSE]
    /\ userEdited = [c \in Contenders |-> FALSE]
    /\ deletedContent = "None"

Acquire(c) ==
    /\ c \in Contenders
    /\ runHolders = {}
    /\ runHolders' = {c}
    /\ UNCHANGED <<now, lossAt, exportCompleted, completionAt, fenced,
                   observed, deletedBy, userEdited, deletedContent>>

Heartbeat(c) ==
    /\ c \in runHolders
    /\ now < MaxTime
    /\ now' = now + 1
    /\ UNCHANGED <<runHolders, lossAt, exportCompleted, completionAt,
                   fenced, observed, deletedBy, userEdited, deletedContent>>

ExpireRun ==
    /\ now < MaxTime
    /\ now' = now + 1
    /\ lossAt' = now'
    /\ runHolders' = {}
    /\ UNCHANGED <<exportCompleted, completionAt, fenced, observed,
                   deletedBy, userEdited, deletedContent>>

Fence(c) ==
    /\ c \in Contenders
    /\ fenced' = [fenced EXCEPT ![c] = TRUE]
    /\ UNCHANGED <<runHolders, now, lossAt, exportCompleted, completionAt,
                   observed, deletedBy, userEdited, deletedContent>>

Observe(c) ==
    /\ c \in Contenders
    /\ fenced[c]
    /\ observed' = [observed EXCEPT ![c] = ObservedSeeded]
    /\ UNCHANGED <<runHolders, now, lossAt, exportCompleted, completionAt,
                   fenced, deletedBy, userEdited, deletedContent>>

UserEdit(c) ==
    /\ c \in Contenders
    /\ userEdited' = [userEdited EXCEPT ![c] = TRUE]
    /\ UNCHANGED <<runHolders, now, lossAt, exportCompleted, completionAt,
                   fenced, observed, deletedBy, deletedContent>>

\* A delete requires a recorded fence and a seeded observation, but not a
\* current holder or an unexpired Lease: this is the modelled residual window.
Delete(c) ==
    /\ c \in Contenders
    /\ fenced[c]
    /\ observed[c] = ObservedSeeded
    /\ ~deletedBy[c]
    /\ deletedBy' = [deletedBy EXCEPT ![c] = TRUE]
    /\ deletedContent' = IF userEdited[c] THEN Edited ELSE Seeded
    /\ UNCHANGED <<runHolders, now, lossAt, exportCompleted, completionAt,
                   fenced, observed, userEdited>>

CompleteExport(c) ==
    /\ c \in runHolders
    /\ fenced[c]
    /\ now <= lossAt
    /\ ~exportCompleted
    /\ exportCompleted' = TRUE
    /\ completionAt' = now
    /\ UNCHANGED <<runHolders, now, lossAt, fenced, observed, deletedBy,
                   userEdited, deletedContent>>

ReleaseRun(c) ==
    /\ c \in runHolders
    /\ runHolders' = runHolders \ {c}
    /\ UNCHANGED <<now, lossAt, exportCompleted, completionAt, fenced,
                   observed, deletedBy, userEdited, deletedContent>>

Next ==
    \/ \E c \in Contenders : Acquire(c)
    \/ \E c \in Contenders : Heartbeat(c)
    \/ ExpireRun
    \/ \E c \in Contenders : Fence(c)
    \/ \E c \in Contenders : Observe(c)
    \/ \E c \in Contenders : UserEdit(c)
    \/ \E c \in Contenders : Delete(c)
    \/ \E c \in Contenders : CompleteExport(c)
    \/ \E c \in Contenders : ReleaseRun(c)

Spec == Init /\ [][Next]_vars

AtMostOneRunHolder == Cardinality(runHolders) <= 1

NoDeleteWithoutObservedFence ==
    \A c \in Contenders : deletedBy[c] => fenced[c]

NoDeleteWithoutSeededObservation ==
    \A c \in Contenders : deletedBy[c] => observed[c] = ObservedSeeded

NoSuccessAfterActualLeaseLoss ==
    exportCompleted => completionAt <= lossAt

====
