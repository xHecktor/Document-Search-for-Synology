# Setup

[Deutsch](../handbuch/einrichten.md)

## Language

With **Automatic** selected, the interface follows the Windows display language.
Under **Tools → Settings … → General → Language**, choose **English** or
**Deutsch**. When you save, the app restarts by itself and restores your search.
You can also switch in the menu **Help → Language / Sprache**, which carries both
names in every interface language.
Dates, numbers and file sizes use the Windows regional format independently of
this setting.

Choose the languages of your documents separately under
**Settings … → Search → Languages of your documents**. Spell checking, spellings
and similar terms follow this choice; the interface and text recognition (OCR) do
not. At least one language stays selected. Translations are available only if
German is selected. On first start, the app selects the Windows display language,
plus English if that language is German. Changes apply once you save, without a
restart.

## Requirements

- Windows 11, 64-bit
- A Synology NAS with the **Universal Search** package. The app searches folders
  listed under **Indexed folders** in Universal Search.
- A DSM user account with read access to those folders.

## Installation

Download and run the installer from the
[Releases](https://github.com/xHecktor/Document-Search-for-Synology/releases/latest).
The release's `SHA256SUMS` file contains the checksum. The app tells you when
an update is available. You can also check anytime under
**Help → Check for updates …**. Uninstalling leaves your settings and saved
searches in your Windows user profile.

## Setup guide

The setup guide opens when you first start the app. You can reopen it from
**Help → Setup guide …**.

![Setup guide at the Connection step](../images/en/setup-assistant.png)

1. Under **Connection**, enter your DSM address as it appears in the browser,
   including `https://` and the port, for example `https://192.0.2.10:5001`.
   Enter your user account, then select **Check connection** to check both.
2. Under **Sign-in**, enter your password and, if enabled, your two-factor
   authentication code. The app stores the password in Windows Credential Manager.
3. Under **Storage locations** (optional), map NAS folders to Windows folders.
   For example, map `/home/Drive` to the Synology Drive folder on your PC or
   `/photo` to a network share. The app can then open files directly from those
   locations.
4. Under **Programs** (optional), you can set up LibreOffice for Office previews,
   Tesseract and OCRmyPDF for OCR, and Ghostscript. The app downloads selected
   programs from their official sources and checks their origin and signature.
5. The **Done** step summarizes your setup. The check marks on the left show
   which steps are complete.

You can change these options later under **Tools → Settings …**. The
[Settings](settings.md) page describes each section.

Under **Tools → Settings … → Storage locations**, the last checked shares and
Windows paths remain visible for up to five minutes when you reopen the page.
The app checks them again in the background when needed. **Refresh NAS folders**
starts the check immediately. **Check again** checks the selected Windows path.
