# Troubleshooting

[Deutsch](../handbuch/fehlerbehebung.md)

**The local settings file cannot be read.** The app shows this message at startup
and uses default settings for this session.

**A file is missing.** Check whether the file is in a folder indexed by Universal
Search (DSM → Universal Search → Indexed folders). New files appear once the NAS
indexes them. For scanned PDFs, see [PDF audit](pdf-pruefung.md).

**The app cannot connect.** The connection button in the lower right shows the
current status and offers **Sign in**. Check that the DSM address includes
`https://` and the port. Under **Tools → Settings … → Diagnosis and development**,
**Check NAS** checks reachability and response times.

**The app shows “Connected remotely” when I am at home.** A large search can slow
the first measurement. The app then measures again. If the status persists, the
NAS is reachable through an indirect route, such as the public address. The
stricter limits for external connections apply.

**The preview shows “Load preview”.** The file exceeds the configured
[size limit](groessengrenzen.md). Select **Load preview** to load it.

**The file was changed.** Select the result again and request the preview again.

**Office files have no preview.** Set up LibreOffice in the **Programs** step of
the **Setup guide …**.

**Reporting a problem.** In **Diagnosis and development**, you can enable logging
and open the log folder. The log excludes file contents and credentials. It can
include filenames, so review it before sharing.
