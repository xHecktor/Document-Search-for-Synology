# PDF audit and OCR

[Deutsch](../handbuch/pdf-pruefung.md)

Scanned PDFs often contain no text for Universal Search to find. Open
**Tools → PDF audit and OCR …** (Ctrl+Shift+O) to find these PDFs and make them
searchable. OCR means that a program recognizes the letters in the picture of the page. The
recognized text lies invisibly above the page; the page looks the same as before.

**On this page:** [In short](#in-short) · [What you need](#what-you-need) · [Check](#1-select-and-check-pdf-files) ·
[Select](#2-select-check-results) · [OCR in this app](#3-ocr-in-this-app) · [ABBYY](#ocr-with-abbyy-finereader) ·
[Where results go](#where-the-results-go) · [Results](#ocr-results) · [Problems](#if-something-does-not-work)

![PDF audit](../images/en/pdf-check.png)

## In short

1. Open **Tools → PDF audit and OCR …**, add a folder and select **Check PDFs**.
2. Mark the PDFs in the list whose result is **No extractable text** or **Partly searchable**.
3. In step 3 leave **In this app** selected, check the languages and select **Start OCR**.
4. Look at the results in **OCR results**. The new files lie next to the originals with the suffix `_OCR`.

Try it with copies of a few PDFs first.

## What you need

- **Tesseract and OCRmyPDF** for OCR in the app. Set both up in the **Programs** step of the
  **Setup guide** or under **Tools → Settings … → Programs and updates**. German and English must be present
  in Tesseract; more languages under **Manage languages …**.
- **PaddleOCR** is optional. With **Automatic** the app prefers it once its self-test has passed, otherwise
  it uses Tesseract.
- **Ghostscript** is optional and only needed for PDF/A.
- **ABBYY FineReader** is only needed for the way through a Hot Folder.

Everything runs on your PC. The app downloads programs and language models, but uploads no document.

## 1. Select and check PDF files

Add folders and select **Check PDFs**. The app checks locally available PDFs.
It needs your explicit permission to check network shares. Unchanged files use
the saved check results.

When the text looks suspicious, Tesseract compares a page with its image.
Open the menu next to **Check PDFs** and select **Check thoroughly (slower)** to
run this comparison on every PDF with text pages. The confirmation shows the
estimated extra time. You can keep using the list and cancel the check while it runs.

## 2. Select check results

**Text not readable** means the existing text layer contains mostly unusable
characters. **Text differs from the page image** means Tesseract found different
words in the image than in the text layer. **Partly searchable** and
**No extractable text** help you find image pages for OCR. **Pages for OCR** counts
the pages for the selected mode. On the right, the page list and
**Try OCR on this page** show which pages can be processed. Press Space to mark
the selected PDFs.

The **Hints** column flags features such as attachments, form values, large pages
or extra text in the page image. The tooltip, file information and CSV export
provide more detail. The **Hints** filter shows files with these features. Dynamic
XFA forms and PDF portfolios appear as separate results.

## 3. OCR in this app

![Step 3 with OCR in the app](../images/en/ocr-in-app.png)

- **OCR engine:** **Use default** takes the setting from **Document processing**. You can choose another engine
  for this job.
- **OCR languages:** choose only the languages that occur in the documents. Additional languages make the
  recognition slower and less reliable.
- **Text layer:** **Add to marked pages** recognizes only image pages without usable text and keeps existing
  digital text. **Renew OCR text layer** replaces an earlier OCR result.
- **Page orientation** turns pages that lie on their side. **Deskew** straightens slanted scans and changes the
  page image. **PDF/A** creates an archive format.
- The line at the bottom shows the number of PDFs and pages and the estimated duration.

**Start OCR** begins the job. You can cancel it. If the app stops during a run, it offers to resume the
queue when you next open the audit.

**Not sure about a page?** Select it in the page list and use **Try OCR on this page**. This recognizes only
this page and changes no file.

### Unreadable or wrong text

When text is unreadable or differs from the page image, the app asks how to proceed.

- **Overlay a text layer** adds an invisible layer. The page image stays sharp and
  the PDF grows by the size of the new layer. Copying text or reading it aloud in
  another program can still use the original text.
- **Rebuild pages as images** removes the broken text layer and turns the processed
  pages into images. Text may look softer when zoomed in. Links and form fields on
  these pages are lost.

A single confirmation covers the permissions required for protected files, form
values, and replacing originals that contain attachments. An OCR copy can include
filled-in form values in the page text. The app checks the names and contents of
embedded attachments before saving.

## OCR with ABBYY FineReader

![Handoff to an ABBYY Hot Folder](../images/en/ocr-abbyy.png)

ABBYY Hot Folder watches a folder and processes every PDF that arrives there. The app puts copies into this
folder and collects the results.

**Preparation in ABBYY, once:**

1. Open **ABBYY Hot Folder** and create a task. Input is a local folder of its own, output is another local folder.
2. Choose **Every minute** as the schedule and PDF as the format, and set the languages.
3. Start the task and leave Hot Folder open.

**In the app:**

1. Mark the PDFs, select **External program** in step 3 and choose the ABBYY task. The app reads folders and
   settings from the task and shows problems.
2. Select **Hand off to ABBYY**. The originals stay where they are; only copies are handed over.
3. The table shows every file: **waiting in the inbox**, **in progress**, **returned** or **Error**. The app checks
   every minute, or at once with **Check now**.
4. With **File finished results automatically** the app stores checked results by itself. Otherwise select
   **File results**. When replacing originals, the app always asks first.

The app shows whether ABBYY Hot Folder is running and warns if a PDF is not picked up for three minutes. ABBYY
does not tell the app whether a task is started; check that in Hot Folder. **Cancel** in the row of a file deletes
its copy in the handoff folder and forgets the order. The original stays unchanged.

ABBYY processes whole files; the selection of single pages does not apply here. With **Other program** you can
connect any other OCR program that reads from one folder and writes to another.

## Where the results go

| Choice | Result |
|---|---|
| **Next to the original** | New file with a suffix, for example `Contract_OCR.pdf` |
| **Subfolder next to the original** | Same name in a subfolder |
| **Separate folder** | All results in one folder of your choice |
| **Replace original** | The searchable PDF takes the place of the original; a backup is always kept |

The example line shows the resulting path. If OCR recognizes too little text, the original stays as it is.
The default is set under **Settings → Document processing** and can be changed for each job.

## Speed

![OCR settings](../images/en/settings-ocr.png)

The time budget per file is 900 seconds plus 20 seconds for each affected page, capped at the configured time
limit.

**Processing capacity.** Under **Settings → Document processing**, **This PC**
shows the detected core count and memory. Select **Determine again** after a
hardware change. Set **Simultaneous pages** to **Automatic** or a fixed number.
Automatic uses one fewer than the number of cores and fits as many pages as
memory allows, up to eight. The memory requirement and estimated duration appear
below. The estimate improves with measurements from each run. The line under
the start button shows the estimated job duration. If little memory is free at
startup, the app processes fewer pages at once and shows a notice.

## OCR results

![OCR results](../images/en/ocr-results.png)

After the run, **OCR results** opens in the audit area. Select a row to view the
output file in text mode. The page list highlights processed pages.
**Show original** switches to the original or its backup. The **OCR result**
column on the **Check results** tab (which shows a count) contains saved results from
earlier runs.
Universal Search finds the added text after the next indexing pass.

## If something does not work

**The start button is grey.** Point at it: the tooltip names the reason, for example that no PDF is marked or that
all marked PDFs are already searchable.

**Tesseract is missing.** Open **Settings → Programs and updates**, set it up there and check it.

**The text is poor.** Check the languages. Scans with at least 300 dpi work best. For slanted pages switch on
**Deskew**.

**ABBYY does not start.** Look at the hint in the middle card. Open Hot Folder with the button there and check
that the task is started and that its schedule is **Every minute**.

**The NAS still does not find the text.** Universal Search first has to index the new file. Check that its folder
is among the indexed folders.
