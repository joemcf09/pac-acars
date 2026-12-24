# FIN-02 publication workflow

1. In **Staff → Company → Finance → Publications**, choose a closed UTC quarter or year, then **Open period** and **Generate draft**.
2. Check the same period in Staff Finance. Review metric coverage and choose the fields to publish. Enter management commentary as plain text and select **Save draft**.
3. Open **Preview saved draft**. Verify period, values, coverage notes, selected metrics and commentary. Preview uses the public report renderer under the protected staff endpoint.
4. Select **Publish edition**, check the period and the metric list in the confirmation, and confirm. Use the public report link to verify the archive and permanent period URL as an anonymous visitor.
5. For a revision, generate a new draft and enter a correction explanation. Save, preview and confirm the next numbered edition. The public URL keeps the period and displays the newly approved edition with a revision notice.
6. To remove an edition from public availability, enter a withdrawal explanation and confirm **Withdraw from public archive**. The URL returns 404 and the archive removes the link. The CEO can still inspect retained prior editions through publication history. Regenerating for a withdrawn period opens the next numbered edition.

Draft generation, edits and deletion leave the active edition alone. Regenerating refreshes source figures and compatible comparisons while preserving draft selections and notes. Concurrent changes require refreshing and reviewing the current draft. Private previews and management responses use `no-store`.

## Storage and recovery

The persistent instance data volume must include `investor_relations/` outside the static document root. The process owns the directory and requires private read and write access. A single manifest links the selected immutable edition files with the corresponding audit chain. A verified stage writes artifacts and events before atomically replacing the manifest. A process interrupted before that switch may leave unreferenced files. Only referenced editions and events are reachable. Files and directory entries are synced on Linux. See the verification page for the tested environment.

Back up the entire publication directory as a unit, including the manifest, artifacts, drafts and events. This backup is separate from the application’s existing operational data backup and restore. The staging refresh excludes this directory so production releases and drafts stay in their own environment. Keep the backup encrypted and private, using the organization’s storage controls. Pause CEO publication actions or take a consistent volume snapshot for the copy. Preserve permissions. The lock file coordinates local writers and contains no financial or approval data.

For recovery, first restore the directory into an isolated staging instance. Review the public archive, current direct URLs, withdrawals and private history. Stop publication writes and application traffic before switching the production directory to the verified copy. A backup can predate a correction or withdrawal, so reconcile externally visible editions with the most recent known approvals before resuming public traffic. A missing current artifact causes its report to be unavailable until recovered. Preserve the directory for investigation when corruption occurs. Previously downloaded copies and copies held by external websites remain under their holders’ control.
