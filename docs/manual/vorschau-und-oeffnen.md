# Preview and opening files

[Deutsch](../handbuch/vorschau-und-oeffnen.md)

![Main window with search results and preview](../bilder/hauptfenster.png)

## Preview

Click a result to see its preview on the right, with the search term highlighted.
Press F3 to jump to the next match, F8 to hide the preview, or Ctrl+Shift+P to
open it in its own window.

- For PDFs, choose **Image**, **Text** (words in their original positions), or
  **Both**. View one or two pages at a time and zoom with Ctrl+Plus and Ctrl+Minus.
- The app uses LibreOffice for Office previews when it is set up. CSV and Excel
  files appear as tables.
- The app previews images and text directly. For text files it shows up to the
  first 2 MB and displays a notice when the preview is truncated. The app checks
  files without extensions and displays those that contain text as text.
- The **Information** tab shows the path, size, date and storage status.

For large files, select **Load preview** to load the preview. See
[Size limits](groessengrenzen.md).

## Storage status

The icon in front of each result shows where the file is stored.

| Status | Meaning |
|---|---|
| Always available locally | In the Synology Drive folder and kept on this PC |
| Local | Available on this PC |
| Online only | Downloads when opened (Drive on demand or stored only on the NAS) |
| Network share | Available through a Windows network share (SMB) |
| Cache | Previously downloaded, with a copy on this PC |
| Unknown | Storage status has yet to be determined |

## Opening files

Double-click or press Enter to open the file. Press Alt+Enter to open the
folder. To change the double-click action, go to
**Settings → Files and downloads → Operation**.

- If the file is on the PC or a network share, Windows opens it directly.
  Changes are saved to the original.
- If the file has to be downloaded first, the app stores a read-only copy in
  the cache. To edit the original on the NAS, open it through Synology Drive
  or a network share.

## Downloads

**Download** saves a copy to your Downloads folder. The button in the
lower right shows the number of active transfers, for example **Downloads: 2**.
Open it to see progress and estimated duration, and to cancel individual transfers.

## Synology Photos

For images from `home/Photos` or the `photo` share, the app adds information from
Synology Photos in the background. It retrieves metadata for tags, location,
camera, lens, people, rating and description. The original image stays on the NAS.

Under **Add search filter → Tags, places and people**, you can enable searching
in Synology Photos. The filters you enter apply to Photos results. Any additional
search text also goes to Universal Search. If both sources return the same file,
the file appears once. JPG and DNG files from the same shot carry the same note.
Use the **Photos** result filter to narrow the loaded results further.

If permissions are missing or the area is empty, the app shows the Photos status
in the result details. Universal Search continues.
