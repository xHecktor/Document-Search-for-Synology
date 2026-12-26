# Settings

[Deutsch](../handbuch/einstellungen.md)

**Tools → Settings …** or Ctrl+comma opens the window. The sections are on the left.
Changes apply after you select **Save**; the footer shows whether anything is still
unsaved.

| Section | Contents |
|---|---|
| General | Interface language |
| Connection | NAS address, web addresses, browser, session |
| Accounts | NAS accounts, sign-in, color, browser profile |
| Storage locations | Which Windows folder belongs to which NAS folder |
| Search | Shared files, history, spelling, similar terms |
| Photos | Spaces, filters and map for Synology Photos |
| Files and downloads | Size limits, cache, download folder, double-click |
| Document processing | Text recognition (OCR) and where results are stored |
| Programs and updates | Additional programs and new versions |
| Diagnosis and development | State, recent errors, logs |

## General

Choose the interface language here. When you save, the app restarts and restores your
search. See [Setup](setup.md#language) for details.

![Settings, General section](../images/en/settings-general.png)

## Connection

All NAS devices are listed at the top, with the details of the selected one below. The
app checks a changed DSM address automatically.

- **Web addresses of the applications:** if Synology Drive, Photos or File Station have
  an address of their own, enter it here. **Detect automatically** checks the
  addresses you entered and the usual ones.
- **Advanced:** your own certificate (CA file) and the network timeout.
- **Session:** the app keeps the sign-in open while you use it. If you like, it signs
  out of all NAS devices on exit.

![Settings, Connection section](../images/en/settings-connection.png)

## Accounts

Each NAS account has a name, a color and its own sign-in. Here you can sign in again,
check the session and remove a saved password. [Multiple accounts](multiple-accounts.md)
explains how the app works with several accounts.

![Settings, Accounts section](../images/en/settings-accounts.png)

## Storage locations

An assignment tells the app which Windows folder belongs to a NAS folder. The app then
opens files directly from there. Without an assignment it downloads the file over HTTPS.

- **Windows sign-ins** shows which account Windows and the Synology Drive Client use on
  the NAS.
- **Assignments:** **Add …** creates one, **Check again** tests the selected Windows
  path.

![Settings, Storage locations section with two assignments](../images/en/settings-storage.png)

## Search

- **Shared with me** includes files that others shared with you in Synology Drive.
- **History:** number of entries and how long they are kept. The history is stored only
  on this PC.
- **Spelling and similar terms:** mark typos, search other spellings as well, languages
  of your documents.
- **Performance:** how many results the app loads at a time and how much memory it uses
  for them.

![Settings, Search section](../images/en/settings-search.png)

## Photos

Choose which spaces of Synology Photos are searched and which sections the left sidebar
shows. A shot that exists as DNG and JPG can appear as one result. For WhatsApp pictures
the app can use the date from the filename and guess the place from your own photos of
the same period.

![Settings, Photos section](../images/en/settings-photos.png)

## Files and downloads

Size limits for preview and opening, separately for the home network and external
connections, plus the cache, the download folder and the double-click action.
[Size limits and cache](size-limits.md) explains the values.

![Settings, Files and downloads section](../images/en/settings-files.png)

## Document processing

Defaults for text recognition: engine, languages, orientation, where results are stored,
and the handoff to ABBYY or another program. Each job can differ from them.
[PDF audit and OCR](pdf-check.md) describes the steps.

![Settings, Document processing section](../images/en/settings-ocr.png)

## Programs and updates

The list shows the app itself and all additional programs with version, state, origin and
location. Install, update or remove them here. If the app does not detect a program you
already have, enter its path with **Change path …**. You can switch off
**Check for updates at startup**.

## Diagnosis and development

**State** sums up the connection, last search, dictionary, programs and updates.
**Share diagnosis** copies the state and recent errors without credentials; filenames,
paths, search words and names are replaced. The **Development** section is for tests and
is not needed for normal use. For help with problems, see
[Troubleshooting](troubleshooting.md).
