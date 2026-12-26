# Guided Series setup

## Rip in box order, then name the series

Choose **Total discs**, **Rip mode** and **Series drives**. Uncheck any bay
you want to keep available for normal ARM jobs. Guided loading, disc assignments
and retries use only the selected drives. Starting a series saves these defaults
by device path (such as `/dev/sr2`) for everyone on this ARM server. Check a
drive again to include it. Busy, offline and incompatible drives keep their
previous defaults. Existing sessions keep their own drive lists. In a running
box-order session, use **Manage bays** to disable an idle bay for that session.

Positions follow box order even
when the printed season numbers restart. **Back** in Advanced options restores
these choices. Select **Disc labels** to enter the printed names for any position,
including previous rips. **Edit label** changes just the selected disc. The
scanned volume stays visible. You can save a label while the scan starts or
finishes. A concurrent change to the same label still requires review.
Labels never change files or disc identification.

Below **Ripped**, the latest printed label and its box position stay visible
alongside **Next in box order**, even when all bays are busy. For example,
if box disc 25 says Season 5 Disc 4, you see that label next to box disc 26.
If the next label is unknown, check the packaging for a season change.
Series can also show a season and disc read from the volume name. Retrying
an earlier position leaves your place in the box unchanged.

Each selected bay stays in numerical order from loading through review.
Type the printed label directly beside the volume and press Enter or Save.
Skip leaves the existing label unchanged. If a second disc arrives while
you type, its label waits for the first one. Choose titles opens the scan
inside the same card. Expand File progress for details and cancellation. The estimate counts completed files plus
the fraction written of the current file. Verification keeps the estimate
below 100% until the disc passes.

**Disc count** can extend the set or remove unused, unlabeled positions from
the end before naming. **Cancel disc** stops just the selected capture job.
Remove the disc when the tray opens. Empty scans return to the queue. A
cancelled copy stays available for RAW checks or retry. **Release position**
clears the assignment and its label while keeping files on disk.

A repeated volume label in this set, including a second blank label, pauses
automatic assignment and ejects the disc. If two different discs share a
label, choose **Allow once** and reinsert in the same bay within five minutes.
An explicit retry uses its existing position.

Expand **Ripped** just below the series title to see completed discs. It starts
collapsed and shows the completed count. **Disc order** at the bottom opens when a bay is ready for more discs.
Your manual choice persists during refreshes. The list puts discs needing
attention first, followed by in-progress and
upcoming discs in box order. Background refreshes keep your selection and place in the list.

**Manual** presents **Rip selected titles** on each scan. **Assisted** copies
uniform scans and pauses for uncertain scans or alternate groups. **Automatic**
copies every scanned title including extras, alternate versions and Play All.
MakeMKV's configured minimum still applies. New setups suggest Assisted. Existing sessions
keep their current mode. Changing the mode applies to upcoming scans. Finish any waiting
selections separately.

When a review shows a start time and you leave it untouched, ARM copies all
scanned titles including extras and alternate versions at that time (normally
after 30 minutes). Only a clear Play All compilation is skipped. Changing
checkboxes or choosing a group pauses automatic start. Click **Rip selected
titles** to copy just the checked titles. Review a ripped disc from
**Ripped** and choose **Rip additional titles** before naming to add
skipped titles. Stop guided loading first. Reinsert the same disc in the
selected empty bay. The original capture remains recoverable.

**Preview** in Name series and Rename MKV files prepares a 30-second MP4
clip from a verified title. Jump to the beginning, middle, end or another
point with the slider. Only one clip is generated at a time. All bays must
be idle. Closing the player leaves your naming edits in place.

After a restart, open the existing session. Resume if paused and check each
tray before restarting guided loading. **Manage bays** changes the suggested
tray or disables a bay without moving hardware or stopping jobs.

The guide suggests selected bays in ascending numerical order, then offers
them as they become free. Insert the next new disc in any free selected bay.
Wait for ARM to detect it before loading the next one. Detection order sets
box order, so simultaneous insertions may need a correction. Loading another
bay manually stops the current tray guide. A retry keeps its position and
reserves only the chosen retry bay.

Use **Change disc order** while idle, before preparing filenames. Select the
disc and destination position. Intervening discs shift one place. Labels, job
history and RAW paths stay with their original disc. The original job history
may display the position recorded at rip time. The corrected order controls
episode numbering.

1. Load discs as prompted. The scan uses similar runtimes on the current disc
   first, then earlier scans or guide estimates. All scanned titles remain
   available in manual review. Check the suggested titles before copying.
2. Follow file progress by drive. The percentage compares the bytes currently on
   disk with the scan estimate. Video and runtime verification follow the copy.
   Ripped discs stay in RAW while other bays continue. Resolve failed discs or
   explicitly accept verified partial results before continuing.
3. Once every disc is accounted for, choose **Name series**. Auto follows captured
   disc and title order through the episode guide. Without a guide, set the first
   episode of each new season explicitly. Use Episode for overrides and ranges,
   Extra for a bonus and RAW only to exclude a file. Double episode covers
   two consecutive episodes. A file covering E05 and E06 is named E05 and
   the next starts at E07. Check coverage and extras before finalizing,
   especially when alternate titles have similar lengths.
4. **Finalize series** saves one disc at a time. If interrupted, the saved discs
   and pending assignments remain available. Normal RAW cleanup settings apply
   only after successful publication. A scan cannot establish episode identity.

**Advanced options** opens the earlier season and disc planning workflow.
Existing sessions keep their original review method.

## Portainer development stack

Use a Docker Standalone environment. In **Stacks → Add stack → Git repository**, choose a new stack named `arm-ripper-dev`. Set the source to `https://github.com/HRIT-Forge/automatic-ripping-machine.git`, select `refs/heads/feature/guided-series`, and enter `compose.portainer-dev.yaml` as the Compose path. Leave automatic updates off for manual testing. Use Compose v2 with local build support. The development target builds `hrit-forge/arm-ripper:guided-series-dev` from the selected checkout. Deploying a stack starts a container.

Before the first deployment, optionally load the private environment file under **Environment variables**. It provides `ARM_DEV_PROFILE`, a Base64-encoded JSON sample of preferences and saved drives. Base64 is readable by stack administrators. Keep secrets and license keys out of this value and keep the file out of Git. The importer accepts selected settings on the first start only. Keep the development configuration volume for future changes. Set `ARM_DEV_PORT` to another free port if 8081 is occupied.

Open the host on port 8081 and log in to the separate development account. Look for **SERIES DEV** in the navigation bar. The development app uses separate cookies and stack-specific Docker volumes for configuration, database, logs and media. The stack maps eight optical drives (`sr0` through `sr7`) and their SCSI partners (`sg0` through `sg5`, `sg7`, `sg8`) without privileged mode. This mapping was checked on the test host; verify the pairs in `/sys/class/block/sr*/device/scsi_generic` before deploying on another host. Keep production stopped throughout physical testing so only development controls the drives. Do not attach production storage. To return to UI-only testing, remove the `devices` entries and redeploy.

After a worker stops unexpectedly, restart the UI to return interrupted jobs to a retry or review state. A save that started writing pins the proposed filenames. Retry the same mapping after correcting a storage error. The original files are retained until the complete set passes verification. Mixed physical releases use each catalog disc's format to choose a compatible drive. If the catalog lacks that information, choose the media type when setting up the session.

The offline Taxi walkthrough pairs eight DVD labels with simulated drives. It never contacts a drive, ARM, a catalog or an AI service. Clicking a reference opens the external source in your browser.

## Try the eight-bay replay

From the repository root, run `python3 -B preview/taxi_load.py`, then open `ARM-Taxi-Drive-Preview.html` locally. Choose **Use Taxi example**, select the 1978 release, review the suggested 17-disc inventory and choose drives. Keep all eight selected for this replay. Choose **Preview loading plan**, then **Simulate guided loading**. Select **Insert recorded disc** for each highlighted tray. **Read all 8 labels** is a shortcut for testing discs already in place.

The six numbered labels match. Bay 3 and bay 8 both report `TAXI`. Confirm their requested positions with Enter or type an alternative like `S03D01`. Correcting a position exchanges the assignments for two pending slots. The original labels stay with the physical drives. **Later** keeps the question available on that bay.

The proposed season counts are 3, 4, 4, 3 and 3. The sample covers the first eight positions. Confirm the remaining nine positions against the packaging. The preview uses the published episode totals to check the inventory. It contains no scanned episode titles.

## Advanced setup and one tray at a time

The server uses the selected ARM drives and their configured names. With the selected trays empty, choose **Start guided loading**. ARM requests the first tray, waits for a disc in that drive, and checks the label. A matching label or an explicit confirmation releases the next tray. Another drive's insertion cannot advance this step. A correct tray alone cannot establish which disc you inserted.

Keep the Series page visible. This guide covers the current group of waiting drives. Start another group when drives become free. **Stop guiding** ends automatic tray opening and leaves any open tray for you to close. Manual loading remains available. If the browser loses contact, check the current prompt and use **Open next tray** when available.

The Linux server checks ARM availability and the optical device identity. It requests opening only after the drive reports an empty tray. A tray reported open needs no further command. If a drive cannot report a reliable status or ARM lacks permission, check that drive and load it manually. The controls never close a tray. ARM's normal post-rip ejection settings are independent.

For a **Check disc** failure, **Rescan disc** opens that disc's assigned bay, including ejecting a failed disc still inside, and displays the bay, season and disc to insert. There is no separate Start guided loading step. This retry guides only that one bay. Previous RAW files and the failed attempt's file list are preserved. A busy or unavailable bay is refused; an opening failure leaves the disc blocked so the action can be retried. Stop any other loading guide before requesting a retry.

## How the server workflow differs

1. **Find editions** sends the show name to TheDiscDb through GitHub, TVmaze and English Wikipedia. The other set details help rank candidates locally. **Plan manually** skips these lookups.
2. A physical edition supplies disc and title information where available. Wikipedia provides reference links and explicit set totals when found. TVmaze supplies aired order. An aired episode number alone cannot identify a track. An incomplete title match stays in review.
3. Enter disc counts by season when a physical edition is unavailable. Leave a count blank to exclude that season for now. A partial plan reserves only the selected discs. In separate review mode, use **Episodes per disc** to enter a single count such as `8`, a list in disc order such as `8,8,6`, or leave it blank if unknown.
4. Start the session with the selected bays empty. Keep the Series page open to see insertion prompts. The page checks status every 3.5 seconds while visible. A mismatched or incomplete label holds that job before the ripper starts. The default 30-minute timeout blocks that job for a retry. Other drives continue. An edit can use another pending disc in this session. A disc already being processed or saved cannot be claimed.

An exact edition match must still pass the independent title and file checks. Confirming the disc position does not establish episode order.

## Review the scan before copying

In Advanced options, episode guides and manual plans default to **Review scans together**.
Enter disc counts for each printed season or group. The scan supplies the title list.
Once the drives are ready, open **Review scans**. Each checked title takes one episode
number in disc and scan order. Short or long outliers, likely Play All titles and
recognized alternate groups start unchecked. These are suggestions. Check the order
against the packaging, particularly when alternate versions have similar lengths.

**Rip and save** approves the displayed numbers together. Each drive copies its
chosen titles and saves the MKVs after verification. A later disc can finish first
without shifting the numbering. A disc with no titles checked stays waiting until
its selection timeout. Close and reopen the review to include new scans.
For extras, ranges or gaps, use **Rip this disc separately and name files later**.
A failed verification blocks the disc. An unexpected output name that matches by
title suffix and runtime still goes to Review.

For physical editions and separate reviews, **Review separately when the count differs or is unknown** compares the expected episodes with eligible titles after the existing Play All filter. The expected count comes from the selected edition’s episode assignments or your setup entries. A season total alone cannot identify disc boundaries. Choose **Review each disc separately** if an extra could replace an episode without changing the count.

When **Choose titles** appears, inspect the MakeMKV filenames, durations and estimated sizes. Check individual files or use the optional filename group buttons, then adjust any row. The group shortcuts only change checkboxes. **Rip selected titles** sends only the selected track numbers still needed to MakeMKV. Unchecked titles stay on the disc. Other bays can continue. Selection uses the disc confirmation timeout (30 minutes by default). A missing-only retry keeps an explicit selection. If you never chose titles, the usual review rules apply before any files are reused or copied. Use **Rescan disc** to choose again when review is required.

In separate review, after verification, check **Save** for each file you want to publish. Assign bonuses as **Extra**, or leave them unchecked in RAW. **Number selected in order** skips unchecked files and extras. Adjust ranges and gaps before **Review selected files**, then confirm the preview. New sessions default to reviewing even exact edition matches. **Review seasons** compares completed filenames with the guide and shows the disc records and RAW counts. File counts cannot establish episode identity or playback quality.

## Optional AI estimates

AI is off by default and requires ARM login to be enabled. The initial implementation uses one server-owner OpenAI API key per installation. All signed-in users who have access to Series can use the configured billing account. Enable it only for trusted users. No user needs to paste a key into the Series page.

For a future installation of the updated server code, mount a private, read-only file containing the key at `/run/secrets/arm_series_openai_key` inside the container. Make it readable by the ARM web process. Keep the source file out of the repository and backup archives. Set `ARM_SERIES_AI_ENABLED=1` on that container. The default model is `gpt-4.1-mini`. Override it with `ARM_SERIES_AI_MODEL` if the selected model supports the Responses API and structured output. Leave the flag unset to disable requests.

In Inventory, enter the full set total and leave one or more season counts blank. **Review what will be sent** displays the title, year, total, season numbers, episode totals and entered counts. **Send for an estimate** makes one potentially billable request. The request uses `store=false`. Provider data retention policies still apply. The application excludes media, filenames, disc labels, paths and drive identifiers. Only **Fill blank counts** applies an estimate. Inconsistent totals and changes to entered counts are rejected.

## Reference material

- [Taxi home video releases](https://en.wikipedia.org/wiki/Taxi_(TV_series)#Home_media) and [season totals](https://en.wikipedia.org/wiki/List_of_Taxi_episodes)
- [TheTVDB DVD order](https://www.thetvdb.com/series/taxi/allseasons/dvd) and [TVmaze aired order](https://www.tvmaze.com/shows/2218/taxi/episodes)
- [Season 1 DVD review](https://sitcomsonline.com/taxiseason1dvdreview.html) and [Season 2 DVD catalog](https://catalog.freelibrary.org/Record/1808982)
- [OpenAI key safety](https://help.openai.com/en/articles/5112595-best-practices-for-api-key-safety), [data controls](https://developers.openai.com/api/docs/guides/your-data) and [Docker secrets](https://docs.docker.com/compose/how-tos/use-secrets/)

## Local checks

Run from this directory. The provider tests mock external responses. They do not incur API charges.

```bash
python3 -B preview/taxi_load.py
python3 -B tests/check_dev_profile.py
python3 -B tests/check_direct_mkv.py
python3 -B tests/check_series_batch.py
python3 -B tests/check_series_services.py
python3 -B tests/check_series_trays.py
python3 -B tests/check_series_ui.py
node tests/check_taxi_preview.js
```

For a mismatched or unlabeled disc, choose **Eject and replace disc** in its confirmation dialog. The waiting worker cancels that attempt and opens only that bay. The season/disc assignment and guided-loading position stay reserved for the replacement. A stale dialog cannot eject a newer job. If ejection fails, check the bay and use **Rescan disc**.

The Series detail panel shows output progress per track/episode: waiting, output started with bytes written, awaiting verification, verified awaiting save, and saved/verified. File existence does not mean a successful copy. Output sizes are observations, not percentages; proposed episode names remain subject to the usual mapping review.

Select a completed disc in the queue for a short episode summary. Expand **Details · files & checks** to inspect the recorded evidence. Each output shows its source filename, saved path, episode assignment, scanned and measured runtimes, size at verification, and recorded check result. Excluded outputs show their quarantine paths when recorded; titles skipped before copying are listed separately. Previous attempts expose their RAW paths, failure reasons and retained file lists. Older attempts without a retained list say so explicitly. These are historical records, not a fresh filesystem scan or proof of episode identity. Expanding an attempt or collapsing the inspector survives dashboard refreshes in the current page.

Active Rips displays each drive's configured name and description alongside its device path. Job actions wrap horizontally along the bottom of each card.

Advanced Series title selection omits a likely **Play All** title before copying when its runtime matches the sum of at least three separate episode-length titles (within one second per title), it is at least 2.5 times the longest remaining title, and the shorter runtimes form a plausible episode group. A known catalog episode signature takes precedence. This conservative heuristic keeps double episodes, lone compilations, and ambiguous scans. Only Series jobs with an identified compilation use individual title selection; other jobs keep their existing behavior. Skipped scan titles are listed in the disc details, and the remaining episode mapping still needs review.

For files already in RAW, enter **SKIP** in a review row to exclude it from publication and episode numbering. Skipped originals remain in RAW even when normal raw cleanup is enabled. **Renumber in order** ignores SKIP rows. A title already written by a partial publication cannot be skipped or renamed on retry; reconcile that saved output separately. This update does not remove previously published combined files.

Series verification accepts alternate MakeMKV prefixes, such as scanned `B1_t00.mkv` and actual `title_t00.mkv`, only when the numeric title suffix has a unique match and the actual file passes video and runtime checks. The actual filename is retained for publication, with the scanned name and matching observation shown in **Files & checks**. Alternate names always require episode review. Missing titles, extra or ambiguous files, invalid video, and symlinks still block verification. Successfully checked files remain recorded when another title is missing; a filename match does not fill an episode gap or establish episode identity.

### Simple review and recovery

The **Next action** strip identifies the problem bay or next disc to load. Completed discs show a short summary; technical file checks and the full bay inventory stay collapsed until needed. Failures show their explanation and recovery actions directly.

Use **Exclude file** to leave a file in RAW without an episode name. **Extra** is a separate assignment. Detected Play All titles are excluded from episode assignments and required-file checks, including older failed scans. Episode dropdowns suggest TVmaze order with titles; DVD order can differ, so confirm these suggestions before saving. Advanced text entry supports ranges. Each row previews its output filename.

**Recheck saved files** verifies current RAW outputs and checks earlier attempts for missing files. After title selection, both retry modes search this disc’s earlier RAW folders, newest first. ARM checks the title identity, video stream and runtime against the new scan before linking a saved file. Only selected titles without valid files need copying. If every selected title passes, the disc goes straight to Review. Originals remain in RAW.

 **Rescan disc** preserves the previous RAW folder and opens the assigned bay for a new attempt. **Re-rip missing / failed** reuses only unchanged files that pass verification, and requires the new scan to match before copying remaining titles. **Review available files** permits saving verified episodes while retaining missing episode-number gaps; the disc is marked **Saved with gaps**, and all RAW files remain. **Open RAW** lists the files and server folder without modifying them. Failed checks never delete RAW.

Progress shows written bytes against the scan estimate when available. A smaller-than-neighbor warning is a prompt to inspect, not proof of a damaged file: variable bitrate can explain it. A successful Series check allows the normal job cleanup to eject the disc even when global auto-eject is off; queued work can then advance. Optional sound is enabled explicitly on the current browser page.

Both re-rip actions offer a bay selector, defaulting to the current bay when available. Another compatible, idle bay must be physically empty. A disc waiting for that destination returns to the queue; active and blocked bays cannot be displaced. The failed attempt retains its original bay and RAW path, and only the selected destination tray opens.

A pending re-rip keeps the previous failure visible and retains both bay-selection actions. Redirecting it does not create a duplicate attempt or discard its verified partial files.

**Skip missing / failed files · review the rest** works on a failed disc or a pending re-rip. It rechecks the retained RAW files, excludes failed outputs, and offers the good files for assignment confirmation. Missing episode numbers remain gaps. The session can finish with **Saved with gaps** discs. **Download manual follow-up report (CSV)** is available during the session and at the end, listing outstanding disc/file failures, episode numbers (marked as suggestions when appropriate), RAW folders and drives. Recovered discs and excluded Play All titles are omitted. Original RAW files are kept for partial saves.

Requesting another disc with **Load this disc**, or confirming a re-rip in another bay, transfers the loading guide automatically. Other assignments and active jobs remain intact. An unsuccessful tray operation preserves the prior guide. Only the requested tray moves; previously opened trays remain open until closed manually. Selecting a disc merely to inspect its files does not move hardware.

### Correcting approved MKV filenames

Open the Series session, select a completed disc (including **Saved with gaps**) in **Disc queue**, then choose **Rename MKV files**. If disc 2 was saved first, set **First episode** to the number after disc 1’s last episode and click **Renumber in track order**. This keeps the length of each episode range and skips extras and exclusions. Adjust individual assignments to preserve any missing episodes. Compare current and proposed names, then choose **Review MKV filenames** and confirm **Rename files**.

This updates the completed MKVs and the session record. RAW files and other discs stay unchanged. The completed filesystem must support hard links. Series refuses conflicting destinations and uses temporary links to restore original names if saving fails. If the process is killed mid-rename, check the show folder for a hidden `.series-rename-*` directory containing links under the original names before retrying.


### Recover a disc saved with gaps

Select **Saved with gaps** and choose **Re-rip missing titles**. Pick an empty compatible bay and insert the original disc when prompted. A finished session reopens for recovery. ARM checks the scan against the saved disc, searches earlier RAW folders and requests only missing or failed tracks that still need copying. Previously published files and deliberately excluded titles stay untouched.

Review the recovered titles and enter their episode numbers. The original assignments remain reserved. **Return to Saved with gaps** cancels a pending recovery or leaves an unsuccessful attempt for later. Once all gaps are saved, the disc is marked complete.

### DVDs labeled with multiple seasons

In disc order setup, use one row for each group that shares disc numbering.
For example, enter Season 7, Through season 8 and the number of DVDs bearing that label.
Leave the separate Season 8 disc count blank. The episode guide supplies season totals.
For manual setup or a different cut, enter totals such as `24,6` in Episodes per season.
The series saves these boundaries locally. No AI service or URL is required.

In separate review, Episodes per disc is a separate field. Supply counts in physical order if known, so
drives can finish out of order. Otherwise leave it blank and select titles after
scanning. When the previous disc is verified, its last saved episode supplies the next
starting point. You can also choose a starting season and episode in Review.
Number selected in order skips extras and unchecked titles and resets to E01 at
each season boundary. Check the proposed filenames against the DVD order before saving.
