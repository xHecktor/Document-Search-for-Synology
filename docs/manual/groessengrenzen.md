# Size limits and cache

[Deutsch](../handbuch/groessengrenzen.md)

The app asks before transferring large amounts of data over the network. Set the
thresholds under **Settings → Files and downloads**.

![Size limits in Settings](../bilder/einstellungen-dateien.png)

## Home network and external connections

Shortly after startup, the app measures the NAS response time to determine
whether you are connected from home or over a VPN or the internet. The connection
button in the lower right shows **Connected on home network** or
**Connected remotely**. The app uses the external limits until it has a measurement.

## The table

| Row | Meaning |
|---|---|
| Preview automatically up to | Largest file the preview displays automatically. For larger files, select **Load preview**. |
| Open without asking up to | Largest file that opens without confirmation. At 0 MB the app always asks. |

The columns are **Home network** and **External**, with rows for **On this PC**,
**Network share** and **Online only**. The preview limit cannot exceed the opening
limit for the same row. This keeps the preview from silently downloading a file
that would require confirmation to open. **Restore default** resets the table.

Selecting **Load preview** confirms the download. You can then open the file
without confirming again.

## Cache

The app downloads files stored only on the NAS to its cache and reuses them next
time. Synology Drive downloads its own files to the Drive folder.

- **At most** sets the cache limit. When the cache is full, the app asks before
  the next download whether to delete the files that have gone unused longest.
- **Delete when not used since** offers intervals from **1 day** to **1 year**,
  or **Never**.
- **Show files …** opens the **Cache** window, also available via
  **File → Cache …**. It shows a usage bar, a list with **Last used**, and a
  **Delete** menu. You can delete **Selected** files, files unused for 7, 30 or
  90 days, or **All** files. Each option shows the resulting usage.
