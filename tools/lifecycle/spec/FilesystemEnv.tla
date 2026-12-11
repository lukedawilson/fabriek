---- MODULE FilesystemEnv ----
\* Hand-written adversarial model of the filesystem boundary.
\*
\* An export can produce a complete archive, a partial archive that omits an
\* entry, or a complete-looking archive whose metadata read failed. The
\* generated Lifecycle module calls FsExportEffect.

EXTENDS Naturals

VARIABLES
    \* @type: Str;
    archive_status,
    \* @type: Int;
    archive_entries,
    \* @type: Int;
    archive_complete,
    \* @type: Str;
    archive_metadata_status

ArchiveOutcomes == {"complete", "partial"}
ArchiveMetadataStatuses == {"ok", "failed"}

FsInit ==
    /\ archive_status = "none"
    /\ archive_entries = 0
    /\ archive_complete = 0
    /\ archive_metadata_status = "ok"

FsExportEffect(expected_entries) ==
    /\ \E outcome \in ArchiveOutcomes :
        /\ \E metadata \in ArchiveMetadataStatuses :
            /\ archive_status' = outcome
            /\ archive_entries' = IF outcome = "complete"
                                  THEN expected_entries
                                  ELSE expected_entries - 1
            /\ archive_complete' = IF (outcome = "complete" /\ metadata = "ok")
                                   THEN 1 ELSE 0
            /\ archive_metadata_status' = metadata

====
